"""
TOC Matches Service — Sprint 6 + Sprint 9 (Match Verification).

Wraps MatchService, handles match listing, scoring, Match Medic
(pause/resume), reschedule requests, forfeits, notes, media, stations,
and Sprint 9 match verification split-screen API.

PRD: §6.1–§6.10, §9.1 (Match Verification Split-Screen)
"""

from __future__ import annotations

import logging
from math import ceil
from typing import Any, Dict, List, Optional

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Count
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.tournaments.models.match import Match
from apps.tournaments.models.match_operations import (
    BroadcastStation,
    MatchMedia,
    MatchServerSelection,
    RescheduleRequest,
)
from apps.tournaments.models.result_submission import (
    MatchResultSubmission,
    ResultVerificationLog,
)
from apps.tournaments.models.dispute import DisputeRecord
from apps.tournaments.models.tournament import Tournament
from apps.tournaments.services.match_service import MatchService
from apps.tournaments.services.match_read_model import shootout_score

try:
    from apps.tournaments.models import GroupStanding
except ImportError:
    GroupStanding = None

logger = logging.getLogger(__name__)

# Full-time screen stats beyond the form's own fields; read from the result screenshot and shown in the Match Center.
_FOOTBALL_EXTRA_STATS = ('passes_attempted', 'fouls', 'offsides', 'corner_kicks', 'free_kicks', 'crosses',
                         'interceptions', 'tackles', 'saves')
# Every stat on the eFootball full-time screen, with the largest value accepted.
_FOOTBALL_STAT_LIMITS = {
    'possession_pct': 100, 'shots': 99, 'shots_on_target': 99, 'passes_completed': 9999,
    'pass_accuracy_pct': 100, 'passes_attempted': 9999,
    **{key: 999 for key in _FOOTBALL_EXTRA_STATS if key != 'passes_attempted'},
}


_PURE_KNOCKOUT_FORMATS = frozenset({
    'single_elimination',
    'double_elimination',
})

# Formats whose later phase becomes a knockout bracket. Group-stage matches
# in these formats still need to read as 'group_stage' — bracket_id linkage
# decides per-match.
_HYBRID_KNOCKOUT_FORMATS = frozenset({
    'group_playoff',
})


from apps.tournaments.services.round_naming import (
    knockout_round_label as _knockout_round_label,
)


