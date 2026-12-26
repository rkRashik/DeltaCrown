"""
Tournament Lifecycle Service — Formal State Machine for Tournament Status Transitions.

Centralizes all status transitions behind a guard-checked state machine.
Every transition validates preconditions, applies the change atomically,
records an audit trail via TournamentVersion, and emits events.

Transition Graph:
    DRAFT  ──→  PUBLISHED  ──→  REGISTRATION_OPEN  ──→  REGISTRATION_CLOSED  ──→  LIVE  ──→  COMPLETED  ──→  ARCHIVED
      │             │                  │                         │                   │              │
      └─────────────┴──────────────────┴─────────────────────────┴───────────────────┘              │
                                         (all) ──→ CANCELLED                                       │
                                                                                                   │
      PENDING_APPROVAL ──→ PUBLISHED  (future: moderation flow)                                    │
      CANCELLED ──→ ARCHIVED                                                                       ▼

Usage:
    from apps.tournaments.services.lifecycle_service import TournamentLifecycleService

    # Manually trigger a transition
    tournament = TournamentLifecycleService.transition(
        tournament_id=42,
        to_status='registration_open',
        actor=request.user,
        reason='Manually opened registration',
    )

    # Auto-advance any tournament whose date thresholds have passed
    results = TournamentLifecycleService.auto_advance_all()
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Dict, FrozenSet, List, Optional, Set, Tuple

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.common.display_time import format_local
from apps.tournaments.models.tournament import Tournament, TournamentVersion

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Transition definition
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Transition:
    """A single allowed status transition with optional guard and callback."""

    from_status: str
    to_status: str
    guard: Optional[Callable[[Tournament], Optional[str]]] = None
    """Return None to allow the transition, or a human-readable rejection reason."""
    on_enter: Optional[Callable[[Tournament], None]] = None
    """Side-effect executed after status is saved (inside the same txn)."""


# ---------------------------------------------------------------------------
# Guard functions
# ---------------------------------------------------------------------------

def _when(value) -> str:
    return format_local(value, '%a %d %b, %I:%M %p', label=False).replace(', 0', ', ')


def _too_few(confirmed: int, t: Tournament) -> str:
    return f"Only {confirmed} confirmed, and the event needs at least {t.min_participants}. Confirm more, or lower the minimum in Settings"


def _guard_publish(t: Tournament) -> Optional[str]:
    """Ensure the tournament passes full_clean before publishing."""
    try:
        t.full_clean()
    except ValidationError as e:
        return f"Fix this first: {' '.join(e.messages)}"
    return None


def _guard_open_registration(t: Tournament) -> Optional[str]:
    now = timezone.now()
    if t.registration_start and now < t.registration_start:
        return f"Sign-up opens on {_when(t.registration_start)}. Change the opening date in Settings to open it sooner"
    return None


def _guard_reopen_registration(t: Tournament) -> Optional[str]:
    """Guard for REGISTRATION_CLOSED → REGISTRATION_OPEN reverse transition.

    Only allowed while the tournament hasn't started yet, registration_end
    is now in the future (organizer extended the deadline), and registration
    is actually open (start is in the past).
    """
    now = timezone.now()
    if t.tournament_start and now >= t.tournament_start:
        return "The event has started, so sign-up cannot open again"
    if t.registration_end and now >= t.registration_end:
        return f"Sign-up closed on {_when(t.registration_end)}. Set a later closing date in Settings first"
    return None


def _guard_close_registration(t: Tournament) -> Optional[str]:
    from apps.tournaments.models.registration import Registration

    count = Registration.objects.filter(
        tournament=t, status='confirmed', is_deleted=False,
    ).count()
    if count < t.min_participants:
        return _too_few(count, t)
    return None


def _guard_go_live(t: Tournament) -> Optional[str]:
    from apps.tournaments.models.registration import Registration

    confirmed = Registration.objects.filter(
        tournament=t, status='confirmed', is_deleted=False,
    ).count()
    if confirmed < t.min_participants:
        return _too_few(confirmed, t)
    now = timezone.now()
    if t.tournament_start and now < t.tournament_start:
        return f"The event starts on {_when(t.tournament_start)}. Change the start time in Settings to start sooner"
    from apps.tournaments.services import competition_service as cs
    if cs.is_external_competition(t) and not cs.has_bracket(t):  # it would start empty, then finish itself
        return "Draw the pools and save the in-game pairs first. That builds the matches"
    return None


def _unfinished_structure(t: Tournament) -> Optional[str]:
    """Formats that create later rounds or stages on demand are not over just because every existing match is."""
    from django.db.models import Max
    from apps.brackets.models import Bracket
    from apps.tournaments.models.match import Match

    fmt = str(t.format or '').replace('-', '_')
    played = Match.objects.filter(tournament=t, is_deleted=False).aggregate(top=Max('round_number'))['top'] or 0
    bracket = Bracket.objects.filter(tournament=t).order_by('-id').first()
    if fmt == Tournament.GROUP_PLAYOFF and bracket is None and played:
        return "The knockout bracket is not made yet"
    if fmt in (Tournament.SWISS, Tournament.SINGLE_ELIMINATION) and bracket is not None:
        total = int(bracket.total_rounds or 0)
        if total and played < total:
            return f"Round {played + 1} of {total} is not played yet"
    if fmt == Tournament.DOUBLE_ELIM and bracket is not None:
        return _unfinished_double_elimination(bracket)
    return None


def _unfinished_double_elimination(bracket) -> Optional[str]:
    """Lower-bracket and grand-final matches only exist once earlier results feed them, so "no pending match" is not "finished".

    The grand final must have a winner. The reset (flagged ``is_bye`` until the lower-bracket finalist wins the grand final) is
    required only once it has been activated.
    """
    from apps.brackets.models import BracketNode

    # The reset is the highest-numbered main-bracket node.
    reset = BracketNode.objects.filter(bracket=bracket, bracket_type=BracketNode.MAIN).order_by('-round_number').first()
    # The grand final is the main-bracket node that feeds the reset (the parent link is set wherever the structure is built).
    grand_final = (BracketNode.objects.filter(bracket=bracket, bracket_type=BracketNode.MAIN, parent_node=reset).first()
                   if reset is not None else None)
    if grand_final is None:
        return "The grand final is not made yet"
    if not grand_final.winner_id:
        return "The grand final is not played yet"
    if not reset.is_bye and not reset.winner_id:
        return "The deciding match after the grand final is not played yet"
    return None


def _guard_complete(t: Tournament) -> Optional[str]:
    from apps.tournaments.models.match import Match

    incomplete = Match.objects.filter(
        tournament=t, is_deleted=False,
    ).exclude(
        state__in=[Match.COMPLETED, Match.FORFEIT, Match.CANCELLED],
    )
    if count := incomplete.count():
        return "1 match is not finished" if count == 1 else f"{count} matches are not finished"
    return _unfinished_structure(t) or _ambiguous_finalist(t)


def _ambiguous_finalist(t: Tournament) -> Optional[str]:
    """Solo results store a registration id or a user id; if the final's winner cannot be told apart, do not complete (and crown no one)."""
    if t.participation_type != Tournament.SOLO:
        return None
    from apps.tournaments.services.result_identity import AmbiguousParticipant
    from apps.tournaments.services.winner_service import WinnerDeterminationService
    try:
        WinnerDeterminationService(t)._determine_placements()
    except AmbiguousParticipant as e:
        return f"Cannot tell which entrant won: {e.messages[0] if e.messages else e}"
    except ValidationError:
        return None  # other reasons are covered by the structure guards
    return None


