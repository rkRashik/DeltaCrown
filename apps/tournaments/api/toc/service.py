"""
TOC Service Layer — Command Center Wrapper.

Wraps existing CommandCenterService, TournamentLifecycleService, and model
queries into structured DTOs consumable by the TOC API. This is the ONLY layer
the TOC API views call — never touch models directly from views.

Sprint 1: S1-S1 (overview assembly), S1-S2 (transition validation), S1-S3 (killswitch)
PRD: §2.1–§2.7
"""

from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Any, Dict, List, Optional

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import F, Q, Prefetch
from django.utils import timezone

from apps.tournaments.models.tournament import Tournament, TournamentVersion
from apps.tournaments.models.registration import Registration
from apps.tournaments.models.match import Match
from apps.tournaments.models.dispute import DisputeRecord
from apps.tournaments.models.payment_verification import PaymentVerification
from apps.tournaments.models import AuditLog
from apps.tournaments.api.toc.announcements_service import TOCAnnouncementsService
from apps.tournaments.api.toc.audit_service import describe_action
from apps.tournaments.services.command_center_service import CommandCenterService
from apps.tournaments.services.lifecycle_service import TournamentLifecycleService, _guard_complete
from apps.tournaments.services.participant_identity import ParticipantIdentityService

logger = logging.getLogger(__name__)