class TOCMatchesService:
    """Match operations for the TOC Matches tab."""

    # ── S6-B1: Match list ─────────────────────────────────────

    @classmethod
    def get_matches(
        cls,
        tournament: Tournament,
        *,
        round_number: Optional[int] = None,
        state: Optional[str] = None,
        search: Optional[str] = None,
        group: Optional[str] = None,
        stage: Optional[str] = None,
        page: int = 1,
        page_size: int = 60,
    ) -> Dict[str, Any]:
        page = max(1, int(page or 1))
        page_size = int(page_size or 60)
        page_size = min(120, max(10, page_size))

        # Canonical read model — authoritative source for stage/round_number.
        # We filter on the canonical (BracketNode-backed) round_number and
        # stage, then pull the corresponding Match rows for full serialisation.
        from apps.tournaments.services.match_read_model import MatchReadModel
        read_model = MatchReadModel.for_tournament(tournament)
        canonical_views = read_model.filter(
            stage=stage if stage else None,
            round_number=int(round_number) if round_number else None,
            search=search if search else None,
        )
        # Build an id → view map so the serialization path can overlay
        # canonical stage/round_label onto each Match.
        view_by_id = {v['match_id']: v for v in canonical_views}
        visible_match_ids = list(view_by_id.keys())

        qs = Match.objects.filter(
            tournament=tournament,
            is_deleted=False,
            pk__in=visible_match_ids,
        ).order_by('round_number', 'match_number')
        if group:
            qs = qs.filter(lobby_info__group_label=group)

        state_counts = {
            str(row.get('state') or ''): int(row.get('count') or 0)
            for row in qs.order_by().values('state').annotate(count=Count('id'))
            if row.get('state')
        }
        if state:  # after the counts, so every filter button keeps its number
            qs = qs.filter(state__in=state.split(','))

        qs = qs.only(
            'id',
            'tournament_id',
            'round_number',
            'match_number',
            'participant1_id',
            'participant1_name',
            'participant2_id',
            'participant2_name',
            'participant1_score',
            'participant2_score',
            'state',
            'winner_id',
            'loser_id',
            'scheduled_time',
            'started_at',
            'completed_at',
            'stream_url',
            'lobby_info',
            'bracket_id',
            'participant1_checked_in',
            'participant2_checked_in',
            'check_in_deadline',
            'best_of',
            'game_scores',
        )

        total = qs.count()
        offset = (page - 1) * page_size
        page_matches = list(qs[offset:offset + page_size])
        participant_ids = set()
        for match in page_matches:
            if match.participant1_id:
                participant_ids.add(match.participant1_id)
            if match.participant2_id:
                participant_ids.add(match.participant2_id)

        group_cache = cls._build_group_cache(tournament, participant_ids=participant_ids)
        participant_media_map = cls._build_participant_media_map(tournament, participant_ids=participant_ids)

        # Pre-load bracket round names for knockout matches.
        # Derive total_rounds for the tournament so we can label knockout
        # matches as Quarterfinal/Semifinal/Final even when bracket linkage
        # is missing (single_elim/double_elim tournaments where matches
        # were generated without bracket_id assignment).
        tournament_format = (getattr(tournament, 'format', '') or '').lower()
        max_round_in_page = max(
            (int(m.round_number or 0) for m in page_matches),
            default=0,
        )
        try:
            total_rounds = max(
                int(r or 0)
                for r in Match.objects.filter(
                    tournament=tournament, is_deleted=False,
                ).values_list('round_number', flat=True)
            ) if page_matches else 0
        except (ValueError, TypeError):
            total_rounds = max_round_in_page

        # Canonical labels/stage come from the read_model built above.
        bracket = read_model.bracket
        total_rounds = read_model.total_rounds
        bracket_round_names = {
            m.id: (view_by_id.get(m.id, {}).get('round_label') or '')
            for m in page_matches
        }

        matches = [
            cls._serialize_match(
                m,
                tournament=tournament,
                group_cache=group_cache,
                participant_media_map=participant_media_map,
                bracket_round_label=bracket_round_names.get(m.id, ''),
                tournament_format=tournament_format,
                canonical_view=view_by_id.get(m.id),
            )
            for m in page_matches
        ]
        # Same codes the bracket draws (P3, QF1, Final) so the TOC, bracket and Match Center agree.
        try:
            from apps.tournaments.services.bracket_view_model import match_codes
            codes = match_codes(tournament) if any(m.bracket_id for m in page_matches) else {}
        except Exception:
            codes = {}
        for row in matches:
            row['match_code'] = codes.get(row.get('id'), '')
        cls._add_display_identities(tournament, matches)

        # Determine current tournament stage
        current_stage = None
        if hasattr(tournament, 'get_current_stage'):
            current_stage = tournament.get_current_stage()

        total_pages = max(1, int(ceil(total / float(page_size)))) if page_size else 1
        has_next = page < total_pages
        has_prev = page > 1

        # Build a stable round filter list from the canonical read model so
        # the dropdown shows Quarterfinals/Semifinals/Final consistently and
        # selecting a round routes to the canonical round_number (which may
        # differ from Match.round_number when bracket node coordinates are
        # authoritative).
        round_options = read_model.round_options()

        return {
            'matches': matches,
            'total_count': total,
            'state_counts': state_counts,
            'current_stage': current_stage,
            'round_options': round_options,
            'pagination': {
                'page': page,
                'page_size': page_size,
                'total_count': total,
                'total_pages': total_pages,
                'has_next': has_next,
                'has_prev': has_prev,
            },
        }

    @classmethod
    def _build_round_options(
        cls,
        *,
        tournament: Tournament,
        tournament_format: str,
        bracket,
        total_rounds: int,
    ) -> List[Dict[str, Any]]:
        """
        Build `[{value, label, stage}]` for the round filter dropdown.

        Routes ALL labels through the canonical helper so the dropdown
        always agrees with match cards.
        """
        from types import SimpleNamespace
        from apps.tournaments.services.match_classification import (
            compute_round_label,
            classify_stage,
            tournament_total_rounds,
        )

        rows = (
            Match.objects.filter(tournament=tournament, is_deleted=False)
            .exclude(round_number__isnull=True)
            .values_list('round_number', 'bracket_id')
            .distinct()
        )
        if not rows:
            return []

        if bracket is None:
            from apps.brackets.models import Bracket as _Bracket
            try:
                bracket = _Bracket.objects.filter(tournament=tournament).first()
            except Exception:
                bracket = None

        full_total_rounds = tournament_total_rounds(tournament, bracket=bracket)

        seen = set()
        options: List[Dict[str, Any]] = []
        for round_number, bracket_id in rows:
            if not round_number or round_number in seen:
                continue
            seen.add(round_number)
            shim = SimpleNamespace(
                round_number=round_number,
                bracket_id=bracket_id,
            )
            label = compute_round_label(
                tournament, shim,
                bracket=bracket,
                total_rounds=full_total_rounds,
            ) or f'Round {round_number}'
            stage = classify_stage(tournament, shim)
            options.append({
                'value': int(round_number),
                'label': label,
                'stage': stage,
            })
        options.sort(key=lambda o: o['value'])
        return options

    # ── S6-B2: Score submission ───────────────────────────────

    @classmethod
    @transaction.atomic  # guard lock on the downstream match and the re-seed commit together
    def submit_score(
        cls,
        match_id: int,
        tournament: Tournament,
        *,
        p1_score: int,
        p2_score: int,
        user_id: int,
        winner_side: Optional[Any] = None,
        football_stats: Optional[Dict[str, Any]] = None,
        admin_note: str = "",
        potm: Optional[int] = None,
        games: Optional[list] = None,
    ) -> Dict[str, Any]:
        # Lock the feeder row so two concurrent corrections serialize (the second sees the first's winner).
        match = Match.objects.select_for_update().get(pk=match_id, tournament=tournament)
        previous_state = match.state
        previous_winner_id = match.winner_id
        normalized_winner_side = cls._normalize_winner_side(winner_side)
        if games is not None:
            match.game_scores, (p1_score, p2_score) = cls._clean_games(match, games)
            if max(p1_score, p2_score) <= match.best_of // 2:
                if previous_state in (Match.COMPLETED, Match.FORFEIT):
                    raise ValueError('These games leave the series undecided. Add the deciding game.')
                if match.state in (Match.SCHEDULED, Match.CHECK_IN, Match.READY):
                    cls._start(match)
                match.participant1_score, match.participant2_score = p1_score, p2_score
                match.save()
                cls._record_organizer_action(match, 'organizer_games', f'Series score {p1_score}-{p2_score} saved.', user_id)
                return cls._serialize_match(match)
        try:
            actor_username = cls._resolve_username(user_id)
            updated = MatchService.organizer_override_score(
                match=match,
                score1=p1_score,
                score2=p2_score,
                reason='TOC organizer score override',
                overridden_by_username=actor_username,
                winner_side=normalized_winner_side,
            )
        except ValidationError as exc:
            raise ValueError(str(exc)) from exc
        except (AttributeError, TypeError) as exc:
            logger.warning('organizer_override_score unavailable (%s), using fallback', exc)
            draw_allowed = cls._draws_allowed_for_match(match)
            match.participant1_score = p1_score
            match.participant2_score = p2_score

            if p1_score == p2_score:
                if draw_allowed:
                    match.winner_id = None
                    match.loser_id = None
                else:
                    if normalized_winner_side == 1:
                        match.winner_id = match.participant1_id
                        match.loser_id = match.participant2_id
                    elif normalized_winner_side == 2:
                        match.winner_id = match.participant2_id
                        match.loser_id = match.participant1_id
                    else:
                        raise ValueError('Tied scores require selecting a winner for this format.')
            elif p1_score > p2_score:
                match.winner_id = match.participant1_id
                match.loser_id = match.participant2_id
            else:
                match.winner_id = match.participant2_id
                match.loser_id = match.participant1_id

            if match.state not in ('completed', 'cancelled'):
                match.state = Match.COMPLETED
                match.completed_at = timezone.now()
            match.save()
            updated = match

        cls._sync_bracket_progression_if_needed(
            updated,
            previous_state=previous_state,
            previous_winner_id=previous_winner_id,
        )
        if football_stats is not None:
            cls._persist_football_stats(updated, football_stats, user_id=user_id)
        if potm is not None:  # Player of the match: 0 clears the pick (the winner is shown), 1 or 2 picks a side
            updated.refresh_from_db(fields=['lobby_info'])
            info = dict(updated.lobby_info or {})
            if potm in (1, 2):
                info['potm'] = potm
            else:
                info.pop('potm', None)
            updated.lobby_info = info
            updated.save(update_fields=['lobby_info'])
        submissions = list(MatchResultSubmission.objects.filter(match=updated, is_archived=False))
        cls._settle_submissions(updated, submissions, user_id, admin_note)
        detail = f'Result {p1_score}-{p2_score} recorded.'
        if admin_note:
            detail += ' Reason: ' + str(admin_note).strip()[:500]
        cls._record_organizer_action(updated, 'organizer_result', detail, user_id)
        return cls._serialize_match(updated)

    @staticmethod
    def _clean_games(match: Match, games: Any):
        """Per-game scores in the shape ``Match.game_scores`` documents, and the games each side won.

        A game may name its ``winner`` (1 or 2): in a MOBA the side with fewer kills can win, and the kills are optional."""
        named = isinstance(games, list) and all(isinstance(game, dict) and game.get('winner') in (1, 2) for game in games)
        if match.best_of < 2 and not named:
            raise ValueError('This match is a single game.')
        if not isinstance(games, list) or not 1 <= len(games) <= match.best_of:
            raise ValueError(f'Enter 1 to {match.best_of} games.')
        rows, wins = [], [0, 0]
        for number, game in enumerate(games, 1):
            winner = game['winner'] if named else None
            try:
                if named and game.get('p1') is None and game.get('p2') is None:
                    p1, p2 = int(winner == 1), int(winner == 2)
                else:
                    p1, p2 = int(game['p1']), int(game['p2'])
            except (KeyError, TypeError, ValueError):
                raise ValueError(f'Enter both scores for game {number}.')
            if not (0 <= p1 <= 999 and 0 <= p2 <= 999):
                raise ValueError(f'The score of game {number} must be between 0 and 999.')
            if p1 == p2 and not named:
                raise ValueError(f'Game {number} cannot end level.')
            if max(wins) > match.best_of // 2:
                raise ValueError(f'The series was already decided before game {number}.')
            slot = winner or (1 if p1 > p2 else 2)
            wins[slot - 1] += 1
            rows.append({'game': number, 'p1': p1, 'p2': p2, 'winner_slot': slot,
                         'map': str(game.get('map') or '').strip()[:60]})
        return rows, wins

    @staticmethod
    def _persist_football_stats(match: Match, payload: Any, *, user_id: int) -> None:
        """Write organizer-entered football stats into ``match.lobby_info``.

        ``payload`` is dropped silently if not a mapping. Per-team values are
        clamped to safe ranges so a bad form post can't poison the JSON
        column. ``goals`` mirrors ``participantN_score`` so the stats card
        stays in sync with the headline score.
        """
        if not isinstance(payload, dict):
            return

        def _team(side_payload, score_fallback):
            if not isinstance(side_payload, dict):
                side_payload = {}

            def _int_clamped(value, *, fallback=0, minimum=0, maximum=999):
                try:
                    parsed = int(float(value))
                except (TypeError, ValueError):
                    parsed = int(fallback)
                return max(minimum, min(maximum, parsed))

            team = {
                'display_name': str(side_payload.get('display_name') or '').strip()[:80],
                'goals': _int_clamped(side_payload.get('goals'), fallback=score_fallback, maximum=99),
                'penalties': _int_clamped(side_payload.get('penalties'), fallback=0, maximum=99),
            }
            # Only the stats that were entered, so "not recorded" never reads as zero in tournament totals.
            for key, maximum in _FOOTBALL_STAT_LIMITS.items():
                if side_payload.get(key) not in (None, ''):
                    team[key] = _int_clamped(side_payload[key], maximum=maximum)
            attempted, completed = team.get('passes_attempted'), team.get('passes_completed')
            if attempted and completed is not None and completed <= attempted:
                team['pass_accuracy_pct'] = round(completed * 100 / attempted)
            return team

        team1 = _team(payload.get('team1'), match.participant1_score or 0)
        team2 = _team(payload.get('team2'), match.participant2_score or 0)
        # ft = full time, aet = after extra time, pens = shoot-out (scores level, shoot-out decides).
        decided_by = str(payload.get('decided_by') or '').lower()
        if decided_by not in ('ft', 'aet', 'pens'):
            decided_by = 'pens' if payload.get('has_penalties') or team1['penalties'] or team2['penalties'] else 'ft'
        if decided_by != 'pens':
            team1['penalties'] = team2['penalties'] = 0

        lobby_info = dict(match.lobby_info or {})
        lobby_info['football_stats'] = {
            'team1': team1,
            'team2': team2,
            'has_penalties': decided_by == 'pens',
            'decided_by': decided_by,
            'updated_at': timezone.now().isoformat(),
            'updated_by': int(user_id) if user_id else None,
        }
        match.lobby_info = lobby_info
        match.save(update_fields=['lobby_info'])

    # ── S6-B3: Mark live ──────────────────────────────────────

    @classmethod
    def mark_live(cls, match_id: int, tournament: Tournament) -> Dict[str, Any]:
        match = Match.objects.get(pk=match_id, tournament=tournament)
        return cls._serialize_match(cls._start(match))

    @staticmethod
    def _start(match: Match) -> Match:
        """The organizer may start a match without waiting for check-in."""
        if not (match.participant1_id and match.participant2_id):
            raise ValueError('Both sides must be known before the match can start.')
        if match.state in (Match.SCHEDULED, Match.CHECK_IN):
            match.state = Match.READY
        try:
            return MatchService.transition_to_live(match)
        except ValidationError as exc:
            raise ValueError('This match cannot be started now.') from exc

    # ── S6-B4/B5: Pause / Resume (Match Medic) ───────────────

    @classmethod
    def pause_match(cls, match_id: int, tournament: Tournament) -> Dict[str, Any]:
        match = Match.objects.get(pk=match_id, tournament=tournament)
        if match.state != Match.LIVE:
            raise ValueError('Only live matches can be paused.')
        match.lobby_info['paused'] = True
        match.lobby_info['paused_at'] = timezone.now().isoformat()
        match.save(update_fields=['lobby_info'])
        return cls._serialize_match(match)

    @classmethod
    def resume_match(cls, match_id: int, tournament: Tournament) -> Dict[str, Any]:
        match = Match.objects.get(pk=match_id, tournament=tournament)
        if not match.lobby_info.get('paused'):
            raise ValueError('Match is not paused.')
        match.lobby_info['paused'] = False
        match.lobby_info['resumed_at'] = timezone.now().isoformat()
        match.save(update_fields=['lobby_info'])
        return cls._serialize_match(match)

    # ── S6-B6: Force-complete ─────────────────────────────────

    @classmethod
    def _record_organizer_action(cls, match, action: str, detail: str, user_id: int) -> None:
        """Match history entry: who did it, and that it came from the organizer rather than the players."""
        from apps.tournaments.services.evidence_flagging import _write_audit_entry
        _write_audit_entry(match=match, action=action, user_id=user_id,
                           detail=f'{detail} Entered by organizer {cls._resolve_username(user_id)}.')

    @classmethod
    def force_complete(cls, match_id: int, tournament: Tournament, *, user_id: int) -> Dict[str, Any]:
        match = Match.objects.get(pk=match_id, tournament=tournament)
        if not (match.winner_id or match.participant1_score or match.participant2_score):
            raise ValueError('This match has no result yet. Save the score or record a forfeit first.')
        previous_state = match.state
        previous_winner_id = match.winner_id
        match.state = Match.COMPLETED
        match.completed_at = timezone.now()
        match.lobby_info['force_completed_by'] = user_id
        match.save(update_fields=['state', 'completed_at', 'lobby_info'])
        cls._record_organizer_action(match, 'organizer_completed', 'Match marked complete.', user_id)
        cls._sync_bracket_progression_if_needed(
            match,
            previous_state=previous_state,
            previous_winner_id=previous_winner_id,
        )
        return cls._serialize_match(match)

    @classmethod
    @transaction.atomic
    def reset_match(cls, match_id: int, tournament: Tournament, *, user_id: int) -> Dict[str, Any]:
        """Reset score, verification artifacts, and state for a match."""
        match = Match.objects.select_for_update().get(pk=match_id, tournament=tournament)

        # Clearing a decided winner would leave the next round (or a completed tournament) built on it.
        blocked = MatchService.reset_block_reason(match)
        if blocked:
            raise ValueError(blocked)

        # P3 — Soft-archive previous submissions instead of deleting them.
        # Participant-uploaded evidence (proof_screenshot files, proof URLs)
        # must remain available for audit/post-mortem until tournament
        # completion. Hard-deleting would permanently destroy screenshots
        # before the retention policy has run, violating the product rule.
        # Archived submissions are excluded from all active result/comparison
        # queries but remain visible in the Evidence tab "Previous Attempt"
        # section.
        active_submission_ids = list(
            MatchResultSubmission.objects.filter(match=match, is_archived=False)
            .values_list("id", flat=True)
        )
        if active_submission_ids:
            MatchResultSubmission.objects.filter(
                id__in=active_submission_ids,
            ).update(
                is_archived=True,
                archived_at=timezone.now(),
                archived_reason=f"Match reset by admin (user_id={user_id})",
            )
        # Cascade soft-archive to linked verification logs and disputes.
        # (DisputeRecord rows are left intact — they may be needed for audit.)
        if active_submission_ids:
            ResultVerificationLog.objects.filter(
                submission_id__in=active_submission_ids,
            ).delete()

        lobby_info = dict(match.lobby_info or {})
        for key in ('paused', 'paused_at', 'resumed_at', 'force_completed_by', 'score_override', 'forfeit', 'forfeit_reason',
                    'forfeited_at', 'forfeiting_participant_id', 'no_show_auto_dq', 'no_show_at', 'no_show_reason',
                    'lobby_auto_closed', 'lobby_closed_at', 'lobby_closed_reason', 'football_stats', 'potm'):
            lobby_info.pop(key, None)
        match.player_stats.all().delete()
        match.map_player_stats.all().delete()

        workflow = lobby_info.get('match_lobby_workflow')
        if isinstance(workflow, dict):
            workflow['result_status'] = 'pending'
            workflow.pop('final_result', None)
            workflow.pop('result_submissions', None)
            # Hardening (P3): clear staged override so a pending score-stage
            # left by an admin before reset does not silently persist. Evidence
            # screenshots are NOT deleted — only the staged metadata in the
            # workflow dict. This is safe: screenshots live on
            # MatchResultSubmission rows which reset_match deletes separately.
            staged = workflow.pop('staged_override', None)
            if staged:
                # Log the clearance so the timeline shows what happened.
                try:
                    from apps.tournaments.services.evidence_flagging import (
                        _write_audit_entry,
                    )
                    _write_audit_entry(
                        match=match,
                        action='staged_override_cleared_by_reset',
                        detail=(
                            f"Staged override ({staged.get('participant1_score')}–"
                            f"{staged.get('participant2_score')}) cleared by reset. "
                            f"Original staging: by {staged.get('by_username','?')} "
                            f"at {staged.get('staged_at','?')}."
                        ),
                        user_id=user_id,
                        automated=False,
                    )
                except Exception:
                    pass
            # Clear OCR review flags — they no longer apply once the match
            # is reset and submissions are deleted.
            if workflow.get('result_status') in {
                'score_staged_for_override', 'ocr_review_needed',
                'staff_review_required', 'ocr_verified_candidate',
                'ocr_accepted_pending_verify', 'admin_score_overridden',
            }:
                workflow['result_status'] = 'pending'
            if str(workflow.get('phase') or '').lower() in ('results', 'completed'):
                workflow['phase'] = 'lobby_setup'
            # Clear evidence timeline accumulated up to this point (fresh start).
            # Keep timeline KEY but make it empty — the timeline reset is itself
            # recorded by the reset entry written below.
            lobby_info['evidence_timeline'] = []
            lobby_info['match_lobby_workflow'] = workflow

        match.participant1_score = 0
        match.participant2_score = 0
        match.game_scores = []
        match.winner_id = None
        match.loser_id = None
        match.started_at = None
        match.completed_at = None

        if match.participant1_checked_in and match.participant2_checked_in:
            match.state = Match.READY
        elif match.participant1_checked_in or match.participant2_checked_in:
            match.state = Match.CHECK_IN
        else:
            match.state = Match.SCHEDULED

        lobby_info['reset'] = {
            'reset_at': timezone.now().isoformat(),
            'reset_by_user_id': user_id,
        }
        match.lobby_info = lobby_info
        match.save(
            update_fields=[
                'state',
                'participant1_score',
                'participant2_score',
                'game_scores',
                'winner_id',
                'loser_id',
                'started_at',
                'completed_at',
                'lobby_info',
                'updated_at',
            ]
        )
        return cls._serialize_match(match)

    # ── S6-B7: Reschedule ────────────────────────────────────

    @classmethod
    def request_reschedule(
        cls,
        match_id: int,
        tournament: Tournament,
        *,
        new_time: str,
        reason: str = '',
        user_id: int,
    ) -> Dict[str, Any]:
        match = Match.objects.get(pk=match_id, tournament=tournament)
        new_time = parse_datetime(str(new_time or ''))
        if not new_time:
            raise ValueError('Choose a valid new date and time.')
        if timezone.is_naive(new_time):
            new_time = timezone.make_aware(new_time)
        req = RescheduleRequest.objects.create(
            match=match,
            requested_by_id=user_id,
            old_time=match.scheduled_time,
            new_time=new_time,
            reason=reason,
        )
        return {
            'id': str(req.id),
            'match_id': match.id,
            'old_time': req.old_time.isoformat() if req.old_time else None,
            'new_time': req.new_time.isoformat(),
            'reason': req.reason,
            'status': req.status,
        }

    # ── S6-B8: Forfeit ───────────────────────────────────────

    @classmethod
    def forfeit_match(
        cls,
        match_id: int,
        tournament: Tournament,
        *,
        forfeiter_id: int,
        user_id: int,
    ) -> Dict[str, Any]:
        match = Match.objects.get(pk=match_id, tournament=tournament)
        locked = MatchService.group_result_lock_reason(match)
        if locked:
            raise ValueError(locked)
        previous_state = match.state
        previous_winner_id = match.winner_id
        try:
            if forfeiter_id == match.participant1_id:
                forfeiting_participant = 1
            elif forfeiter_id == match.participant2_id:
                forfeiting_participant = 2
            else:
                raise ValueError('Forfeiter must be one of the match participants.')

            actor_username = cls._resolve_username(user_id)
            updated = MatchService.organizer_forfeit_match(
                match=match,
                forfeiting_participant=forfeiting_participant,
                reason='TOC organizer forfeit',
                forfeited_by_username=actor_username,
            )
        except (AttributeError, TypeError) as exc:
            logger.warning('organizer_forfeit_match unavailable (%s), using fallback', exc)
            match.state = Match.FORFEIT
            match.loser_id = forfeiter_id
            if match.participant1_id == forfeiter_id:
                match.winner_id = match.participant2_id
            else:
                match.winner_id = match.participant1_id
            match.completed_at = timezone.now()
            match.save()
            updated = match

        cls._sync_bracket_progression_if_needed(
            updated,
            previous_state=previous_state,
            previous_winner_id=previous_winner_id,
        )
        cls._record_organizer_action(updated, 'organizer_forfeit', 'Forfeit recorded.', user_id)
        return cls._serialize_match(updated)

    # ── S6-B9: Match notes ───────────────────────────────────

    @classmethod
    def add_note(cls, match_id: int, tournament: Tournament, *, text: str, user_id: int) -> Dict[str, Any]:
        match = Match.objects.get(pk=match_id, tournament=tournament)
        notes = match.lobby_info.get('notes', [])
        notes.append({
            'text': text,
            'user_id': user_id,
            'created_at': timezone.now().isoformat(),
        })
        match.lobby_info['notes'] = notes
        match.save(update_fields=['lobby_info'])
        return {'notes': notes}

    # ── S6-B10: Match media ──────────────────────────────────

    @classmethod
    def get_media(cls, match_id: int, tournament: Tournament) -> List[Dict[str, Any]]:
        qs = MatchMedia.objects.filter(match_id=match_id, match__tournament=tournament)
        return [
            {
                'id': str(m.id),
                'media_type': m.media_type,
                'url': m.url,
                'file_url': reverse("dashboard:competitive_match_media_file", args=[m.pk]) if m.file else '',
                'description': m.description,
                'is_evidence': m.is_evidence,
                'created_at': m.created_at.isoformat(),
            }
            for m in qs
        ]

    @classmethod
    def upload_media(
        cls,
        match_id: int,
        tournament: Tournament,
        *,
        media_type: str = 'screenshot',
        url: str = '',
        description: str = '',
        is_evidence: bool = False,
        user_id: int,
    ) -> Dict[str, Any]:
        match = Match.objects.get(pk=match_id, tournament=tournament)
        media = MatchMedia.objects.create(
            match=match,
            uploaded_by_id=user_id,
            media_type=media_type,
            url=url,
            description=description,
            is_evidence=is_evidence,
        )
        return {
            'id': str(media.id),
            'media_type': media.media_type,
            'url': media.url,
            'description': media.description,
            'is_evidence': media.is_evidence,
        }

    # ── Stations ─────────────────────────────────────────────

    @classmethod
    def get_stations(cls, tournament: Tournament) -> List[Dict[str, Any]]:
        qs = BroadcastStation.objects.filter(tournament=tournament).select_related('assigned_match')
        return [
            {
                'id': str(s.id),
                'name': s.name,
                'stream_url': s.stream_url,
                'status': s.status,
                'assigned_match_id': s.assigned_match_id,
                'assigned_match_label': str(s.assigned_match) if s.assigned_match else None,
            }
            for s in qs
        ]

    @classmethod
    def assign_station(
        cls,
        station_id: str,
        tournament: Tournament,
        *,
        match_id: int,
    ) -> Dict[str, Any]:
        station = BroadcastStation.objects.get(pk=station_id, tournament=tournament)
        match = Match.objects.get(pk=match_id, tournament=tournament)
        station.assigned_match = match
        station.status = BroadcastStation.LIVE
        station.save(update_fields=['assigned_match', 'status'])
        return {
            'id': str(station.id),
            'name': station.name,
            'assigned_match_id': match.id,
            'status': station.status,
        }

    # ── S9-B1: Match detail (composite) ─────────────────────

    @classmethod
    def get_match_detail(
        cls,
        match_id: int,
        tournament: Tournament,
    ) -> Dict[str, Any]:
        """Return enriched match data with submissions, media, disputes, notes."""
        match = Match.objects.get(pk=match_id, tournament=tournament)

        # Canonical participant resolution — bracket node beats raw TBA Match.
        try:
            from apps.tournaments.services.match_read_model import MatchReadModel
            _detail_rm = MatchReadModel.for_tournament(tournament)
            _detail_canonical_view = _detail_rm.by_id(match.id)
        except Exception:
            _detail_canonical_view = None

        # Active submissions only (is_archived=False). Archived submissions
        # (from prior match resets) are fetched separately and surfaced in
        # the "Previous Attempt Evidence" section of the Evidence tab.
        submissions = list(
            MatchResultSubmission.objects.filter(match=match, is_archived=False)
            .select_related('submitted_by_user')
            .order_by('submitted_at')
        )
        archived_submissions = list(
            MatchResultSubmission.objects.filter(match=match, is_archived=True)
            .select_related('submitted_by_user')
            .order_by('-archived_at')
        )

        # RP-fix — Serialize submissions with full evidence surfaces.
        # Previously only ``proof_screenshot_url`` (the external-URL field)
        # was returned; the ``proof_screenshot`` ImageField (where
        # participants actually upload from the match room) was dropped, so
        # TOC's Evidence tab appeared empty even when both sides had
        # screenshots. Also resolves each submission's side (1/2) for the
        # FE so it can group "Team A submissions" vs "Team B submissions"
        # without re-querying the match.
        p1_team_id = getattr(match, 'participant1_id', None)
        p2_team_id = getattr(match, 'participant2_id', None)
        subs_data = []
        for s in submissions:
            file_url = ''
            try:
                if s.proof_screenshot:
                    file_url = reverse("dashboard:competitive_match_proof_file", args=[s.pk])
            except (ValueError, AttributeError):
                file_url = ''
            # The single ``screenshot_url`` field FE should consume — prefers
            # uploaded image, falls back to external URL, empty when neither.
            primary_url = file_url or (s.proof_screenshot_url or '')

            # Resolve which side this submission belongs to. Falls back to
            # raw_result_payload.side for staff overrides where team_id may
            # be null.
            side = None
            if s.submitted_by_team_id is not None:
                if s.submitted_by_team_id == p1_team_id:
                    side = 1
                elif s.submitted_by_team_id == p2_team_id:
                    side = 2
            if side is None and isinstance(s.raw_result_payload, dict):
                raw_side = s.raw_result_payload.get('side')
                try:
                    raw_side = int(raw_side)
                    if raw_side in (1, 2):
                        side = raw_side
                except (TypeError, ValueError):
                    pass

            # Extract per-side score from the payload so the FE doesn't have
            # to parse raw JSON.
            payload = s.raw_result_payload if isinstance(s.raw_result_payload, dict) else {}
            try:
                score_for = int(payload.get('score_for') or 0)
            except (TypeError, ValueError):
                score_for = 0
            try:
                score_against = int(payload.get('score_against') or 0)
            except (TypeError, ValueError):
                score_against = 0

            subs_data.append({
                'id': s.id,
                'submitted_by_user_id': s.submitted_by_user_id,
                'submitted_by_name': (
                    getattr(s.submitted_by_user, 'username', '')
                    or str(s.submitted_by_user_id)
                ),
                'submitted_by_team_id': s.submitted_by_team_id,
                'side': side,
                'game_number': s.game_number,
                'score_for': score_for,
                'score_against': score_against,
                'raw_result_payload': payload,
                # Canonical screenshot URL (uploaded file preferred, external URL fallback).
                'screenshot_url': primary_url,
                # Backwards-compat — keep the original field for any consumer
                # that already reads it, plus expose the file URL separately.
                'proof_screenshot_url': s.proof_screenshot_url or '',
                'proof_screenshot_file_url': file_url,
                'status': s.status,
                'source': s.source,
                'submitted_at': s.submitted_at.isoformat() if s.submitted_at else None,
                'confirmed_at': s.confirmed_at.isoformat() if s.confirmed_at else None,
                'finalized_at': s.finalized_at.isoformat() if s.finalized_at else None,
                'submitter_notes': s.submitter_notes,
                'organizer_notes': s.organizer_notes,
                # P3 — OCR pipeline status surfaces. All five fields present so
                # the FE can render scan-status badges without re-querying.
                'ocr_status': getattr(s, 'ocr_status', '') or '',
                'ocr_extracted': getattr(s, 'ocr_extracted', None) or {},
                'ocr_confidence': getattr(s, 'ocr_confidence', None),
                'ocr_error': getattr(s, 'ocr_error', '') or '',
                'ocr_processed_at': (
                    s.ocr_processed_at.isoformat()
                    if getattr(s, 'ocr_processed_at', None) else None
                ),
            })

        # Media
        media_qs = MatchMedia.objects.filter(match=match).order_by('-created_at')
        media_data = [
            {
                'id': str(m.id),
                'media_type': m.media_type,
                'url': m.url,
                'file_url': reverse("dashboard:competitive_match_media_file", args=[m.pk]) if m.file else '',
                'description': m.description,
                'is_evidence': m.is_evidence,
                'created_at': m.created_at.isoformat(),
            }
            for m in media_qs
        ]

        # Disputes (via submissions)
        sub_ids = [s.id for s in submissions]
        disputes = []
        if sub_ids:
            dispute_qs = DisputeRecord.objects.filter(
                submission_id__in=sub_ids
            ).select_related('opened_by_user').order_by('-opened_at')
            for d in dispute_qs:
                disputes.append({
                    'id': d.id,
                    'status': d.status,
                    'reason_code': d.reason_code,
                    'description': d.description,
                    'resolution_notes': d.resolution_notes,
                    'opened_by_name': (
                        getattr(d.opened_by_user, 'username', '')
                        if d.opened_by_user else ''
                    ),
                    'opened_at': d.opened_at.isoformat() if d.opened_at else None,
                    'resolved_at': d.resolved_at.isoformat() if d.resolved_at else None,
                })

        # Notes from lobby_info
        notes = match.lobby_info.get('notes', [])

        # ── Verification status (smart mismatch detection) ──
        verification_status = cls._compute_verification_status(match, submissions)

        # ── P3.2 — Backend OCR evidence comparison (authoritative source). ──
        # FE renders from this dict instead of reimplementing comparison logic.
        # We pass the two latest per-side submissions.
        sub_by_side: dict[int, MatchResultSubmission] = {}
        for s in submissions:
            # side is the resolved value we computed above; here we re-derive
            # it quickly from the serialized data since we already have it.
            pass  # build below from the stored objects
        # Rebuild per-side lookup from the DB objects (same logic as serializer).
        p1_team = getattr(match, 'participant1_id', None)
        p2_team = getattr(match, 'participant2_id', None)
        sub_by_team: dict = {}
        for s in submissions:
            tid = s.submitted_by_team_id
            if tid not in sub_by_team or (s.submitted_at and (
                sub_by_team[tid].submitted_at is None
                or s.submitted_at >= sub_by_team[tid].submitted_at
            )):
                sub_by_team[tid] = s
        side1_sub = sub_by_team.get(p1_team) if p1_team else None
        side2_sub = sub_by_team.get(p2_team) if p2_team else None

        evidence_comparison: dict = {}
        try:
            from apps.tournaments.services.evidence_flagging import (
                compute_evidence_comparison,
                compute_per_game_comparison,
            )
            evidence_comparison = compute_evidence_comparison(side1_sub, side2_sub, match=match)
        except Exception as _cmp_err:
            evidence_comparison = {
                "state": "inconclusive",
                "recommendation": "pending",
                "reason": str(_cmp_err),
            }

        # Serialize archived submissions (muted display, no action buttons).
        def _serialize_archived(s):
            file_url = ''
            try:
                if s.proof_screenshot:
                    file_url = reverse("dashboard:competitive_match_proof_file", args=[s.pk])
            except (ValueError, AttributeError):
                file_url = ''
            primary_url = file_url or (s.proof_screenshot_url or '')
            return {
                'id': s.id,
                'submitted_by_name': (
                    getattr(s.submitted_by_user, 'username', '')
                    or str(s.submitted_by_user_id)
                ),
                'submitted_by_team_id': s.submitted_by_team_id,
                'side': (1 if s.submitted_by_team_id == match.participant1_id
                         else (2 if s.submitted_by_team_id == match.participant2_id else None)),
                'score_for': (s.raw_result_payload or {}).get('score_for'),
                'score_against': (s.raw_result_payload or {}).get('score_against'),
                'screenshot_url': primary_url,
                'status': s.status,
                'submitted_at': s.submitted_at.isoformat() if s.submitted_at else None,
                'archived_at': s.archived_at.isoformat() if s.archived_at else None,
                'archived_reason': s.archived_reason or '',
                'is_archived': True,
                'ocr_status': getattr(s, 'ocr_status', '') or '',
            }
        archived_subs_data = [_serialize_archived(s) for s in archived_submissions]

        # B2 — Per-game comparison for BO3/BO5. Empty list for BO1 or when
        # no submission has a game_number (legacy / before migration 0061).
        evidence_games: list = []
        try:
            has_game_nums = any(s.game_number is not None for s in submissions)
            if has_game_nums:
                evidence_games = compute_per_game_comparison(
                    all_submissions=submissions,
                    participant1_team_id=match.participant1_id,
                    participant2_team_id=match.participant2_id,
                )
        except Exception as _pg_err:
            evidence_games = []

        # Evidence timeline (audit entries written by flagging service).
        evidence_timeline = []
        try:
            raw_tl = match.lobby_info.get("evidence_timeline") or []
            evidence_timeline = list(raw_tl) if isinstance(raw_tl, list) else []
        except Exception:
            pass

        match_row = cls._serialize_match(match, canonical_view=_detail_canonical_view, tournament=tournament)
        cls._add_display_identities(tournament, [match_row])
        if match.bracket_id:
            from apps.tournaments.services.bracket_view_model import match_codes
            match_row['match_code'] = match_codes(tournament).get(match.id, '')
        return {
            'match': match_row,
            'submissions': subs_data,
            'media': media_data,
            'disputes': disputes,
            'notes': notes,
            'verification_status': verification_status,
            # P3.2 — OCR comparison payload (FE reads from this, not JS logic).
            'evidence_comparison': evidence_comparison,
            # B2 — Per-game comparison for BO3/BO5.
            'evidence_games': evidence_games,
            'evidence_timeline': evidence_timeline,
            # P3 — Archived submissions (previous match attempts after reset).
            'archived_submissions': archived_subs_data,
        }

    @classmethod
    def _compute_verification_status(
        cls,
        match: Match,
        submissions: List[MatchResultSubmission],
    ) -> Dict[str, Any]:
        """
        Smart Mismatch Detection.

        Returns:
          {
            'code': 'match' | 'mismatch' | 'pending' | 'finalized',
            'label': str,
            'detail': str,
          }
        """
        if match.state in ('completed', 'forfeit'):
            return {
                'code': 'finalized',
                'label': 'Finalized',
                'detail': f'Final score: {match.participant1_score}–{match.participant2_score}',
            }

        active = [s for s in submissions if s.status not in ('rejected',)]
        if len(active) == 0:
            return {
                'code': 'pending',
                'label': 'Pending',
                'detail': 'No submissions received yet.',
            }
        if len(active) == 1:
            s = active[0]
            p = s.raw_result_payload or {}
            return {
                'code': 'pending',
                'label': 'Pending',
                'detail': (
                    f'Only 1 submission received '
                    f'({p.get("score_p1", "?")}–{p.get("score_p2", "?")}).'
                    f' Waiting for opponent.'
                ),
            }

        # Compare the two sides of each game. A best-of has several results from the same side.
        by_game: Dict[Any, Dict[Any, tuple]] = {}
        for s in active:
            p = s.raw_result_payload or {}
            if p.get('score_p1') is not None and p.get('score_p2') is not None:
                by_game.setdefault(s.game_number, {})[s.submitted_by_team_id or s.submitted_by_user_id] = (p['score_p1'], p['score_p2'])
        pairs = [list(sides.values())[:2] for sides in by_game.values() if len(sides) > 1]
        if not pairs:
            return {'code': 'pending', 'label': 'Pending', 'detail': 'Waiting for the other side.'}
        different = next((pair for pair in pairs if pair[0] != pair[1]), None)
        if different:
            (a1, a2), (b1, b2) = different
            return {
                'code': 'mismatch',
                'label': 'Mismatch',
                'detail': f'Captain A reported {a1}–{a2}, Captain B reported {b1}–{b2}.',
            }
        return {
            'code': 'match',
            'label': 'Match',
            'detail': f'Both submissions agree: {pairs[0][0][0]}–{pairs[0][0][1]}.',
        }

    # ── S9-B2: Verify / Confirm / Dispute ────────────────────

    @classmethod
    @transaction.atomic
    def verify_match(
        cls,
        match_id: int,
        tournament: Tournament,
        *,
        action: str,
        user_id: int,
        p1_score: Optional[int] = None,
        p2_score: Optional[int] = None,
        notes: str = '',
        reason_code: str = 'other',
    ) -> Dict[str, Any]:
        """
        Sprint 9 verification action.

        action:
            'confirm'  — Finalize match with the given scores.
            'dispute'  — Open a DisputeRecord, set match state to disputed.
            'note'     — Add an admin note (no state change).
        """
        match = Match.objects.select_for_update().get(
            pk=match_id, tournament=tournament,
        )
        submissions = list(
            MatchResultSubmission.objects.filter(match=match, is_archived=False)
            .order_by('submitted_at')
        )

        if action == 'confirm':
            return cls._action_confirm(match, submissions, user_id, p1_score, p2_score, notes)
        elif action == 'dispute':
            return cls._action_dispute(match, submissions, user_id, notes, reason_code)
        elif action == 'note':
            return cls._action_add_note(match, user_id, notes)
        else:
            raise ValueError(f'Unknown verify action: {action}')

    @classmethod
    def _action_confirm(cls, match, submissions, user_id, p1_score, p2_score, notes):
        """Confirm & finalize the match result."""
        if p1_score is None or p2_score is None:
            raise ValueError('Scores are required for confirm action.')

        previous_state = match.state
        previous_winner_id = match.winner_id

        try:
            p1_score = int(p1_score)
            p2_score = int(p2_score)
        except (TypeError, ValueError) as exc:
            raise ValueError('Scores must be valid integers.') from exc
        if p1_score < 0 or p2_score < 0:
            raise ValueError('Scores must be non-negative.')

        if p1_score == p2_score and not MatchService.draws_allowed_for_match(match):
            raise ValueError("This fixture requires a winning score.")
        new_winner_id = (
            match.participant1_id if p1_score > p2_score
            else match.participant2_id if p2_score > p1_score else None
        )
        blocked = MatchService.winner_correction_block_reason(match, previous_winner_id, new_winner_id)
        if blocked:
            raise ValueError(blocked)

        match.participant1_score = p1_score
        match.participant2_score = p2_score
        match.winner_id = new_winner_id
        match.loser_id = (
            None if new_winner_id is None
            else match.participant2_id if new_winner_id == match.participant1_id else match.participant1_id
        )
        match.state = Match.COMPLETED
        match.completed_at = timezone.now()
        match.save()

        cls._sync_bracket_progression_if_needed(
            match,
            previous_state=previous_state,
            previous_winner_id=previous_winner_id,
        )

        cls._settle_submissions(match, submissions, user_id, notes)

        return {
            'status': 'confirmed',
            'match': cls._serialize_match(match),
        }

    @staticmethod
    def _settle_submissions(match, submissions, user_id, notes):
        """An official score closes what the players sent and any open score mismatch."""
        from apps.tournaments.services.dispute_service import DisputeService

        for s in submissions:
            if s.status not in ('rejected', 'finalized'):
                s.status = MatchResultSubmission.STATUS_FINALIZED
                s.finalized_at = timezone.now()
                s.organizer_notes = notes or s.organizer_notes
                s.save(update_fields=['status', 'finalized_at', 'organizer_notes'])
            ResultVerificationLog.objects.create(
                submission=s,
                step=ResultVerificationLog.STEP_FINALIZATION,
                status=ResultVerificationLog.STATUS_SUCCESS,
                details={
                    'final_score': f'{match.participant1_score}–{match.participant2_score}',
                    'notes': notes,
                },
                performed_by_id=user_id,
            )
        DisputeService.close_score_mismatch(match, user_id, notes or "Organizer verified the official score.")

    @classmethod
    def _sync_bracket_progression_if_needed(
        cls,
        match: Match,
        *,
        previous_state: Optional[str] = None,
        previous_winner_id: Optional[int] = None,
    ) -> None:
        """Advance bracket state when a match reaches terminal status with a winner."""
        terminal_states = (Match.COMPLETED, Match.FORFEIT)
        if match.state not in terminal_states:
            return
        if not match.winner_id:
            return
        # Transition-based progression is handled centrally via Match post-save signals.
        # This helper only covers terminal-to-terminal winner corrections.
        if previous_state not in terminal_states:
            return
        if previous_winner_id == match.winner_id:
            return

        try:
            from apps.tournaments.services.bracket_service import BracketService

            BracketService.update_bracket_after_match(match)
        except Exception as exc:
            logger.warning('Failed to advance bracket for match %s: %s', match.id, exc)

        try:
            MatchService.check_and_activate_gf_reset(match)
        except Exception as exc:
            logger.warning('Failed to evaluate GF reset for match %s: %s', match.id, exc)

    @classmethod
    def _action_dispute(cls, match, submissions, user_id, notes, reason_code):
        """Open a dispute against the latest submission."""
        if not submissions:
            raise ValueError('No player has sent a result for this match, so there is nothing to dispute.')
        match.state = Match.DISPUTED if hasattr(Match, 'DISPUTED') else 'disputed'
        match.save(update_fields=['state'])

        target_sub = submissions[-1] if submissions else None
        dispute = None
        if target_sub:
            dispute = DisputeRecord.objects.create(
                submission=target_sub,
                opened_by_user_id=user_id,
                status=DisputeRecord.OPEN,
                reason_code=reason_code,
                description=notes or 'Opened by organizer during verification review.',
            )
            # Audit
            ResultVerificationLog.objects.create(
                submission=target_sub,
                step=ResultVerificationLog.STEP_DISPUTE_ESCALATED,
                status=ResultVerificationLog.STATUS_SUCCESS,
                details={'reason_code': reason_code, 'notes': notes},
                performed_by_id=user_id,
            )

        return {
            'status': 'disputed',
            'match': cls._serialize_match(match),
            'dispute_id': dispute.id if dispute else None,
        }

    @classmethod
    def _action_add_note(cls, match, user_id, notes):
        """Add an admin note to lobby_info."""
        note_list = match.lobby_info.get('notes', [])
        note_list.append({
            'text': notes,
            'user_id': user_id,
            'created_at': timezone.now().isoformat(),
        })
        match.lobby_info['notes'] = note_list
        match.save(update_fields=['lobby_info'])
        return {
            'status': 'noted',
            'match': cls._serialize_match(match),
            'notes': note_list,
        }

    # ── Group label cache ────────────────────────────────────

    @classmethod
    def _build_group_cache(
        cls,
        tournament: Tournament,
        participant_ids: Optional[set[int]] = None,
    ) -> Dict[int, str]:
        """Map participant_id to group name for the tournament."""
        cache: Dict[int, str] = {}
        if GroupStanding is None:
            return cache
        try:
            standings_qs = GroupStanding.objects.filter(group__tournament=tournament)
            if participant_ids:
                standings_qs = standings_qs.filter(
                    Q(team_id__in=participant_ids) | Q(user_id__in=participant_ids)
                )

            standings = standings_qs.select_related('group').only(
                'user_id',
                'team_id',
                'group__name',
            )
            for gs in standings:
                key = gs.team_id or gs.user_id
                if key:
                    cache[key] = gs.group.name
        except Exception:
            pass
        return cache

    @classmethod
    def _resolve_group_label(cls, m: Match, group_cache: Optional[Dict[int, str]] = None) -> str:
        """Derive group label for a match."""
        # 1. lobby_info (set during match generation)
        label = (m.lobby_info or {}).get('group_label', '')
        if label:
            return label
        # 2. Lookup via participants in group standings cache
        if group_cache:
            label = group_cache.get(m.participant1_id) or group_cache.get(m.participant2_id) or ''
        return label

    @staticmethod
    def _resolve_stage(m: Match, tournament_format: str) -> str:
        """Delegate to the canonical classifier (single source of truth)."""
        from apps.tournaments.services.match_classification import classify_stage
        # `tournament_format` may not carry a tournament object; build a
        # minimal shim so we don't need a DB roundtrip.
        from types import SimpleNamespace
        return classify_stage(SimpleNamespace(format=tournament_format), m)

    # ── Private helpers ──────────────────────────────────────

    @staticmethod
    def _coerce_optional_bool(value: Any) -> Optional[bool]:
        if value is None:
            return None
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        token = str(value).strip().lower()
        if token in {'1', 'true', 'yes', 'y', 'on', 'allow', 'allowed', 'enabled'}:
            return True
        if token in {'0', 'false', 'no', 'n', 'off', 'disallow', 'disallowed', 'disabled', ''}:
            return False
        return None

    @staticmethod
    def _normalize_winner_side(value: Any) -> Optional[Any]:
        if value is None:
            return None
        token = str(value).strip().lower()
        if token in {'', 'none', 'null'}:
            return None
        if token in {'1', 'a', 'p1', 'participant1', 'left', 'team1'}:
            return 1
        if token in {'2', 'b', 'p2', 'participant2', 'right', 'team2'}:
            return 2
        if token in {'draw', 'tie', 'd'}:
            return 'draw'
        return None

    @classmethod
    def _draws_allowed_for_match(cls, match: Match, tournament: Optional[Tournament] = None) -> bool:
        try:
            return bool(MatchService.draws_allowed_for_match(match))
        except Exception:
            pass

        if tournament is None:
            tournament = getattr(match, 'tournament', None)
        if tournament is None:
            return False

        format_token = str(getattr(tournament, 'format', '') or '').strip().lower()
        format_default = format_token in {
            str(Tournament.ROUND_ROBIN).lower(),
            str(Tournament.GROUP_PLAYOFF).lower(),
            'group_stage',
            'league',
        }

        lobby_info = match.lobby_info if isinstance(match.lobby_info, dict) else {}
        match_settings = lobby_info.get('match_settings') if isinstance(lobby_info.get('match_settings'), dict) else {}
        for key in ('allow_draws', 'draw_allowed', 'draws_allowed'):
            parsed = cls._coerce_optional_bool(match_settings.get(key))
            if parsed is not None:
                return parsed

        tournament_settings = getattr(tournament, 'settings', None)
        if isinstance(tournament_settings, dict):
            nested_match_settings = (
                tournament_settings.get('match_settings')
                if isinstance(tournament_settings.get('match_settings'), dict)
                else {}
            )
            for key in ('allow_draws', 'draw_allowed', 'draws_allowed'):
                parsed = cls._coerce_optional_bool(nested_match_settings.get(key))
                if parsed is not None:
                    return parsed
            for key in ('allow_draws', 'draw_allowed', 'draws_allowed'):
                parsed = cls._coerce_optional_bool(tournament_settings.get(key))
                if parsed is not None:
                    return parsed

        game = getattr(tournament, 'game', None)
        game_config = getattr(game, 'tournament_config', None)
        if isinstance(game_config, dict):
            for key in ('allow_draws', 'draw_allowed', 'draws_allowed'):
                parsed = cls._coerce_optional_bool(game_config.get(key))
                if parsed is not None:
                    return parsed

        return format_default

    @staticmethod
    def _normalize_media_url(value: Any) -> str:
        raw = str(value or '').strip()
        if not raw:
            return ''
        if raw.startswith('http://') or raw.startswith('https://'):
            return raw
        if raw.startswith('/'):
            return raw
        return '/media/' + raw

    @staticmethod
    def _user_avatar_url(user) -> str:
        if not user:
            return ''
        try:
            profile = getattr(user, 'profile', None)
            avatar = profile.get_avatar_url() if profile else None
            if avatar:
                return TOCMatchesService._normalize_media_url(avatar)
        except Exception:
            pass
        username = str(getattr(user, 'username', '') or '').strip() or 'User'
        return f"https://ui-avatars.com/api/?name={username[:2]}&background=0A0A0E&color=fff&size=64"

    @classmethod
    def _build_participant_media_map(
        cls,
        tournament: Tournament,
        *,
        participant_ids: Optional[set] = None,
    ) -> Dict[int, str]:
        if tournament is None:
            return {}

        from apps.tournaments.services.participant_identity import ParticipantIdentityService

        identities = ParticipantIdentityService.for_match_participants(
            tournament,
            participant_ids or set(),
        )
        return {
            int(pid): str(
                (identity or {}).get('logo_url')
                or (identity or {}).get('avatar_url')
                or (identity or {}).get('image_url')
                or ''
            )
            for pid, identity in identities.items()
        }

    @staticmethod
    def _safe_game_scores(m):
        """Per-game scores as ``[{game, p1, p2, map}]``, also for results imported as ``{"maps": [...]}``."""
        raw = m.game_scores
        if isinstance(raw, dict):
            raw = raw.get('maps')
        return [{
            'game': number,
            'p1': game.get('p1', game.get('team1_rounds', 0)),
            'p2': game.get('p2', game.get('team2_rounds', 0)),
            'map': game.get('map') or game.get('map_name') or '',
        } for number, game in enumerate(raw, 1) if isinstance(game, dict)] if isinstance(raw, list) else []

    @staticmethod
    def _resolve_username(user_id: int) -> str:
        try:
            uid = int(user_id)
        except (TypeError, ValueError):
            return 'system'
        if uid <= 0:
            return 'system'

        try:
            username = (
                get_user_model()
                .objects.filter(id=uid)
                .values_list('username', flat=True)
                .first()
            )
            if username:
                return str(username)
        except Exception:
            pass

        return f'user-{uid}'

    # ── Private serializer ───────────────────────────────────

    @staticmethod
    def _add_display_identities(tournament, rows):
        """Show display names and group seeds (A1, C2) instead of usernames (TCR-09).
        participant*_name keeps the stored name in raw_participant*_name."""
        pids = {r.get(k) for r in rows for k in ('participant1_id', 'participant2_id') if r.get(k)}
        if not pids:
            return
        try:
            from apps.tournaments.services.participant_identity import ParticipantIdentityService
            from apps.tournaments.services.bracket_view_model import _seeds
            idents = ParticipantIdentityService.for_match_participants(tournament, pids)
            seeds = _seeds(tournament, pids)
        except Exception:
            logger.exception("match identities failed for tournament %s", getattr(tournament, 'pk', None))
            return
        for r in rows:
            for n in (1, 2):
                pid = r.get(f'participant{n}_id')
                name = (idents.get(pid) or {}).get('name')
                if name:
                    if r.get('winner_name') and r.get('winner_name') == r.get(f'participant{n}_name'):
                        r['winner_name'] = name
                    r[f'participant{n}_name'] = name
                r[f'participant{n}_seed'] = seeds.get(pid, '')

    @classmethod
    def _serialize_match(
        cls,
        m: Match,
        *,
        tournament: Optional[Tournament] = None,
        group_cache: Optional[Dict[int, str]] = None,
        participant_media_map: Optional[Dict[int, str]] = None,
        bracket_round_label: str = '',
        tournament_format: str = '',
        canonical_view: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        lobby = m.lobby_info if isinstance(m.lobby_info, dict) else {}
        if tournament is None:
            tournament = getattr(m, 'tournament', None)
        if not tournament_format and tournament is not None:
            tournament_format = (getattr(tournament, 'format', '') or '').lower()
        if participant_media_map is None:
            participant_media_map = cls._build_participant_media_map(
                tournament,
                participant_ids={m.participant1_id, m.participant2_id},
            )

        p1_logo_url = str(participant_media_map.get(m.participant1_id, '') or '')
        p2_logo_url = str(participant_media_map.get(m.participant2_id, '') or '')

        winner_side = 0
        winner_name = ''
        winner_logo_url = ''
        if m.winner_id and m.winner_id == m.participant1_id:
            winner_side = 1
            winner_name = str(m.participant1_name or '')
            winner_logo_url = p1_logo_url
        elif m.winner_id and m.winner_id == m.participant2_id:
            winner_side = 2
            winner_name = str(m.participant2_name or '')
            winner_logo_url = p2_logo_url

        draw_allowed = cls._draws_allowed_for_match(m, tournament=tournament)

        # Overlay canonical stage/round/participant fields from the read model.
        # The bracket tree is authoritative for knockout matches — a TBA
        # match row should never win over a node that knows the real team.
        canonical_stage = canonical_view.get('stage') if canonical_view else None
        canonical_round_number = (
            canonical_view.get('round_number') if canonical_view else None
        )
        canonical_match_number = (
            canonical_view.get('match_number') if canonical_view else None
        )
        resolved_stage = canonical_stage or cls._resolve_stage(m, tournament_format)
        resolved_round_number = (
            canonical_round_number if canonical_round_number is not None
            else m.round_number
        )
        resolved_match_number = (
            canonical_match_number if canonical_match_number is not None
            else m.match_number
        )
        resolved_round_label = (
            (canonical_view.get('round_label') if canonical_view else '')
            or bracket_round_label or ''
        )
        # Canonical participant slots (node-first).
        if canonical_view:
            c_p1_id = canonical_view.get('participant1_id')
            c_p1_name = canonical_view.get('participant1_name') or ''
            c_p2_id = canonical_view.get('participant2_id')
            c_p2_name = canonical_view.get('participant2_name') or ''
            c_winner_id = canonical_view.get('winner_id') or m.winner_id
            c_winner_name = canonical_view.get('winner_name') or ''
            c_winner_side = canonical_view.get('winner_side') or 0
        else:
            c_p1_id = m.participant1_id
            c_p1_name = m.participant1_name or ''
            c_p2_id = m.participant2_id
            c_p2_name = m.participant2_name or ''
            c_winner_id = m.winner_id
            c_winner_name = ''
            c_winner_side = 0

        # Re-derive winner display when canonical_view didn't fill it.
        if not c_winner_name and c_winner_id:
            if c_winner_id == c_p1_id:
                c_winner_name = c_p1_name
                c_winner_side = 1
            elif c_winner_id == c_p2_id:
                c_winner_name = c_p2_name
                c_winner_side = 2

        # Recompute logos based on canonical participant IDs (not raw).
        c_p1_logo_url = (
            str(canonical_view.get('participant1_logo_url') or canonical_view.get('participant1_avatar_url') or '')
            if canonical_view else ''
        )
        c_p2_logo_url = (
            str(canonical_view.get('participant2_logo_url') or canonical_view.get('participant2_avatar_url') or '')
            if canonical_view else ''
        )
        if not c_p1_logo_url and c_p1_id:
            c_p1_logo_url = str(participant_media_map.get(c_p1_id, '') or '')
        if not c_p2_logo_url and c_p2_id:
            c_p2_logo_url = str(participant_media_map.get(c_p2_id, '') or '')
        c_winner_logo_url = ''
        if c_winner_side == 1:
            c_winner_logo_url = c_p1_logo_url
        elif c_winner_side == 2:
            c_winner_logo_url = c_p2_logo_url

        return {
            'id': m.id,
            'round_number': resolved_round_number,
            'match_number': resolved_match_number,
            'participant1_id': c_p1_id,
            'participant1_name': c_p1_name,
            'participant1_logo_url': c_p1_logo_url,
            'p1_logo_url': c_p1_logo_url,
            'participant2_id': c_p2_id,
            'participant2_name': c_p2_name,
            'participant2_logo_url': c_p2_logo_url,
            'p2_logo_url': c_p2_logo_url,
            'participant1_score': m.participant1_score,
            'participant2_score': m.participant2_score,
            'shootout': shootout_score(getattr(m, 'lobby_info', None)),
            'state': m.state,
            'winner_id': c_winner_id,
            'loser_id': m.loser_id,
            'winner_side': c_winner_side,
            'winner_name': c_winner_name,
            'winner_logo_url': c_winner_logo_url,
            'draw_allowed': draw_allowed,
            'scheduled_time': m.scheduled_time.isoformat() if m.scheduled_time else None,
            'started_at': m.started_at.isoformat() if m.started_at else None,
            'completed_at': m.completed_at.isoformat() if m.completed_at else None,
            'stream_url': m.stream_url,
            'is_paused': lobby.get('paused', False),
            'notes_count': len(lobby.get('notes', [])),
            # Sprint 26 additions
            'bracket_id': m.bracket_id,
            'bracket_node_id': canonical_view.get('bracket_node_id') if canonical_view else None,
            'source': canonical_view.get('source', 'match') if canonical_view else 'match',
            'group_label': cls._resolve_group_label(m, group_cache),
            'stage': resolved_stage,
            'bracket_round_label': resolved_round_label,
            # Raw fields preserved for debugging / repair tooling.
            'raw_round_number': m.round_number,
            'raw_match_number': m.match_number,
            'raw_participant1_id': m.participant1_id,
            'raw_participant1_name': m.participant1_name or '',
            'raw_participant2_id': m.participant2_id,
            'raw_participant2_name': m.participant2_name or '',
            'lobby_info': {
                'lobby_code': lobby.get('lobby_code', ''),
                'password': lobby.get('password', ''),
                'map': lobby.get('map', ''),
                'server': lobby.get('server', ''),
                'game_mode': lobby.get('game_mode', ''),
                'football_stats': (
                    lobby.get('football_stats')
                    if isinstance(lobby.get('football_stats'), dict)
                    else None
                ),
                'potm': lobby.get('potm'),
                # Battle Royale lobby session metadata — needed by the TOC
                # BR score-entry grid to identify, label, and group sessions.
                'br_session': bool(lobby.get('br_session')),
                'session_number': lobby.get('session_number'),
                'map_name': lobby.get('map_name', ''),
            },
            'participant1_checked_in': getattr(m, 'participant1_checked_in', False),
            'participant2_checked_in': getattr(m, 'participant2_checked_in', False),
            'check_in_deadline': m.check_in_deadline.isoformat() if getattr(m, 'check_in_deadline', None) else None,
            # Series (BO3/BO5)
            'best_of': getattr(m, 'best_of', 1),
            'game_scores': cls._safe_game_scores(m),
        }