def _guard_archive(t: Tournament) -> Optional[str]:
    # Completed at least 24 h ago (grace period for disputes)
    if t.tournament_end:
        if timezone.now() < t.tournament_end + timezone.timedelta(hours=24):
            return "Wait 24 hours after the event ends, so players can still open a dispute"
    return None


# ---------------------------------------------------------------------------
# On-enter callbacks
# ---------------------------------------------------------------------------

def _on_enter_published(t: Tournament) -> None:
    if not t.published_at:
        t.published_at = timezone.now()
        t.save(update_fields=['published_at'])


def _on_enter_registration_open(t: Tournament) -> None:
    try:
        from apps.tournaments.api.toc.notifications_service import TOCNotificationsService
        TOCNotificationsService.fire_auto_event(t, "registration_open")
    except Exception:
        pass


def _on_enter_registration_closed(t: Tournament) -> None:
    if t.registration_end and t.registration_end > timezone.now():
        t.registration_end = timezone.now()  # closed early: with the old date auto_advance would open sign-up again
        t.save(update_fields=['registration_end'])
    try:
        from apps.tournaments.api.toc.notifications_service import TOCNotificationsService
        TOCNotificationsService.fire_auto_event(t, "registrations_closed")
    except Exception:
        pass


def _on_enter_live(t: Tournament) -> None:
    if not t.tournament_start or t.tournament_start > timezone.now():
        # Snap start time to now if it hasn't started yet
        pass  # We leave tournament_start as configured
    try:
        from apps.tournaments.api.toc.notifications_service import TOCNotificationsService
        TOCNotificationsService.fire_auto_event(t, "tournament_live")
    except Exception:
        pass