class TOCService:
    """
    High-level service for the Tournament Operations Center.

    All public methods are @classmethod and return plain dicts/lists
    (no model instances leak into the API layer).
    """

    # ── S1-S1: Overview Assembly ──────────────────────────────────────

    @classmethod
    def get_overview(cls, tournament: Tournament) -> Dict[str, Any]:
        """
        Assemble the full overview payload for the Command Center tab.

        Returns a dict matching OverviewSerializer shape:
        {status, status_display, is_frozen, freeze_reason, lifecycle, lifecycle_stepper, stats, alerts,
         events, transitions, health_score, upcoming_matches, group_progress, completion}

        Sprint 27: Added health_score, upcoming_matches, group_progress.

        Auto-convergence: if the tournament is effectively completed but
        ``Tournament.status`` is still LIVE (or post-finalization hasn't
        finished), run ``PostFinalizationService`` synchronously BEFORE
        assembling the payload — otherwise the lifecycle stepper / stats /
        next-action fields would render the stale "Knockout Active" state.
        The service is idempotent and never raises.
        """
        t0 = time.perf_counter()

        # ── Auto-converge to completed state ──────────────────────────
        from apps.tournaments.services.completion_truth import (
            ensure_post_finalization,
            is_tournament_effectively_completed,
        )
        completion_payload = ensure_post_finalization(tournament)
        terminal_completed = bool(
            completion_payload.get('completed') or
            is_tournament_effectively_completed(tournament)
        )

        # Gather raw stats from DB
        reg_stats = cls._get_registration_stats(tournament)
        payment_stats = cls._get_payment_stats(tournament)
        dispute_stats = cls._get_dispute_stats(tournament)
        match_stats = cls._get_match_stats(tournament)
        if terminal_completed:
            match_stats['live'] = 0
            match_stats['scheduled'] = 0
        t_stats = time.perf_counter()

        # Lifecycle progress from existing service
        lifecycle = CommandCenterService.get_lifecycle_progress(tournament)
        t_lifecycle = time.perf_counter()

        # Alerts from existing service (inject synthetic IDs)
        raw_alerts = CommandCenterService.get_alerts(
            tournament, reg_stats, payment_stats, dispute_stats, match_stats,
        )
        alerts = [
            {**alert, 'id': idx}
            for idx, alert in enumerate(raw_alerts)
        ]
        t_alerts = time.perf_counter()

        # Upcoming events from existing service
        events = CommandCenterService.get_upcoming_events(tournament)
        t_events = time.perf_counter()

        # Stat cards for 4-column grid
        stats = cls._build_stat_cards(tournament, reg_stats, payment_stats, match_stats, dispute_stats)
        t_cards = time.perf_counter()

        # Valid transitions from current state
        transitions = cls._get_transitions(tournament)
        t_transitions = time.perf_counter()

        # Frozen state (via config JSONB — proper check)
        is_frozen = cls.is_frozen(tournament)
        freeze_reason = ''
        if is_frozen:
            config = tournament.config or {}
            freeze_data = config.get('frozen', {})
            freeze_reason = freeze_data.get('reason', '') if isinstance(freeze_data, dict) else ''

        # S27: Health score — composite 0-100 indicator
        health_score = cls._compute_health_score(
            tournament, reg_stats, payment_stats, match_stats, dispute_stats, alerts,
        )
        t_health = time.perf_counter()

        # S27: Upcoming matches — next 5 scheduled matches
        upcoming_matches = [] if terminal_completed else cls._get_upcoming_matches(tournament)
        t_upcoming = time.perf_counter()

        # S27: Group stage progress (if applicable)
        group_progress = cls._get_group_progress(tournament)
        t_group = time.perf_counter()

        # S28: Countdown timers for key milestones
        countdowns = [] if terminal_completed else cls._get_countdowns(tournament, upcoming_matches=upcoming_matches)
        t_countdowns = time.perf_counter()

        # S28: Quick-launch actions based on tournament state
        quick_actions = cls._get_quick_actions(tournament)
        t_actions = time.perf_counter()

        # S30: Organizer lifecycle stepper guidance
        lifecycle_stepper = cls._build_lifecycle_stepper(
            tournament=tournament,
            reg_stats=reg_stats,
            match_stats=match_stats,
            group_progress=group_progress,
            completion_payload=completion_payload,
        )

        # S30: Inline quick stats + recent activity to avoid overview fan-out calls
        quick_stats = cls._build_quick_stats(tournament, reg_stats, match_stats)
        activity_log = cls._get_recent_activity(tournament)
        tournament_feed = TOCAnnouncementsService.list_announcements(tournament=tournament)[:12]
        t_final = time.perf_counter()

        elapsed_ms = (t_final - t0) * 1000.0
        if elapsed_ms >= 250:
            logger.info(
                "TOC overview timings tournament_id=%s elapsed_ms=%.2f stats_ms=%.2f lifecycle_ms=%.2f alerts_ms=%.2f events_ms=%.2f cards_ms=%.2f transitions_ms=%.2f health_ms=%.2f upcoming_ms=%.2f group_ms=%.2f countdowns_ms=%.2f actions_ms=%.2f tail_ms=%.2f",
                tournament.id,
                elapsed_ms,
                (t_stats - t0) * 1000.0,
                (t_lifecycle - t_stats) * 1000.0,
                (t_alerts - t_lifecycle) * 1000.0,
                (t_events - t_alerts) * 1000.0,
                (t_cards - t_events) * 1000.0,
                (t_transitions - t_cards) * 1000.0,
                (t_health - t_transitions) * 1000.0,
                (t_upcoming - t_health) * 1000.0,
                (t_group - t_upcoming) * 1000.0,
                (t_countdowns - t_group) * 1000.0,
                (t_actions - t_countdowns) * 1000.0,
                (t_final - t_actions) * 1000.0,
            )

        effective_status = tournament.status if tournament.status == Tournament.ARCHIVED else tournament.get_effective_status()
        # Force completed when any completion-truth signal fires (TournamentResult
        # winner exists, post-finalization sentinel set, etc.). Auto-convergence
        # above already nudged Tournament.status, but a stale ORM cache or a
        # service error during convergence shouldn't leak "live" to the UI.
        if completion_payload.get('completed') and effective_status not in (Tournament.COMPLETED, Tournament.ARCHIVED):
            effective_status = Tournament.COMPLETED
        # Derive display from effective status (not raw), so UI label matches the operational status
        status_display_map = dict(Tournament.STATUS_CHOICES)
        effective_display = status_display_map.get(effective_status, tournament.get_status_display())

        return {
            'status': effective_status,
            'status_display': effective_display,
            'is_frozen': is_frozen,
            'freeze_reason': freeze_reason,
            'lifecycle': lifecycle,
            'lifecycle_stepper': lifecycle_stepper,
            'stats': stats,
            'operational_counts': {
                'confirmed': reg_stats['confirmed'],
                'capacity': tournament.max_participants,
                'pending': reg_stats['pending'],
                'matches_played': match_stats['completed'],
                'match_total': match_stats['total'],
            },
            'alerts': alerts,
            'events': events,
            'transitions': transitions,
            'health_score': health_score,
            'upcoming_matches': upcoming_matches,
            'group_progress': group_progress,
            'countdowns': countdowns,
            'quick_actions': quick_actions,
            'quick_stats': quick_stats,
            'activity_log': activity_log,
            'tournament_feed': tournament_feed,
            'completion': completion_payload,
        }

    # ── S1-S2: Transition Validation & Execution ──────────────────────

    @classmethod
    def get_transitions(cls, tournament: Tournament) -> List[Dict[str, Any]]:
        """Public alias for view-level access."""
        return cls._get_transitions(tournament)

    @classmethod
    def execute_transition(
        cls,
        tournament: Tournament,
        to_status: str,
        actor,
        reason: str = '',
        force: bool = False,
    ) -> Tournament:
        """
        Execute a lifecycle transition via the formal state machine.

        Delegates to TournamentLifecycleService.transition() which handles:
        - Transition graph validation
        - Guard condition checks
        - Atomic status update + version audit

        Returns the updated tournament.
        Raises ValidationError if transition is not allowed.
        """
        return TournamentLifecycleService.transition(
            tournament_id=tournament.id,
            to_status=to_status,
            actor=actor,
            reason=reason,
            force=force,
        )

    # ── S1-S3: Killswitch (Freeze / Unfreeze) ────────────────────────

    @classmethod
    @transaction.atomic
    def freeze_tournament(cls, tournament: Tournament, actor, reason: str) -> Tournament:
        """
        Execute a Global Killswitch freeze.

        PRD §2.7: Immediately freeze tournament, pause all timers,
        broadcast emergency.

        NOTE: The Tournament model doesn't yet have a FROZEN status or
        frozen_at/frozen_by fields (PRD §2.7 DATA MODEL ADDITIONS).
        For Sprint 1, we simulate freeze by storing data in config JSONB
        and emit a version audit. Model migration will come in Sprint 10+.
        """
        t = Tournament.objects.select_for_update().get(id=tournament.id)

        if t.status not in ('live', 'registration_open', 'registration_closed'):
            raise ValidationError(
                f"Cannot freeze tournament in '{t.status}' state. "
                "Freeze is only available for live/registration phases."
            )

        now = timezone.now()
        config = t.config or {}
        config['frozen'] = {
            'frozen_at': now.isoformat(),
            'frozen_by_id': actor.id,
            'frozen_by_username': actor.username,
            'reason': reason,
            'previous_status': t.status,
        }
        t.config = config
        t.save(update_fields=['config'])

        # Audit trail
        cls._create_version(
            t, actor,
            f"FREEZE: {t.status} → FROZEN (by {actor.username}) — {reason}"
        )

        logger.warning(
            "Tournament %s (%s) FROZEN by %s: %s",
            t.id, t.name, actor.username, reason,
        )

        return t

    @classmethod
    @transaction.atomic
    def unfreeze_tournament(cls, tournament: Tournament, actor, reason: str = '') -> Tournament:
        """
        Lift a Global Killswitch freeze.

        PRD §2.7: Resume timers, clear freeze state, recalculate deadlines.
        """
        t = Tournament.objects.select_for_update().get(id=tournament.id)
        config = t.config or {}
        freeze_data = config.get('frozen')

        if not freeze_data:
            raise ValidationError("Tournament is not currently frozen.")

        # Calculate duration
        frozen_at_str = freeze_data.get('frozen_at', '')
        if frozen_at_str:
            from django.utils.dateparse import parse_datetime
            frozen_at = parse_datetime(frozen_at_str)
            if frozen_at:
                duration = (timezone.now() - frozen_at).total_seconds()
                # Accumulate freeze duration
                config['total_freeze_seconds'] = config.get('total_freeze_seconds', 0) + duration

        # Clear freeze
        del config['frozen']
        t.config = config
        t.save(update_fields=['config'])

        summary = f"UNFREEZE (by {actor.username})"
        if reason:
            summary += f" — {reason}"
        cls._create_version(t, actor, summary)

        logger.info(
            "Tournament %s (%s) UNFROZEN by %s",
            t.id, t.name, actor.username,
        )

        return t

    @classmethod
    def is_frozen(cls, tournament: Tournament) -> bool:
        """Check if tournament is currently frozen (via config JSONB)."""
        config = tournament.config or {}
        return bool(config.get('frozen'))

    # ── Private Helpers ───────────────────────────────────────────────

    # ── S27: Health Score ─────────────────────────────────────────────

    @classmethod
    def _compute_health_score(
        cls,
        tournament: Tournament,
        reg_stats: Dict[str, int],
        payment_stats: Dict[str, int],
        match_stats: Dict[str, int],
        dispute_stats: Dict[str, int],
        alerts: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Compute a composite 0–100 health score for the tournament.

        Components (weighted):
        - Registration fill rate: 25%
        - Payment verification rate: 20%
        - Match completion rate: 25%
        - Dispute health (inverse of open dispute %): 15%
        - Alert health (fewer critical alerts = better): 15%

        Returns: {score, grade, label, breakdown}
        """
        breakdown = {}
        total_weight = 0

        # 1. Registration fill
        cap = tournament.max_participants or 0
        if cap > 0:
            fill = min(100, round((reg_stats.get('confirmed', 0) / cap) * 100))
        else:
            fill = 100 if reg_stats.get('total', 0) > 0 else 50
        breakdown['registration'] = fill
        total_weight += fill * 25

        # 2. Payment verification
        pay_total = payment_stats.get('total', 0)
        if pay_total > 0:
            pay_score = round((payment_stats.get('verified', 0) / pay_total) * 100)
        else:
            pay_score = 100  # No payments required = perfect
        breakdown['payments'] = pay_score
        total_weight += pay_score * 20

        # 3. Match completion
        match_total = match_stats.get('total', 0)
        if match_total > 0:
            completed = match_stats.get('completed', 0)
            match_score = round((completed / match_total) * 100)
        else:
            match_score = 50  # No matches yet = neutral
        breakdown['matches'] = match_score
        total_weight += match_score * 25

        # 4. Dispute health (inverse)
        dispute_total = dispute_stats.get('total', 0)
        if dispute_total > 0:
            open_disputes = dispute_stats.get('open', 0) + dispute_stats.get('under_review', 0)
            dispute_score = max(0, round(100 - (open_disputes / dispute_total) * 100))
        else:
            dispute_score = 100
        breakdown['disputes'] = dispute_score
        total_weight += dispute_score * 15

        # 5. Alert health
        critical_alerts = sum(1 for a in alerts if a.get('severity') == 'critical')
        warning_alerts = sum(1 for a in alerts if a.get('severity') == 'warning')
        alert_penalty = critical_alerts * 20 + warning_alerts * 5
        alert_score = max(0, 100 - alert_penalty)
        breakdown['alerts'] = alert_score
        total_weight += alert_score * 15

        # Weighted average
        score = round(total_weight / 100)

        # Grade assignment
        if score >= 90:
            grade, label = 'A', 'Excellent'
        elif score >= 75:
            grade, label = 'B', 'Good'
        elif score >= 60:
            grade, label = 'C', 'Fair'
        elif score >= 40:
            grade, label = 'D', 'Needs Attention'
        else:
            grade, label = 'F', 'Critical'

        return {
            'score': score,
            'grade': grade,
            'label': label,
            'breakdown': breakdown,
        }

    # ── S27: Upcoming Matches ─────────────────────────────────────────

    @classmethod
    def _get_upcoming_matches(cls, tournament: Tournament) -> List[Dict[str, Any]]:
        """The next 6 matches still to finish, late ones first: a missed match is what the organizer must see."""
        upcoming = (
            Match.objects
            .filter(
                tournament=tournament,
                is_deleted=False,
                state__in=[Match.SCHEDULED, Match.CHECK_IN, Match.READY, Match.LIVE, Match.PENDING_RESULT],
            )
            .order_by(F('scheduled_time').asc(nulls_last=True), 'round_number', 'match_number')[:6]
        )
        upcoming = list(upcoming)
        # Knockout rows use the bracket's code, round name and display names (P3 · Playoff Round).
        ko = {}
        if any(m.bracket_id for m in upcoming):
            try:
                from apps.tournaments.services import bracket_view_model
                vm = bracket_view_model.build(tournament) or {}
                for rnd in vm.get('rounds') or []:
                    for it in rnd.get('items') or []:
                        if it.get('kind') == 'match' and it.get('mid'):
                            ko[it['mid']] = (it, rnd.get('name') or '')
            except Exception:
                ko = {}
        names = ParticipantIdentityService.names(tournament, {
            pid for m in upcoming if m.id not in ko for pid in (m.participant1_id, m.participant2_id) if pid})
        result = []
        for m in upcoming:
            item, round_name = ko.get(m.id, (None, ''))
            a = (item or {}).get('a') or {}
            b = (item or {}).get('b') or {}
            p1, p2 = ParticipantIdentityService.sides(m, names)
            result.append({
                'id': m.id,
                'match_number': m.match_number,
                'round_number': m.round_number,
                'code': (item or {}).get('code') or '',
                'round_name': round_name,
                'participant1_name': a.get('name') or p1,
                'participant2_name': b.get('name') or p2,
                'scheduled_time': m.scheduled_time.isoformat() if m.scheduled_time else None,
                'state': m.state,
            })
        return result

    # ── S27: Group Stage Progress ─────────────────────────────────────

    @classmethod
    def _get_group_progress(cls, tournament: Tournament) -> Optional[Dict[str, Any]]:
        """
        Return a summary of group stage progress if the tournament has groups.
        Returns None if no group stage exists.
        """
        from apps.tournaments.models.group import GroupStage, Group, GroupStanding
        try:
            gs = GroupStage.objects.filter(tournament=tournament).first()
            if not gs:
                return None

            groups = list(
                Group.objects.filter(tournament=tournament, is_deleted=False)
                .prefetch_related(
                    Prefetch(
                        'standings',
                        queryset=GroupStanding.objects.filter(is_deleted=False),
                    )
                )
                .order_by('display_order', 'name')
            )
            total_groups = len(groups)
            if total_groups == 0:
                return None

            group_ids = {g.id for g in groups}
            per_group_counts = {
                gid: {'total': 0, 'completed': 0}
                for gid in group_ids
            }
            group_matches = Match.objects.filter(
                tournament=tournament,
                is_deleted=False,
                bracket__isnull=True,
            ).only('state', 'lobby_info')
            for match in group_matches.iterator():
                raw_group_id = (match.lobby_info or {}).get('group_id')
                try:
                    group_id = int(raw_group_id)
                except (TypeError, ValueError):
                    continue
                if group_id not in per_group_counts:
                    continue
                per_group_counts[group_id]['total'] += 1
                if match.state in [Match.COMPLETED, Match.FORFEIT]:
                    per_group_counts[group_id]['completed'] += 1

            total_matches = sum(c['total'] for c in per_group_counts.values())
            completed_matches = sum(c['completed'] for c in per_group_counts.values())
            pct = round((completed_matches / total_matches) * 100) if total_matches > 0 else 0

            group_list = []
            has_drawn_assignments = False
            for g in groups[:8]:  # Max 8 groups in overview
                g_standings = list(g.standings.all())
                if g_standings:
                    has_drawn_assignments = True

                g_counts = per_group_counts.get(g.id, {'total': 0, 'completed': 0})
                g_total = int(g_counts['total'])
                g_completed = int(g_counts['completed'])

                group_list.append({
                    'name': g.name or f'Group {g.id}',
                    'teams': len(g_standings),
                    'matches_total': g_total,
                    'matches_completed': g_completed,
                })

            state = gs.state
            if state not in ('active', 'completed') and has_drawn_assignments:
                state = 'active'

            return {
                'state': state,
                'total_groups': total_groups,
                'total_matches': total_matches,
                'completed_matches': completed_matches,
                'completion_pct': pct,
                'groups': group_list,
            }
        except Exception as e:
            logger.warning("Failed to compute group progress: %s", e)
            return None

    @classmethod
    def _build_lifecycle_stepper(
        cls,
        *,
        tournament: Tournament,
        reg_stats: Dict[str, int],
        match_stats: Dict[str, int],
        group_progress: Optional[Dict[str, Any]],
        completion_payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Build organizer guidance for lifecycle progression in the Overview tab."""
        status = str(getattr(tournament, 'get_effective_status', lambda: tournament.status)() or '').lower()
        fmt = str(tournament.format or '').lower().replace('-', '_')

        # Authoritative completion override: any completion-truth signal
        # (passed in payload, TournamentResult winner, or status flag) collapses
        # the stepper to its "Completed" terminal state — regardless of stale
        # config flags or LIVE status drift.
        is_completed = bool(completion_payload and completion_payload.get('completed'))
        if not is_completed and status not in ('completed', 'archived'):
            try:
                from apps.tournaments.services.completion_truth import (
                    is_tournament_effectively_completed,
                )
                is_completed = is_tournament_effectively_completed(tournament)
            except Exception:
                is_completed = False
        if is_completed:
            status = 'completed'
        is_group_flow = fmt in ('group_playoff', 'group_stage')

        groups_drawn = False
        group_matches_generated = False
        group_stage_complete = False
        knockout_bracket_generated = False
        if group_progress:
            groups_drawn = any(
                int(g.get('teams') or 0) > 0 for g in (group_progress.get('groups') or [])
            )
            group_matches_generated = int(group_progress.get('total_matches') or 0) > 0
            group_stage_complete = (
                group_matches_generated
                and int(group_progress.get('completed_matches') or 0)
                >= int(group_progress.get('total_matches') or 0)
            )

        # Check if knockout bracket exists (for GROUP_PLAYOFF tournaments)
        if is_group_flow and fmt == 'group_playoff':
            from apps.brackets.models import Bracket as _StepperBracket
            knockout_bracket_generated = _StepperBracket.objects.filter(
                tournament=tournament
            ).exists()

        scheduled_matches = Match.objects.filter(
            tournament=tournament,
            is_deleted=False,
            scheduled_time__isnull=False,
        ).count()

        setup_done = status not in ('draft', 'pending_approval')
        registration_done = status in ('registration_closed', 'live', 'completed', 'archived', 'cancelled')
        scheduling_done = scheduled_matches > 0
        live_done = status in ('live', 'completed', 'archived')
        completed_done = status in ('completed', 'archived')

        # Resolve current stage for group_playoff tournaments
        inner_stage = None
        if is_group_flow and fmt == 'group_playoff':
            inner_stage = tournament.get_current_stage() if hasattr(tournament, 'get_current_stage') else None

        if is_group_flow:
            steps = [
                {'key': 'setup', 'label': 'Setup', 'icon': 'settings-2'},
                {'key': 'registration', 'label': 'Registration', 'icon': 'users'},
                {'key': 'draw_groups', 'label': 'Draw Groups', 'icon': 'shuffle'},
                {'key': 'generate_matches', 'label': 'Generate Matches', 'icon': 'swords'},
                {'key': 'scheduling', 'label': 'Scheduling', 'icon': 'calendar-days'},
            ]
            # For GROUP_PLAYOFF, split live into two sub-phases
            if fmt == 'group_playoff':
                steps.append({'key': 'group_stage_live', 'label': 'Group Stage', 'icon': 'users'})
                steps.append({'key': 'generate_playoffs', 'label': 'Knockout draw', 'icon': 'trophy'})
                steps.append({'key': 'knockout_live', 'label': 'Knockout', 'icon': 'swords'})
            else:
                steps.append({'key': 'live', 'label': 'Live', 'icon': 'radio'})
            steps.append({'key': 'completed', 'label': 'Completed', 'icon': 'flag'})

            # A stale stage pointer can survive a schedule change or reset.
            # Only actual completed group fixtures prove that this phase is done.
            group_stage_done = group_stage_complete
            knockout_live_or_done = inner_stage == 'knockout_stage' and live_done

            done_map = {
                'setup': setup_done,
                'registration': registration_done,
                'draw_groups': groups_drawn,
                'generate_matches': group_matches_generated,
                'scheduling': scheduling_done,
                'group_stage_live': group_stage_done,
                'generate_playoffs': knockout_bracket_generated,
                'knockout_live': completed_done,
                'live': live_done,
                'completed': completed_done,
            }
        elif fmt == 'round_robin':
            # Round Robin: league table surface — no bracket wording.
            has_fixtures = int(match_stats.get('total') or 0) > 0
            steps = [
                {'key': 'setup',             'label': 'Setup',             'icon': 'settings-2'},
                {'key': 'registration',      'label': 'Registration',      'icon': 'users'},
                {'key': 'generate_fixtures', 'label': 'Generate Fixtures', 'icon': 'list-ordered'},
                {'key': 'live',              'label': 'Live',              'icon': 'radio'},
                {'key': 'finalize_table',    'label': 'Finalize Table',    'icon': 'trophy'},
                {'key': 'completed',         'label': 'Completed',         'icon': 'flag'},
            ]
            done_map = {
                'setup':             setup_done,
                'registration':      registration_done,
                'generate_fixtures': has_fixtures,
                'live':              live_done,
                'finalize_table':    completed_done,
                'completed':         completed_done,
            }

        elif fmt == 'battle_royale':
            # Battle Royale: lobby sessions + leaderboard, no 1v1 bracket.
            has_sessions = int(match_stats.get('total') or 0) > 0
            steps = [
                {'key': 'setup',         'label': 'Setup',          'icon': 'settings-2'},
                {'key': 'registration',  'label': 'Registration',   'icon': 'users'},
                {'key': 'lobby_setup',   'label': 'Lobby Setup',    'icon': 'crosshair'},
                {'key': 'live',          'label': 'Live',           'icon': 'radio'},
                {'key': 'score_entry',   'label': 'Score Entry',    'icon': 'bar-chart-2'},
                {'key': 'completed',     'label': 'Completed',      'icon': 'flag'},
            ]
            done_map = {
                'setup':        setup_done,
                'registration': registration_done,
                'lobby_setup':  has_sessions,
                'live':         live_done,
                'score_entry':  completed_done,
                'completed':    completed_done,
            }

        else:
            steps = [
                {'key': 'setup', 'label': 'Setup', 'icon': 'settings-2'},
                {'key': 'registration', 'label': 'Registration', 'icon': 'users'},
                {'key': 'generate_bracket', 'label': 'Generate Bracket', 'icon': 'git-branch'},
                {'key': 'scheduling', 'label': 'Scheduling', 'icon': 'calendar-days'},
                {'key': 'live', 'label': 'Live', 'icon': 'radio'},
                {'key': 'completed', 'label': 'Completed', 'icon': 'flag'},
            ]
            done_map = {
                'setup': setup_done,
                'registration': registration_done,
                'generate_bracket': int(match_stats.get('total') or 0) > 0,
                'scheduling': scheduling_done,
                'live': live_done,
                'completed': completed_done,
            }

        if status in ('completed', 'archived'):
            current_key = 'completed'
            # Force every prior step to done so the rail reads as a fully
            # closed pipeline. Stale local stats (e.g. groups_drawn=False on
            # legacy tournaments) must not leak as "pending" once the event
            # is over.
            for key in list(done_map.keys()):
                done_map[key] = True
        elif status == 'live':
            # Stage-aware current key for group_playoff
            if fmt == 'group_playoff' and inner_stage == 'knockout_stage':
                current_key = 'knockout_live'
            elif fmt == 'group_playoff' and group_stage_complete and not knockout_bracket_generated:
                current_key = 'generate_playoffs'
            elif fmt == 'group_playoff':
                current_key = 'group_stage_live'
            else:
                current_key = 'live'
        else:
            current_key = next((step['key'] for step in steps if not done_map.get(step['key'], False)), steps[-1]['key'])

        rendered_steps = []
        for step in steps:
            key = step['key']
            if key == current_key:
                # Once status is completed/archived, the terminal step is the
                # finish line — render it as 'done' so it shows the fully-lit
                # state rather than a pulsing "active" node.
                step_status = 'done' if status in ('completed', 'archived') else 'active'
            elif done_map.get(key):
                step_status = 'done'
            else:
                step_status = 'pending'

            rendered_steps.append({
                **step,
                'status': step_status,
            })

        action_map = {
            'setup': {
                'label': 'Check the settings, then open sign-up.',
                'tab': 'settings',
            },
            'registration': {
                'label': 'Approve sign-ups. Close sign-up when everyone is in.',
                'tab': 'participants',
            },
            'draw_groups': {
                'label': 'Draw the groups.',
                'tab': 'brackets',
            },
            'generate_matches': {
                'label': 'The groups are drawn. Make the group matches.',
                'tab': 'brackets',
            },
            'group_stage_live': {
                'label': 'Group matches are being played. Save each result.',
                'tab': 'matches',
            },
            'generate_playoffs': {
                'label': 'The groups are finished. Make the knockout bracket.',
                'tab': 'brackets',
            },
            'knockout_live': {
                'label': 'The knockout is being played. Save each result.',
                'tab': 'matches',
            },
            'generate_bracket': {
                'label': 'Sign-up is closed. Make the bracket.',
                'tab': 'brackets',
            },
            # Round Robin — format-specific copy
            'generate_fixtures': {
                'label': 'Make the matches. Everyone plays everyone.',
                'tab': 'brackets',
            },
            'finalize_table': {
                'label': 'Every match is played. Check the table, then publish the results.',
                'tab': 'results-achievements',
            },
            'scheduling': {
                'label': 'Give every match a time.',
                'tab': 'schedule',
            },
            # Battle Royale steps
            'lobby_setup': {
                'label': 'Make the lobbies.',
                'tab': 'brackets',
            },
            'score_entry': {
                'label': 'Every lobby is played. Enter the scores.',
                'tab': 'brackets',
            },
            'live': {
                'label': 'Matches are being played. Save each result.',
                'tab': 'matches',
            },
            'completed': {
                'label': 'Check the final places and pay the prizes.',
                'tab': 'results-achievements',
            },
        }
        for step in rendered_steps:
            step['tab'] = action_map.get(step['key'], {}).get('tab')

        next_action = action_map.get(current_key, action_map['setup'])
        config = getattr(tournament, 'config', None)
        checkin = config.get('checkin') if isinstance(config, dict) else None
        checkin = checkin if isinstance(checkin, dict) else {}
        enabled = bool(getattr(tournament, 'enable_check_in', False))
        window_open = enabled and bool(checkin.get('is_open'))
        checkin_status = 'pending'
        checkin_detail = None
        if not enabled:
            checkin_status = 'skipped'
            checkin_detail = 'Check-in is off for this event.'
        elif window_open and status == 'registration_closed':
            checkin_status = 'active'
            checkin_detail = 'Check-in is open.'
            for step in rendered_steps:
                if step['status'] == 'active':
                    step['status'] = 'pending'
            current_key = 'checkin'
            next_action = {'label': 'See who has checked in before the event starts.', 'tab': 'checkin'}
        elif not window_open and checkin.get('opened_at'):
            checkin_status = 'done'
            checkin_detail = 'The check-in window has closed.'
        elif status in ('live', 'completed', 'archived', 'cancelled') and not checkin.get('opened_at'):
            checkin_status = 'skipped'
            checkin_detail = 'No check-in window was opened.'
        elif status in ('draft', 'pending_approval', 'published', 'registration_open'):
            checkin_status = 'blocked'
            checkin_detail = 'Finish registration when ready to confirm attendance.'
        rendered_steps.insert(2, {
            'key': 'checkin', 'label': 'Check-in', 'status': checkin_status,
            'tab': 'checkin' if enabled else None, 'detail': checkin_detail,
        })


        # Derive a canonical format tag for the frontend stepper rail
        if is_group_flow:
            stepper_format = 'group'
        elif fmt == 'round_robin':
            stepper_format = 'round_robin'
        elif fmt == 'battle_royale':
            stepper_format = 'battle_royale'
        else:
            stepper_format = 'bracket'

        if current_key in ('live', 'knockout_live', 'score_entry') and not _guard_complete(tournament):
            next_action = {'label': 'Every match is played. Check the places, then publish the results.', 'tab': 'results-achievements'}

        return {
            'format': stepper_format,
            'current_key': current_key,
            'steps': rendered_steps,
            'next_action': next_action,
        }

    @classmethod
    def _get_registration_stats(cls, tournament: Tournament) -> Dict[str, int]:
        qs = Registration.objects.filter(tournament=tournament, is_deleted=False)
        agg = qs.aggregate(
            total=models.Count('id'),
            confirmed=models.Count('id', filter=models.Q(status=Registration.CONFIRMED)),
            pending=models.Count(
                'id',
                filter=models.Q(
                    status__in=[
                        Registration.PENDING,
                        Registration.NEEDS_REVIEW,
                        Registration.SUBMITTED,
                    ]
                ),
            ),
            waitlisted=models.Count('id', filter=models.Q(status=Registration.WAITLISTED)),
            checked_in=models.Count('id', filter=models.Q(checked_in=True)),
            disqualified=models.Count('id', filter=models.Q(status__in=['rejected', 'no_show'])),
        )
        return {
            'total': agg.get('total') or 0,
            'confirmed': agg.get('confirmed') or 0,
            'pending': agg.get('pending') or 0,
            'waitlisted': agg.get('waitlisted') or 0,
            'checked_in': agg.get('checked_in') or 0,
            'disqualified': agg.get('disqualified') or 0,
        }

    @classmethod
    def _get_payment_stats(cls, tournament: Tournament) -> Dict[str, int]:
        qs = PaymentVerification.objects.filter(
            registration__tournament=tournament,
        )
        agg = qs.aggregate(
            total=models.Count('id'),
            verified=models.Count('id', filter=models.Q(status=PaymentVerification.Status.VERIFIED)),
            pending=models.Count('id', filter=models.Q(status=PaymentVerification.Status.PENDING)),
        )
        return {
            'total': agg.get('total') or 0,
            'verified': agg.get('verified') or 0,
            'pending': agg.get('pending') or 0,
        }

    @classmethod
    def _get_dispute_stats(cls, tournament: Tournament) -> Dict[str, int]:
        qs = DisputeRecord.objects.filter(
            submission__match__tournament=tournament,
        )
        agg = qs.aggregate(
            total=models.Count('id'),
            open=models.Count('id', filter=models.Q(status=DisputeRecord.OPEN)),
            under_review=models.Count('id', filter=models.Q(status=DisputeRecord.UNDER_REVIEW)),
            resolved=models.Count(
                'id',
                filter=models.Q(
                    status__in=[
                        DisputeRecord.RESOLVED_FOR_SUBMITTER,
                        DisputeRecord.RESOLVED_FOR_OPPONENT,
                    ]
                ),
            ),
        )
        return {
            'total': agg.get('total') or 0,
            'open': agg.get('open') or 0,
            'under_review': agg.get('under_review') or 0,
            'resolved': agg.get('resolved') or 0,
        }

    @classmethod
    def _get_match_stats(cls, tournament: Tournament) -> Dict[str, int]:
        qs = Match.objects.filter(tournament=tournament, is_deleted=False)
        agg = qs.aggregate(
            total=models.Count('id'),
            live=models.Count('id', filter=models.Q(state=Match.LIVE)),
            pending_result=models.Count('id', filter=models.Q(state=Match.PENDING_RESULT)),
            completed=models.Count('id', filter=models.Q(state=Match.COMPLETED)),
            scheduled=models.Count('id', filter=models.Q(state=Match.SCHEDULED)),
            forfeits=models.Count('id', filter=models.Q(state='forfeit')),
            # Both sides known but no kick-off time: next-round matches made when a winner advances (TA-10)
            unscheduled=models.Count('id', filter=models.Q(
                state=Match.SCHEDULED, scheduled_time__isnull=True,
                participant1_id__isnull=False, participant2_id__isnull=False)),
            avg_dur=models.Avg(
                models.F('completed_at') - models.F('started_at'),
                filter=models.Q(
                    state=Match.COMPLETED,
                    completed_at__isnull=False,
                    started_at__isnull=False,
                ),
            ),
        )
        return {
            'total': agg.get('total') or 0,
            'live': agg.get('live') or 0,
            'pending_result': agg.get('pending_result') or 0,
            'completed': agg.get('completed') or 0,
            'scheduled': agg.get('scheduled') or 0,
            'forfeits': agg.get('forfeits') or 0,
            'unscheduled': agg.get('unscheduled') or 0,
            'avg_dur': agg.get('avg_dur'),
        }

    @classmethod
    def _build_stat_cards(
        cls,
        tournament: Tournament,
        reg_stats: Dict[str, int],
        payment_stats: Dict[str, int],
        match_stats: Dict[str, int],
        dispute_stats: Dict[str, int],
    ) -> List[Dict[str, Any]]:
        """Build the 4-column stat card grid for the overview."""
        cap = tournament.max_participants or 0
        cap_label = f"/ {cap} Cap" if cap else ""

        return [
            {
                'key': 'registrations',
                'label': 'Active Roster',
                'value': reg_stats['confirmed'],
                'detail': cap_label,
                'color': 'theme',
            },
            {
                'key': 'payments',
                'label': 'Payments Verified',
                'value': payment_stats['verified'],
                'detail': f"/ {payment_stats['total']} Total" if payment_stats['total'] else '',
                'color': 'success',
            },
            {
                'key': 'matches',
                'label': 'Matches Played',
                'value': match_stats['completed'],
                'detail': f"/ {match_stats['total']} Total" if match_stats['total'] else '',
                'color': 'theme',
            },
            {
                'key': 'disputes',
                'label': 'Active Disputes',
                'value': dispute_stats['open'] + dispute_stats['under_review'],
                'detail': '',
                'color': 'danger' if (dispute_stats['open'] + dispute_stats['under_review']) > 0 else 'theme',
            },
        ]

    @classmethod
    def _get_transitions(cls, tournament: Tournament) -> List[Dict[str, Any]]:
        """Get valid transition targets with guard-check results."""
        allowed = TournamentLifecycleService.allowed_transitions(tournament)
        transitions = []

        # Human-readable labels
        labels = {
            'draft': 'Draft',
            'pending_approval': 'Send for approval',
            'published': 'Publish',
            'registration_open': 'Open registration',
            'registration_closed': 'Close registration',
            'live': 'Go live',
            'completed': 'Finish the event',
            'archived': 'Archive',
            'cancelled': 'Cancel the event',
        }

        for target in sorted(allowed, key=list(labels).index):  # in the order an event runs, cancelling last
            can, reason = TournamentLifecycleService.can_transition(tournament, target)
            transitions.append({
                'to_status': target,
                'label': labels.get(target, target.replace('_', ' ').title()),
                'can_transition': can,
                'reason': reason,
            })

        return transitions

    @staticmethod
    def _create_version(tournament: Tournament, actor, summary: str) -> TournamentVersion:
        latest = tournament.versions.order_by('-version_number').first()
        next_num = (latest.version_number + 1) if latest else 1
        return TournamentVersion.objects.create(
            tournament=tournament,
            version_number=next_num,
            version_data={
                'status': tournament.status,
                'config': tournament.config,
                'timestamp': timezone.now().isoformat(),
            },
            change_summary=summary,
            changed_by=actor,
        )

    # ── S28: Countdown Timers ─────────────────────────────────────────

    @classmethod
    def _get_countdowns(
        cls,
        tournament: Tournament,
        *,
        upcoming_matches: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """Return countdown timers for key tournament milestones."""
        now = timezone.now()
        countdowns = []

        # Registration close countdown
        if hasattr(tournament, 'registration_end') and tournament.registration_end:
            if tournament.registration_end > now:
                delta = tournament.registration_end - now
                countdowns.append({
                    'label': 'Registration closes',
                    'target': tournament.registration_end.isoformat(),
                    'seconds_remaining': int(delta.total_seconds()),
                    'type': 'registration',
                })

        # Tournament start countdown
        if hasattr(tournament, 'tournament_start') and tournament.tournament_start:
            if tournament.tournament_start > now:
                delta = tournament.tournament_start - now
                countdowns.append({
                    'label': 'Tournament starts',
                    'target': tournament.tournament_start.isoformat(),
                    'seconds_remaining': int(delta.total_seconds()),
                    'type': 'start',
                })

        # Next match countdown (reuse already-fetched upcoming match when available)
        next_scheduled = None
        if upcoming_matches:
            for item in upcoming_matches:
                raw = item.get('scheduled_time')
                if not raw:
                    continue
                try:
                    from django.utils.dateparse import parse_datetime
                    dt = parse_datetime(raw)
                except Exception:
                    dt = None
                if dt and dt > now:
                    next_scheduled = dt
                    break

        if not next_scheduled:
            next_match = Match.objects.filter(
                tournament=tournament,
                state__in=['scheduled', 'check_in', 'ready'],
                scheduled_time__gt=now,
            ).order_by('scheduled_time').only('scheduled_time').first()
            if next_match and next_match.scheduled_time:
                next_scheduled = next_match.scheduled_time

        if next_scheduled:
            delta = next_scheduled - now
            countdowns.append({
                'label': 'Next Match',
                'target': next_scheduled.isoformat(),
                'seconds_remaining': int(delta.total_seconds()),
                'type': 'match',
            })

        # Check-in window
        config = tournament.config or {}
        checkin_cfg = config.get('checkin', {})
        if isinstance(checkin_cfg, dict) and checkin_cfg.get('open'):
            deadline = checkin_cfg.get('deadline')
            if deadline:
                try:
                    from django.utils.dateparse import parse_datetime
                    dt = parse_datetime(deadline)
                    if dt and dt > now:
                        delta = dt - now
                        countdowns.append({
                            'label': 'Check-in Closes',
                            'target': dt.isoformat(),
                            'seconds_remaining': int(delta.total_seconds()),
                            'type': 'checkin',
                        })
                except (ValueError, TypeError):
                    pass

        return countdowns

    # ── S28: Quick Actions ────────────────────────────────────────────

    @classmethod
    def _get_quick_actions(cls, tournament: Tournament) -> List[Dict[str, Any]]:
        """
        Return context-sensitive quick-launch actions based on current state.
        Actions are buttons shown in the overview for common one-click operations.
        """
        actions = []
        status = tournament.status

        # Override status to 'completed' when the truth helper says so —
        # otherwise we'd surface "Start Tournament" / live-only actions on a
        # tournament whose bracket is already done.
        try:
            from apps.tournaments.services.completion_truth import (
                is_tournament_effectively_completed,
            )
            if status not in ('completed', 'archived', 'cancelled'):
                if is_tournament_effectively_completed(tournament):
                    status = 'completed'
        except Exception:
            pass

        if status == 'draft':
            actions.append({
                'id': 'open_registration',
                'label': 'Open Registration',
                'icon': 'user-plus',
                'action': 'transition',
                'target': 'registration_open',
            })

        elif status == 'registration_open':
            actions.append({
                'id': 'close_registration',
                'label': 'Close Registration',
                'icon': 'user-x',
                'action': 'transition',
                'target': 'registration_closed',
            })
            actions.append({
                'id': 'open_checkin',
                'label': 'Open Check-in',
                'icon': 'check-square',
                'action': 'api',
                'endpoint': 'checkin/open/',
                'method': 'POST',
            })

        elif status == 'registration_closed':
            actions.append({
                'id': 'open_checkin',
                'label': 'Open Check-in',
                'icon': 'check-square',
                'action': 'api',
                'endpoint': 'checkin/open/',
                'method': 'POST',
            })
            # Draw Director if group stage exists
            if tournament.format in ('group_playoff', 'group_stage', 'round_robin'):
                actions.append({
                    'id': 'draw_director',
                    'label': 'Live Draw Ceremony',
                    'icon': 'radio',
                    'action': 'link',
                    'target': f'/tournaments/{tournament.slug}/draw/director/',
                })
            actions.append({
                'id': 'start_tournament',
                'label': 'Start Tournament',
                'icon': 'play',
                'action': 'transition',
                'target': Tournament.LIVE,
            })

        elif status == Tournament.LIVE:
            actions.append({
                'id': 'broadcast_update',
                'label': 'Broadcast Update',
                'icon': 'megaphone',
                'action': 'tab',
                'target': 'announcements',
            })
            # Draw Director if group stage exists and is active
            if tournament.format in ('group_playoff', 'group_stage', 'round_robin'):
                actions.append({
                    'id': 'draw_director',
                    'label': 'Live Draw Ceremony',
                    'icon': 'radio',
                    'action': 'link',
                    'target': f'/tournaments/{tournament.slug}/draw/director/',
                })
            actions.append({
                'id': 'view_brackets',
                'label': 'View Brackets',
                'icon': 'git-branch',
                'action': 'tab',
                'target': 'brackets',
            })
            actions.append({
                'id': 'manage_disputes',
                'label': 'Manage Disputes',
                'icon': 'shield-alert',
                'action': 'tab',
                'target': 'disputes',
            })

        elif status in ('completed', 'finalized'):
            actions.append({
                'id': 'results_achievements',
                'label': 'Results & Achievements',
                'icon': 'trophy',
                'action': 'tab',
                'target': 'results-achievements',
            })
            actions.append({
                'id': 'export_results',
                'label': 'Export Results',
                'icon': 'download',
                'action': 'api',
                'endpoint': 'standings/export/',
                'method': 'GET',
            })
            actions.append({
                'id': 'archive_overview',
                'label': 'Archive / Overview',
                'icon': 'archive',
                'action': 'tab',
                'target': 'overview',
            })

        return actions

    # ── S30: Overview Inline Stats & Activity ───────────────────────

    @classmethod
    def _build_quick_stats(
        cls,
        tournament: Tournament,
        reg_stats: Dict[str, int],
        match_stats: Dict[str, int],
    ) -> Dict[str, Any]:
        """Build quick stats payload expected by overview sidebar cards."""
        total_matches = match_stats.get('total', 0)
        completed_matches = match_stats.get('completed', 0)
        completion_pct = round((completed_matches / total_matches) * 100, 1) if total_matches else 0

        total_regs = reg_stats.get('total', 0)
        checked_in = reg_stats.get('checked_in', 0)
        disqualified = reg_stats.get('disqualified', 0)
        dq_rate = round((disqualified / total_regs) * 100, 1) if total_regs else 0

        avg_duration_minutes = None
        avg_dur = match_stats.get('avg_dur')
        if avg_dur:
            avg_duration_minutes = int(avg_dur.total_seconds() // 60)

        return {
            'matches': {
                'completion_pct': completion_pct,
                'avg_duration_minutes': avg_duration_minutes,
                'in_progress': match_stats.get('live', 0),
                'forfeits': match_stats.get('forfeits', 0) or 0,
            },
            'participants': {
                'checked_in': checked_in,
                'dq_rate_pct': dq_rate,
            },
        }

    @classmethod
    def _get_recent_activity(cls, tournament: Tournament, limit: int = 6) -> List[Dict[str, Any]]:
        """Return lightweight activity log entries for overview without extra API request."""
        rows = list(
            AuditLog.objects
            .filter(tournament_id=tournament.id)
            .values('id', 'action', 'metadata', 'timestamp', 'user__username')
            .order_by('-timestamp')[:limit]
        )

        items: List[Dict[str, Any]] = []
        for row in rows:
            metadata = row.get('metadata') if isinstance(row.get('metadata'), dict) else {}
            items.append({
                'id': row.get('id'),
                'action': row.get('action'),
                'summary': describe_action(row.get('action'), metadata.get('detail'))[0],
                'username': row.get('user__username') or 'system',
                'detail': metadata.get('detail') if isinstance(metadata.get('detail'), dict) else {},
                'created_at': row.get('timestamp').isoformat() if row.get('timestamp') else '',
            })
        return items