def _on_enter_completed(t: Tournament) -> None:
    if not t.tournament_end:
        t.tournament_end = timezone.now()
        t.save(update_fields=['tournament_end'])
    try:
        from apps.tournaments.api.toc.notifications_service import TOCNotificationsService
        TOCNotificationsService.fire_auto_event(t, "tournament_completed")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Transition map
# ---------------------------------------------------------------------------

TRANSITIONS: List[Transition] = [
    # Happy path
    Transition(Tournament.DRAFT, Tournament.PUBLISHED, guard=_guard_publish, on_enter=_on_enter_published),
    Transition(Tournament.DRAFT, Tournament.PENDING_APPROVAL),
    Transition(Tournament.PENDING_APPROVAL, Tournament.PUBLISHED, on_enter=_on_enter_published),
    Transition(Tournament.PUBLISHED, Tournament.REGISTRATION_OPEN, guard=_guard_open_registration, on_enter=_on_enter_registration_open),
    Transition(Tournament.REGISTRATION_OPEN, Tournament.REGISTRATION_CLOSED, guard=_guard_close_registration, on_enter=_on_enter_registration_closed),
    Transition(Tournament.REGISTRATION_CLOSED, Tournament.LIVE, guard=_guard_go_live, on_enter=_on_enter_live),
    Transition(Tournament.LIVE, Tournament.COMPLETED, guard=_guard_complete, on_enter=_on_enter_completed),
    Transition(Tournament.COMPLETED, Tournament.ARCHIVED, guard=_guard_archive),

    # Cancellation (any pre-completion state)
    Transition(Tournament.DRAFT, Tournament.CANCELLED),
    Transition(Tournament.PENDING_APPROVAL, Tournament.CANCELLED),
    Transition(Tournament.PUBLISHED, Tournament.CANCELLED),
    Transition(Tournament.REGISTRATION_OPEN, Tournament.CANCELLED),
    Transition(Tournament.REGISTRATION_CLOSED, Tournament.CANCELLED),
    Transition(Tournament.LIVE, Tournament.CANCELLED),

    # Cancelled → archived
    Transition(Tournament.CANCELLED, Tournament.ARCHIVED),

    # Shortcut: DRAFT → REGISTRATION_OPEN (when publish + reg dates already passed)
    Transition(Tournament.DRAFT, Tournament.REGISTRATION_OPEN, guard=_guard_open_registration, on_enter=lambda t: (_on_enter_published(t), _on_enter_registration_open(t))),  # noqa: E731

    # Reverse: organizer extended the registration deadline into the future.
    # Only allowed before tournament_start so the bracket is not disrupted.
    Transition(Tournament.REGISTRATION_CLOSED, Tournament.REGISTRATION_OPEN, guard=_guard_reopen_registration, on_enter=_on_enter_registration_open),
]

# Build a fast lookup: (from, to) → Transition
_TRANSITION_MAP: Dict[Tuple[str, str], Transition] = {
    (tr.from_status, tr.to_status): tr for tr in TRANSITIONS
}

# Build adjacency for each status → set of reachable statuses
_REACHABLE: Dict[str, FrozenSet[str]] = {}
for _tr in TRANSITIONS:
    _REACHABLE.setdefault(_tr.from_status, set()).add(_tr.to_status)  # type: ignore[arg-type]
_REACHABLE = {k: frozenset(v) for k, v in _REACHABLE.items()}  # type: ignore[assignment]

# Ordered happy-path for auto-advance
HAPPY_PATH: List[str] = [
    Tournament.DRAFT,
    Tournament.PUBLISHED,
    Tournament.REGISTRATION_OPEN,
    Tournament.REGISTRATION_CLOSED,
    Tournament.LIVE,
    Tournament.COMPLETED,
    Tournament.ARCHIVED,
]


# ---------------------------------------------------------------------------
# Service class
# ---------------------------------------------------------------------------

class TournamentLifecycleService:
    """
    Centralised state-machine service for tournament lifecycle management.

    All status changes MUST go through ``transition()`` to guarantee:
    - The transition is in the allowed graph
    - Guard conditions are satisfied
    - An audit version is created
    - On-enter side-effects fire inside the same DB transaction
    """

    # ── public helpers ──────────────────────────────────────────────────

    @staticmethod
    def allowed_transitions(tournament: Tournament) -> FrozenSet[str]:
        """Return the set of statuses this tournament may transition to."""
        return _REACHABLE.get(tournament.status, frozenset())

    @staticmethod
    def can_transition(tournament: Tournament, to_status: str) -> Tuple[bool, Optional[str]]:
        """
        Check whether a transition is possible without applying it.

        Returns:
            (True, None) if the transition is valid and guards pass.
            (False, reason) otherwise.
        """
        key = (tournament.status, to_status)
        tr = _TRANSITION_MAP.get(key)
        if tr is None:
            return False, f"No transition from '{tournament.status}' → '{to_status}'"
        if tr.guard:
            reason = tr.guard(tournament)
            if reason:
                return False, reason
        return True, None

    # ── core transition ────────────────────────────────────────────────

    @classmethod
    @transaction.atomic
    def transition(
        cls,
        tournament_id: int,
        to_status: str,
        *,
        actor=None,
        reason: str = '',
        force: bool = False,
    ) -> Tournament:
        """
        Apply a status transition to a tournament.

        Args:
            tournament_id: PK of the tournament.
            to_status: Desired target status string.
            actor: User performing the action (None for system/Celery).
            reason: Human-readable note for the audit trail.
            force: If True, skip guard checks (staff emergency override).

        Returns:
            The tournament with its new status.

        Raises:
            Tournament.DoesNotExist: if no tournament with that PK.
            ValidationError: if the transition is not allowed or guard fails.
        """
        tournament = Tournament.objects.select_for_update().get(id=tournament_id)
        from_status = tournament.status

        # Lookup transition
        key = (from_status, to_status)
        tr = _TRANSITION_MAP.get(key)
        if tr is None and force and to_status == Tournament.COMPLETED and from_status in (
                Tournament.REGISTRATION_OPEN, Tournament.REGISTRATION_CLOSED):
            # Played and published before its start time, so it never went live.
            tr = Transition(from_status, to_status, on_enter=_on_enter_completed)
            tournament._skip_status_validation = True  # the model only knows the normal path
        if tr is None:
            raise ValidationError(
                f"Invalid transition: '{from_status}' → '{to_status}'. "
                f"Allowed targets: {_REACHABLE.get(from_status, set())}"
            )

        # Guard check (skip if force)
        if not force and tr.guard:
            rejection = tr.guard(tournament)
            if rejection:
                raise ValidationError(
                    f"Transition blocked ({from_status} → {to_status}): {rejection}"
                )

        # Apply
        tournament.status = to_status
        fields = ['status']
        # Closing early ends the window now; otherwise auto_advance reads the
        # future deadline as an extension and reopens registration.
        now = timezone.now()
        if (to_status == Tournament.REGISTRATION_CLOSED
                and tournament.registration_end and tournament.registration_end > now):
            tournament.registration_end = now
            fields.append('registration_end')
        tournament.save(update_fields=fields)

        # On-enter side-effects
        if tr.on_enter:
            tr.on_enter(tournament)

        # Audit trail
        actor_label = getattr(actor, 'username', 'system')
        summary = f"Status: {from_status} → {to_status} (by {actor_label})"
        if reason:
            summary += f" — {reason}"
        cls._create_version(tournament, actor, summary)

        logger.info(
            "Tournament %s (%s) transitioned: %s → %s [actor=%s]",
            tournament.id, tournament.name, from_status, to_status, actor_label,
        )

        return tournament

    # ── completion finalization ────────────────────────────────────────

    @classmethod
    def maybe_finalize_tournament(
        cls,
        tournament_id: int,
        *,
        actor=None,
        force: bool = False,
    ) -> Tuple[bool, Optional[str]]:
        """
        Idempotent finalize: transition LIVE → COMPLETED when all matches are
        done, then run the PostFinalizationService pipeline. Safe to call
        multiple times.

        - Returns (True, None) when the tournament was finalized in this call.
        - Returns (False, reason) when nothing was done (already completed,
          guard blocked, or wrong status). When the tournament is already
          COMPLETED, post-finalization is still re-run idempotently so
          downstream effects (achievements, announcement, cache invalidation)
          converge if any prior run was partial.

        force=True bypasses the guard (staff/superuser emergency only).
        Pipeline failures are logged but do not raise — the tournament is
        already COMPLETED at that point.
        """
        try:
            tournament = Tournament.objects.get(id=tournament_id)
        except Tournament.DoesNotExist:
            return False, "Tournament not found"

        if tournament.status == Tournament.COMPLETED:
            # Idempotent re-run of post-finalization. The orchestrator is
            # designed to be safe on COMPLETED tournaments; this catches the
            # case where the original transition fired but the downstream
            # pipeline (achievements / announcement / caches) failed or was
            # skipped.
            cls._run_post_finalization(tournament_id, actor=actor)
            return False, "Already completed"
        if tournament.status != Tournament.LIVE:
            return False, f"Not LIVE (current: {tournament.status})"

        if not force:
            ok, reason = cls.can_transition(tournament, Tournament.COMPLETED)
            if not ok:
                return False, reason

        reason_text = (
            "Manual organizer finalize"
            if actor is not None and not getattr(actor, 'is_anonymous', False)
            else "Auto-finalize after final match"
        )
        try:
            cls.transition(
                tournament_id,
                Tournament.COMPLETED,
                actor=actor,
                reason=reason_text,
                force=force,
            )
        except ValidationError as e:
            logger.warning(
                "maybe_finalize_tournament transition failed for %s: %s",
                tournament_id, e,
            )
            return False, str(e)

        cls._run_post_finalization(tournament_id, actor=actor)
        return True, None

    # ── post-finalization wrapper ─────────────────────────────────────

    @staticmethod
    def _run_post_finalization(tournament_id: int, *, actor=None) -> None:
        """
        Invoke the PostFinalizationService. Errors are logged but never
        propagate — the tournament is already COMPLETED, downstream
        problems are observability concerns.
        """
        try:
            from apps.tournaments.services.post_finalization_service import (
                PostFinalizationService,
            )
            PostFinalizationService.run(tournament_id, actor=actor)
        except Exception:
            logger.exception(
                "PostFinalizationService failed for tournament %s",
                tournament_id,
            )

    # ── auto-advance (date-driven) ─────────────────────────────────────

    @classmethod
    def auto_advance(cls, tournament: Tournament) -> Optional[str]:
        """
        Advance a single tournament along the happy path if its date
        thresholds have been reached.

        Returns:
            The new status string if a transition happened, else None.
        """
        now = timezone.now()
        status = tournament.status

        # PUBLISHED → REGISTRATION_OPEN  (when registration_start is past)
        if status == Tournament.PUBLISHED:
            if tournament.registration_start and now >= tournament.registration_start:
                try:
                    cls.transition(tournament.id, Tournament.REGISTRATION_OPEN, reason='Auto: registration window opened')
                    return Tournament.REGISTRATION_OPEN
                except ValidationError as e:
                    logger.warning("Auto-advance PUBLISHED→REG_OPEN failed for %s: %s", tournament.id, e)
            return None

        # REGISTRATION_OPEN → REGISTRATION_CLOSED  (when registration_end is past)
        # Time-based close uses force=True to bypass the participant-count guard.
        # The participant-count check is a MANUAL-close concern, not a deadline concern —
        # once the clock says registration is over, the status must reflect that.
        # The REGISTRATION_CLOSED → LIVE guard still enforces participant minimums.
        if status == Tournament.REGISTRATION_OPEN:
            if tournament.registration_end and now >= tournament.registration_end:
                _skip_key = f'lifecycle:advance_skip:{tournament.id}:reg_closed'
                if cache.get(_skip_key):
                    return None
                try:
                    cls.transition(
                        tournament.id,
                        Tournament.REGISTRATION_CLOSED,
                        reason='Auto: registration deadline passed',
                        force=True,  # bypass participant-count guard for time-based close
                    )
                    cache.delete(_skip_key)
                    return Tournament.REGISTRATION_CLOSED
                except ValidationError as e:
                    cache.set(_skip_key, 1, 1800)
                    logger.warning(
                        "Auto-advance REG_OPEN→REG_CLOSED failed for %s: %s — cooldown 30m",
                        tournament.id, e,
                    )
            return None

        # REGISTRATION_CLOSED → REGISTRATION_OPEN  (organizer extended the deadline)
        # When an organizer sets registration_end back into the future while the
        # tournament hasn't started yet, auto-advance re-opens registration so the
        # status stays in sync with the actual window.
        if status == Tournament.REGISTRATION_CLOSED:
            reg_end = tournament.registration_end
            t_start = tournament.tournament_start
            deadline_is_future = reg_end and now < reg_end
            tournament_not_started = not t_start or now < t_start
            if deadline_is_future and tournament_not_started:
                _skip_key = f'lifecycle:advance_skip:{tournament.id}:reg_reopen'
                if not cache.get(_skip_key):
                    try:
                        cls.transition(
                            tournament.id,
                            Tournament.REGISTRATION_OPEN,
                            reason='Auto: registration deadline extended into future',
                        )
                        cache.delete(_skip_key)
                        logger.info(
                            "Auto-advance REG_CLOSED→REG_OPEN (deadline extended) for %s",
                            tournament.id,
                        )
                        return Tournament.REGISTRATION_OPEN
                    except ValidationError as e:
                        cache.set(_skip_key, 1, 1800)
                        logger.warning(
                            "Auto-advance REG_CLOSED→REG_OPEN failed for %s: %s",
                            tournament.id, e,
                        )
                return None  # handled (either re-opened or cooldown)

        # REGISTRATION_CLOSED → LIVE  (when tournament_start is past)
        if status == Tournament.REGISTRATION_CLOSED:
            if tournament.tournament_start and now >= tournament.tournament_start:
                _skip_key = f'lifecycle:advance_skip:{tournament.id}:live'
                if cache.get(_skip_key):
                    return None
                try:
                    cls.transition(tournament.id, Tournament.LIVE, reason='Auto: tournament started')
                    cache.delete(_skip_key)
                    return Tournament.LIVE
                except ValidationError as e:
                    cache.set(_skip_key, 1, 1800)
                    logger.warning(
                        "Auto-advance REG_CLOSED→LIVE blocked for %s: %s — cooldown 30m",
                        tournament.id, e,
                    )
            return None

        # LIVE → COMPLETED — two code paths, both safe-guarded:
        #   (a) the tournament_end date has passed, or
        #   (b) a TournamentResult with a winner already exists (the bracket
        #       is done but maybe_finalize_tournament hasn't fired yet).
        # Both go through `maybe_finalize_tournament` so the completion
        # pipeline + audit trail run consistently.
        if status == Tournament.LIVE:
            should_finalize = False
            has_winner = False
            reason_suffix = ''
            if tournament.tournament_end and now >= tournament.tournament_end:
                should_finalize = True
                reason_suffix = 'tournament_end passed'
            else:
                try:
                    from apps.tournaments.models.result import TournamentResult
                    has_winner = TournamentResult.objects.filter(
                        tournament_id=tournament.id,
                        is_deleted=False,
                    ).exclude(winner_id__isnull=True).exists()
                except Exception:
                    has_winner = False
                if has_winner:
                    should_finalize = True
                    reason_suffix = 'TournamentResult winner exists'

            if should_finalize:
                try:
                    # When a TournamentResult with winner already exists, bypass
                    # all match-completion guards — the bracket is done and we
                    # just need to persist the status.  Use force=True so the
                    # state machine doesn't block on e.g. a disputed match that
                    # was never resolved.
                    use_force = has_winner
                    ok, reason = cls.maybe_finalize_tournament(
                        tournament.id, force=use_force,
                    )
                    if ok:
                        return Tournament.COMPLETED
                    logger.info(
                        "Auto-advance LIVE→COMPLETED skipped for %s (%s): %s",
                        tournament.id, reason_suffix, reason,
                    )
                except Exception as e:
                    logger.warning(
                        "Auto-advance LIVE→COMPLETED failed for %s (%s): %s",
                        tournament.id, reason_suffix, e,
                    )
            return None

        return None

    @classmethod
    def auto_advance_all(cls) -> Dict[str, int]:
        """
        Scan all active tournaments and auto-advance any whose date
        thresholds have passed.

        Intended to be called by a periodic Celery task.

        Returns:
            Dict with keys = new_status, values = count of tournaments advanced.
        """
        results: Dict[str, int] = {}
        advanceable_statuses = [
            Tournament.PUBLISHED,
            Tournament.REGISTRATION_OPEN,
            Tournament.REGISTRATION_CLOSED,
            Tournament.LIVE,
        ]
        qs = Tournament.objects.filter(
            status__in=advanceable_statuses,
            is_deleted=False,
        ).order_by('tournament_start')

        for t in qs.iterator():
            new_status = cls.auto_advance(t)
            if new_status:
                results[new_status] = results.get(new_status, 0) + 1

        if results:
            logger.info("Auto-advance results: %s", results)
        return results

    # ── internals ──────────────────────────────────────────────────────

    @staticmethod
    def _create_version(tournament: Tournament, actor, summary: str) -> TournamentVersion:
        latest = tournament.versions.order_by('-version_number').first()
        next_num = (latest.version_number + 1) if latest else 1
        return TournamentVersion.objects.create(
            tournament=tournament,
            version_number=next_num,
            version_data={
                'status': tournament.status,
                'timestamp': timezone.now().isoformat(),
            },
            change_summary=summary,
            changed_by=actor,
        )
