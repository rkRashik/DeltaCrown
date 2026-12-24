"""
TOC Brackets & Competition Engine Service — Sprint 5

Wraps BracketService, GroupStageService, and BracketEditorService
to provide TOC-level bracket operations.
"""

import logging
from typing import Any, Dict, List, Optional

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.tournaments.models import (
    Bracket,
    BracketNode,
    Group,
    GroupStage,
    GroupStanding,
    Match,
    Registration,
    Tournament,
    TournamentStage,
)
from apps.tournaments.models.qualifier_pipeline import (
    PipelineStage,
    PromotionRule,
    QualifierPipeline,
)
from apps.tournaments.services.bracket_service import BracketService
from apps.tournaments.services.group_stage_service import GroupStageService
from apps.tournaments.services.match_lobby_service import hydrate_match_lobby_info

logger = logging.getLogger(__name__)


class GroupMatchGenerationError(ValueError):
    """Structured validation failure for group match generation requests."""

    def __init__(self, message: str, *, details: Optional[Dict[str, Any]] = None, code: str = "group_generation_blocked"):
        super().__init__(message)
        self.details = details or {}
        self.code = code


class FixtureResetBlockedError(ValueError):
    """
    Raised when an organizer attempts to reset / regenerate fixtures while
    matches are already in progress, completed, or under dispute.

    The error carries a structured ``code`` and ``details`` payload so the TOC
    frontend can show the correct UI:

    * ``code='fixtures_in_progress'`` — matches are dirty, organizer needs an
      admin force-override to proceed.
    * ``code='tournament_finalized'`` — tournament is COMPLETED / ARCHIVED;
      no reset is possible. Organizer must clone-and-archive instead.
    """

    def __init__(self, message: str, *, code: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _classify_fixture_state(tournament, *, bracket_only: bool = False) -> Dict[str, Any]:
    """
    Classify the current state of a tournament's fixtures for reset-safety checks.

    Returns a dict with:
        is_finalized:    bool   tournament.status in {completed, archived}
        dirty:           bool   any match is past pre-game state (live/completed/forfeit/etc)
        dirty_count:     int    number of dirty matches
        total_matches:   int    total non-deleted matches
        sample_states:   list   up to 3 sample (state, count) tuples for diagnostics

    Pre-game match states (``scheduled``, ``check_in``, ``ready``) are considered
    safe to discard. Anything past that — ``live``, ``pending_result``, ``completed``,
    ``forfeit``, ``cancelled``, ``disputed`` — represents user-entered data and
    should require an admin override before being destroyed.

    This helper is format-agnostic. It's used by every strategy's reset path
    and by the TOCBracketsService.reset_bracket() entry point.
    """
    PRE_GAME = {Match.SCHEDULED, Match.CHECK_IN, Match.READY}

    status = (getattr(tournament, "status", "") or "").lower()
    is_finalized = status in {"completed", "archived"}

    matches = Match.objects.filter(
        tournament=tournament,
        is_deleted=False,
    ).only("state")
    if bracket_only:
        matches = matches.filter(bracket__isnull=False)
    total_matches = matches.count()

    dirty_qs = matches.exclude(state__in=PRE_GAME)
    dirty_count = dirty_qs.count()

    sample_states: List[tuple] = []
    if dirty_count:
        from collections import Counter
        state_counter = Counter(dirty_qs.values_list("state", flat=True))
        sample_states = state_counter.most_common(3)

    return {
        "is_finalized":  is_finalized,
        "dirty":         dirty_count > 0,
        "dirty_count":   dirty_count,
        "total_matches": total_matches,
        "sample_states": sample_states,
    }


def _ensure_reset_allowed(tournament, *, force: bool = False, actor=None, bracket_only: bool = False) -> None:
    """
    Gate-keeper for fixture/bracket reset operations.

    Rules:
    * If ``tournament.status`` is COMPLETED / ARCHIVED → always block.
      Organizer must archive-and-clone instead.
    * If any matches are dirty (past pre-game state) AND ``force`` is False
      → block with ``code='fixtures_in_progress'``.
    * If dirty AND ``force=True`` AND actor is staff/superuser → allow.
    * If dirty AND ``force=True`` AND actor is organizer-only → block.
      Force overrides require platform-admin level credentials.

    Raises ``FixtureResetBlockedError`` on violation.
    """
    state = _classify_fixture_state(tournament, bracket_only=bracket_only)

    if state["is_finalized"]:
        raise FixtureResetBlockedError(
            "This tournament has been finalized. To re-run, archive it and "
            "clone a fresh tournament.",
            code="tournament_finalized",
            details={"status": tournament.status},
        )

    if not state["dirty"]:
        return  # clean reset — allowed

    # Dirty but force flag set → check actor permission level
    if force:
        is_admin = bool(
            actor and (getattr(actor, "is_staff", False) or getattr(actor, "is_superuser", False))
        )
        if not is_admin:
            raise FixtureResetBlockedError(
                "Force reset requires a platform admin. Tournament organizers "
                "cannot override this safeguard once matches have been played.",
                code="force_requires_admin",
                details={
                    "dirty_count":    state["dirty_count"],
                    "total_matches":  state["total_matches"],
                },
            )
        logger.warning(
            "FORCE RESET tournament=%s actor=%s dirty=%d/%d states=%s",
            tournament.id, getattr(actor, "username", "?"),
            state["dirty_count"], state["total_matches"], state["sample_states"],
        )
        return  # admin override — allowed (caller proceeds to delete)

    # Dirty + no force → blocked, prompt frontend for admin override
    raise FixtureResetBlockedError(
        f"{state['dirty_count']} of {state['total_matches']} matches have already "
        f"been played or are in progress. Resetting will destroy match results. "
        f"A platform admin can force this through if absolutely necessary.",
        code="fixtures_in_progress",
        details={
            "dirty_count":    state["dirty_count"],
            "total_matches":  state["total_matches"],
            "sample_states":  state["sample_states"],
        },
    )


class TOCBracketsService:
    """TOC-level bracket, group-stage, and qualifier operations."""

    @staticmethod
    def _is_placeholder_name(value: Any) -> bool:
        text = str(value or '').strip().lower()
        return not text or text in {'tba', 'tbd', 'pending', 'to be decided', 'to be announced'}

    @staticmethod
    def _coerce_group_id(raw_group_id: Any) -> Optional[int]:
        """Normalize group_id from JSON payloads to int when possible."""
        if raw_group_id is None:
            return None
        try:
            return int(raw_group_id)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _group_stage_match_stats(tournament, group_ids: set[int]) -> Dict[int, Dict[str, int]]:
        """Return per-group totals for bracket-less matches that are tagged with lobby_info.group_id.

        Uses a JSONB ``__group_id__in`` filter so PostgreSQL skips matches that
        don't belong to any of the requested groups. This is significantly
        faster than iterating every bracket-less match in Python.
        """
        stats = {
            gid: {"total": 0, "completed": 0}
            for gid in group_ids
        }
        if not group_ids:
            return stats

        # DB-side filter for matches whose lobby_info.group_id ∈ group_ids
        from django.db.models import Q
        gid_list = list(group_ids)
        matches = (
            Match.objects.filter(
                tournament=tournament,
                bracket__isnull=True,
                is_deleted=False,
            )
            .filter(
                Q(lobby_info__group_id__in=gid_list)
                | Q(lobby_info__group_id__in=[str(g) for g in gid_list])
            )
            .only("id", "state", "lobby_info")
        )

        for match in matches.iterator():
            group_id = TOCBracketsService._coerce_group_id((match.lobby_info or {}).get("group_id"))
            if group_id not in stats:
                continue
            stats[group_id]["total"] += 1
            if match.state in (Match.COMPLETED, Match.FORFEIT):
                stats[group_id]["completed"] += 1

        return stats

    @staticmethod
    def _group_stage_match_ids(tournament, group_ids: set[int]) -> List[int]:
        """Collect IDs of bracket-less matches that belong to the given groups via lobby_info.group_id."""
        if not group_ids:
            return []

        ids: List[int] = []
        matches = Match.objects.filter(
            tournament=tournament,
            bracket__isnull=True,
            is_deleted=False,
        ).only("id", "lobby_info")

        for match in matches.iterator():
            group_id = TOCBracketsService._coerce_group_id((match.lobby_info or {}).get("group_id"))
            if group_id in group_ids:
                ids.append(match.id)

        return ids

    @staticmethod
    def _group_generation_diagnostics(groups: List[Dict[str, Any]], rounds: int) -> Dict[str, Any]:
        """Summarize group readiness and expected output for match generation."""
        blocked_groups: List[Dict[str, Any]] = []
        ready_groups: List[Dict[str, Any]] = []
        expected_matches = 0

        for group in groups:
            standings = group.get("standings") or []
            participant_keys = set()
            orphan_entries = 0

            for standing in standings:
                team_id = (standing or {}).get("team_id")
                user_id = (standing or {}).get("user_id")
                if team_id not in (None, "", 0):
                    participant_keys.add(f"team:{team_id}")
                elif user_id not in (None, "", 0):
                    participant_keys.add(f"user:{user_id}")
                else:
                    orphan_entries += 1

            participant_count = len(participant_keys)
            group_name = group.get("name") or f"Group {group.get('id')}"

            if participant_count < 2:
                reason = (
                    f"{group_name} has only {participant_count} active participant"
                    f"{'s' if participant_count != 1 else ''}."
                )
                if orphan_entries > 0:
                    reason += (
                        f" {orphan_entries} roster entr"
                        f"{'ies are' if orphan_entries != 1 else 'y is'} missing linked team/user IDs."
                    )
                blocked_groups.append({
                    "group_id": group.get("id"),
                    "group_name": group_name,
                    "participant_count": participant_count,
                    "orphan_entries": orphan_entries,
                    "reason": reason,
                })
                continue

            group_expected = ((participant_count * (participant_count - 1)) // 2) * rounds
            expected_matches += group_expected
            ready_groups.append({
                "group_id": group.get("id"),
                "group_name": group_name,
                "participant_count": participant_count,
                "expected_matches": group_expected,
            })

        return {
            "rounds": rounds,
            "group_count": len(groups),
            "ready_group_count": len(ready_groups),
            "blocked_group_count": len(blocked_groups),
            "expected_matches": expected_matches,
            "ready_groups": ready_groups,
            "blocked_groups": blocked_groups,
        }

    @staticmethod
    def _registered_user_ids_for_participant_ids(tournament, participant_ids: List[int]) -> List[int]:
        """Resolve registration user IDs for participant IDs (user IDs for solo, team IDs for team events)."""
        ids = [int(pid) for pid in participant_ids if pid]
        if not ids:
            return []

        regs = Registration.objects.filter(
            tournament=tournament,
            status__in=["confirmed", "auto_approved"],
            is_deleted=False,
            user__isnull=False,
        ).filter(
            Q(user_id__in=ids) | Q(team_id__in=ids)
        )
        return list(regs.values_list("user_id", flat=True).distinct())

    @staticmethod
    def _match_participant_user_ids(tournament, match: Match) -> List[int]:
        """Resolve participant user IDs for a match from registered users."""
        participant_ids = [match.participant1_id, match.participant2_id]
        return TOCBracketsService._registered_user_ids_for_participant_ids(
            tournament,
            [pid for pid in participant_ids if pid],
        )

    @staticmethod
    def _participant_reschedule_settings(tournament) -> Dict[str, Any]:
        """Read participant-driven rescheduling policy from tournament config."""
        config = tournament.config if isinstance(tournament.config, dict) else {}
        policy = config.get("participant_rescheduling")
        if not isinstance(policy, dict):
            policy = {}

        allow = bool(policy.get("allow_participant_rescheduling", False))

        raw_deadline_minutes = policy.get("deadline_minutes_before")
        if raw_deadline_minutes is None:
            raw_deadline_hours = policy.get("deadline_hours_before")
            if raw_deadline_hours is None:
                deadline_minutes = 120
            else:
                try:
                    deadline_minutes = int(float(raw_deadline_hours) * 60)
                except (TypeError, ValueError):
                    deadline_minutes = 120
        else:
            try:
                deadline_minutes = int(raw_deadline_minutes)
            except (TypeError, ValueError):
                deadline_minutes = 120

        deadline_minutes = max(5, min(deadline_minutes, 10080))

        return {
            "allow_participant_rescheduling": allow,
            "deadline_minutes_before": deadline_minutes,
        }

    @staticmethod
    def get_participant_reschedule_settings(tournament) -> Dict[str, Any]:
        """Public settings payload for TOC schedule controls."""
        settings = TOCBracketsService._participant_reschedule_settings(tournament)
        settings["deadline_hours_before"] = round(settings["deadline_minutes_before"] / 60, 2)
        return settings

    @staticmethod
    def update_participant_reschedule_settings(tournament, data: Dict[str, Any], user) -> Dict[str, Any]:
        """Persist participant rescheduling policy under tournament.config."""
        current = TOCBracketsService._participant_reschedule_settings(tournament)
        allow = current["allow_participant_rescheduling"]
        deadline_minutes = current["deadline_minutes_before"]

        if "allow_participant_rescheduling" in data:
            allow = bool(data.get("allow_participant_rescheduling"))

        if "deadline_minutes_before" in data:
            try:
                deadline_minutes = int(data.get("deadline_minutes_before"))
            except (TypeError, ValueError):
                raise ValueError("deadline_minutes_before must be a number.")
        elif "deadline_hours_before" in data:
            try:
                deadline_minutes = int(float(data.get("deadline_hours_before")) * 60)
            except (TypeError, ValueError):
                raise ValueError("deadline_hours_before must be a number.")

        deadline_minutes = max(5, min(deadline_minutes, 10080))

        config = tournament.config if isinstance(tournament.config, dict) else {}
        policy = config.get("participant_rescheduling") if isinstance(config.get("participant_rescheduling"), dict) else {}
        policy["allow_participant_rescheduling"] = allow
        policy["deadline_minutes_before"] = deadline_minutes
        policy["updated_at"] = timezone.now().isoformat()
        policy["updated_by"] = getattr(user, "id", None)

        config["participant_rescheduling"] = policy
        tournament.config = config
        tournament.save(update_fields=["config"])

        payload = TOCBracketsService.get_participant_reschedule_settings(tournament)
        payload["updated_by"] = getattr(user, "id", None)
        return payload

    @staticmethod
    def _fire_schedule_generated_event(
        tournament,
        *,
        scheduled_count: int,
        round_count: int,
        force_email: bool = False,
        target_user_ids: Optional[List[int]] = None,
        reason: str = "",
    ) -> None:
        """Fire a normalized schedule_generated notification payload."""
        try:
            from apps.tournaments.api.toc.notifications_service import TOCNotificationsService

            context: Dict[str, Any] = {
                "scheduled_count": max(0, int(scheduled_count or 0)),
                "round_count": max(0, int(round_count or 0)),
                "force_email": bool(force_email),
                "dedupe": False,
                "url": f"/tournaments/{tournament.slug}/hub/",
            }

            if reason:
                context["reason"] = str(reason)

            if isinstance(target_user_ids, list):
                normalized_ids = []
                for raw_id in target_user_ids:
                    try:
                        parsed = int(raw_id)
                    except (TypeError, ValueError):
                        continue
                    if parsed > 0:
                        normalized_ids.append(parsed)
                if normalized_ids:
                    # Keep recipient list stable and duplicate-free.
                    context["target_user_ids"] = sorted(set(normalized_ids))

            TOCNotificationsService.fire_auto_event(tournament, "schedule_generated", context)
        except Exception:
            pass

    # ── Bracket generation / management ────────────────────────

    @staticmethod
    @transaction.atomic
    def generate_bracket(tournament, user, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Generate bracket from confirmed registrations + seeding.

        Sprint 29: Added re-generation guard — prevents accidental
        destruction of an existing bracket. Must reset first.
        """
        tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
        data = data or {}
        if (
            "third_place_match_enabled" in data or
            "bronze_match_enabled" in data
        ):
            config = dict(getattr(tournament, "config", None) or {})
            bracket_settings = dict(config.get("bracket_settings") or {})
            enabled = bool(
                data.get("third_place_match_enabled") or
                data.get("bronze_match_enabled")
            )
            bracket_settings["third_place_match_enabled"] = enabled
            bracket_settings["bronze_match_enabled"] = enabled
            config["bracket_settings"] = bracket_settings
            tournament.config = config
            tournament.save(update_fields=["config"])

        # ── Non-bracket formats route BEFORE the Bracket existence check ────────
        # Round Robin and Battle Royale never create a Bracket object — they use
        # GroupStage / leaderboard infrastructure instead.  An existing Bracket
        # (e.g. from a previous SE generation before the format was changed)
        # must NOT block them.  Each strategy owns its own idempotency guard.
        _NON_BRACKET_FORMATS = {Tournament.ROUND_ROBIN, Tournament.BATTLE_ROYALE}
        if tournament.format in _NON_BRACKET_FORMATS:
            from apps.tournaments.services.format_strategy import (
                get_strategy,
                format_has_strategy,
            )
            fmt = tournament.format
            if not format_has_strategy(fmt):
                raise ValueError(
                    f"No format strategy registered for '{fmt}'."
                )
            try:
                result = get_strategy(fmt).generate_fixtures(tournament, data)
            except Exception as exc:
                raise ValueError(str(exc))
            try:
                from apps.tournaments.api.toc.notifications_service import TOCNotificationsService
                TOCNotificationsService.fire_auto_event(tournament, "bracket_generated")
            except Exception:
                pass
            try:
                from apps.tournaments.api.toc.cache_utils import bump_toc_scopes
                bump_toc_scopes(tournament.id, "brackets", "matches", "overview", "standings", "analytics")
            except Exception:
                pass
            return result

        # ── Bracket existence guard (bracket-based formats only) ────────────
        existing = Bracket.objects.filter(tournament=tournament).first()
        if existing:
            if tournament.format == Tournament.GROUP_PLAYOFF:
                config = (tournament.config or {}).get("knockout_config", {})
                seeding = data.get("seeding_method")
                bracket_format = data.get("bracket_format") or data.get("format")
                existing_seeding = config.get("seeding_method", "group_standings")
                same_seeding = (
                    not seeding
                    or seeding == existing_seeding
                    or (existing_seeding == "playoff_cross_group" and seeding == "group_standings")
                )
                same_format = not bracket_format or bracket_format.replace("_", "-") == config.get("format", "single-elimination")
                if same_seeding and same_format and not {
                    "third_place_match_enabled", "bronze_match_enabled",
                }.intersection(data):
                    return TOCBracketsService._serialize_bracket(existing)
            raise ValueError(
                "A bracket already exists. Reset the current bracket "
                "before generating a new one."
            )

        if tournament.format == Tournament.GROUP_PLAYOFF:
            from apps.tournaments.services.tournament_service import TournamentService

            requested_format = data.get("bracket_format") or data.get("format")
            requested_seeding = data.get("seeding_method")

            if requested_format or requested_seeding:
                config = tournament.config or {}
                knockout_config = dict(config.get("knockout_config") or {})
                existing_seeding = str(knockout_config.get("seeding_method") or "").strip().lower()
                if requested_format:
                    knockout_config["format"] = str(requested_format).replace("_", "-")
                if requested_seeding and not (existing_seeding == "playoff_cross_group" and requested_seeding == "group_standings"):
                    knockout_config["seeding_method"] = str(requested_seeding)
                config["knockout_config"] = knockout_config
                tournament.config = config
                tournament.save(update_fields=["config"])

            try:
                bracket = TournamentService.transition_to_knockout_stage(tournament.id)
            except Exception as exc:
                raise ValueError(str(exc))
        else:
            # Phase 3: route all remaining formats (SE, DE, Swiss, and any
            # future registered format) through the strategy layer so that
            # create_matches_from_bracket() is guaranteed to run after node
            # generation.  Unknown / unregistered formats fall through to the
            # bare generate_bracket_universal_safe() as a safe fallback.
            from apps.tournaments.services.format_strategy import (
                get_strategy,
                format_has_strategy,
            )
            fmt = tournament.format
            if format_has_strategy(fmt):
                try:
                    get_strategy(fmt).generate_fixtures(tournament, data)
                except Exception as exc:
                    raise ValueError(str(exc))
                # Fetch the bracket the strategy just created for serialization.
                bracket = (
                    Bracket.objects.filter(tournament=tournament)
                    .order_by("-id")
                    .first()
                )
                if bracket is None:
                    raise ValueError(
                        f"Strategy for '{fmt}' produced no Bracket row."
                    )
            else:
                # Unknown format — best-effort bare generation (no Match rows).
                bracket = BracketService.generate_bracket_universal_safe(
                    tournament_id=tournament.id,
                    bracket_format=data.get("bracket_format") or data.get("format"),
                    seeding_method=data.get("seeding_method"),
                )

        # Fire auto-notification for bracket generation
        try:
            from apps.tournaments.api.toc.notifications_service import TOCNotificationsService
            TOCNotificationsService.fire_auto_event(tournament, "bracket_generated")
        except Exception:
            pass
        return TOCBracketsService._serialize_bracket(bracket)

    @staticmethod
    def reset_bracket(tournament, user, *, force: bool = False) -> Dict[str, Any]:
        """
        Reset bracket / fixtures — routes to the format strategy for clean teardown.

        Safety gate (enforced by ``_ensure_reset_allowed``):
        * COMPLETED / ARCHIVED tournaments — reset is always blocked.
        * Tournaments with played matches — require ``force=True`` AND a
          staff/superuser ``user``. Organizers cannot override this.

        Raises ``FixtureResetBlockedError`` (subclass of ``ValueError``) when
        the safety gate refuses. The view layer catches and translates these
        into structured 409/403 responses with ``code`` and ``details`` so
        the frontend can show the right confirmation flow.
        """
        if tournament.format == Tournament.ROUND_ROBIN:
            # Round Robin uses Group/GroupStage data, not Bracket rows.
            from apps.tournaments.services.format_strategy import get_strategy
            get_strategy(Tournament.ROUND_ROBIN).reset_fixtures(
                tournament, force=force, actor=user
            )
            return {"status": "reset", "message": "Fixtures reset. Generate new ones."}

        # All other formats: enforce safety gate at the service layer too,
        # then delete Bracket + bracket-linked Matches.
        # A playoff reset leaves group results alone, so only playoff matches block it.
        _ensure_reset_allowed(
            tournament, force=force, actor=user,
            bracket_only=tournament.format == Tournament.GROUP_PLAYOFF,
        )
        Bracket.objects.filter(tournament=tournament).delete()
        Match.objects.filter(
            tournament=tournament, bracket__isnull=False
        ).delete()

        # For GROUP_PLAYOFF tournaments, also reset stage back to group_stage
        # so the admin can re-run "Generate Playoffs" without hitting the
        # "already in knockout stage" guard.
        if tournament.format == Tournament.GROUP_PLAYOFF:
            current_stage = tournament.get_current_stage()
            if current_stage == Tournament.STAGE_KNOCKOUT:
                from apps.tournaments.services.play_in_stage_service import get_play_in_group
                fallback_stage = (
                    Tournament.STAGE_PLAY_IN
                    if get_play_in_group(tournament) is not None
                    else Tournament.STAGE_GROUP
                )
                tournament.set_current_stage(fallback_stage, save=True)
                # Stop the automatic draw until the organizer generates playoffs again.
                tournament.config = {**(tournament.config or {}), 'playoffs_held': True}
                tournament.save(update_fields=['config'])
                logger.info(
                    f"Reset tournament '{tournament.name}' stage from knockout back to {fallback_stage}."
                )

        return {"status": "reset", "message": "Bracket reset. Generate a new one."}

    @staticmethod
    def create_bronze_match(tournament, user) -> Dict[str, Any]:
        """Repair action: create a third-place match from known semifinal losers."""
        try:
            match = BracketService.create_bronze_match_from_semifinal_losers(
                tournament.id,
                actor=user,
            )
        except ValidationError as exc:
            raise ValueError(str(exc))
        from apps.tournaments.services.match_read_model import MatchReadModel
        return {
            "status": "created",
            "message": "Bronze match created from semifinal losers.",
            "match": MatchReadModel.for_tournament(tournament).by_id(match.id),
        }

    @staticmethod
    def publish_bracket(tournament, user) -> Dict[str, Any]:
        """Finalize and publish bracket to participants."""
        bracket = Bracket.objects.filter(tournament=tournament).first()
        if not bracket:
            raise ValueError("No bracket to publish.")
        if bracket.is_finalized:
            raise ValueError("Bracket already published.")
        bracket = BracketService.finalize_bracket(
            bracket_id=bracket.id, finalized_by=user
        )
        # Fire auto-notification for bracket publication
        try:
            from apps.tournaments.api.toc.notifications_service import TOCNotificationsService
            TOCNotificationsService.fire_auto_event(tournament, "bracket_published")
        except Exception:
            pass
        return TOCBracketsService._serialize_bracket(bracket)

    @staticmethod
    def get_bracket(tournament) -> Dict[str, Any]:
        """Current bracket state as tree structure.

        For Round Robin tournaments, there is no Bracket tree — the competition
        runs through Group/GroupStage/GroupStanding infrastructure.  We return a
        bracket-compatible envelope with ``is_round_robin=True`` and the full
        group payload embedded so the TOC brackets tab can render the league
        table and so button state management (Generate / Reset) works correctly.
        """
        if tournament.format in (Tournament.ROUND_ROBIN, Tournament.BATTLE_ROYALE):
            # Lightweight existence-only envelope. The full groups payload is
            # served by GET /groups/ and is fetched independently by the
            # frontend; embedding it here would duplicate the heavy query on
            # every page load (was the root cause of TOC tab slowness).
            stage_exists = GroupStage.objects.filter(tournament=tournament).exists()
            fixtures_exist = stage_exists and Match.objects.filter(
                tournament=tournament, bracket__isnull=True, is_deleted=False,
            ).exists()
            return {
                "exists": fixtures_exist,
                "is_round_robin": True,   # frontend flag — both RR & BR use this gate
                "is_battle_royale": tournament.format == Tournament.BATTLE_ROYALE,
                "bracket": None,
                "nodes": [],
                "current_stage": None,
            }

        bracket = Bracket.objects.filter(tournament=tournament).first()
        if not bracket:
            return {"exists": False, "bracket": None, "nodes": []}

        try:
            viz = BracketService.get_bracket_visualization_data(bracket.id)
        except Exception:
            viz = {}

        bstruct = bracket.bracket_structure or {}
        skip_byes = bool(bstruct.get("skip_byes_in_display"))
        nodes_qs = BracketNode.objects.filter(bracket=bracket).select_related(
            "match", "parent_node"
        ).order_by("round_number", "match_number_in_round")
        nodes = [n for n in nodes_qs if not (skip_byes and n.is_bye)]

        # Batch-resolve team names & logos for all participant IDs in nodes
        is_team = tournament.participation_type != 'solo'
        participant_ids = set()
        for n in nodes:
            match_obj = getattr(n, 'match', None)
            for raw_id in (
                n.participant1_id,
                n.participant2_id,
                getattr(match_obj, 'participant1_id', None),
                getattr(match_obj, 'participant2_id', None),
                getattr(match_obj, 'winner_id', None),
                getattr(match_obj, 'loser_id', None),
            ):
                if raw_id:
                    participant_ids.add(raw_id)
        from apps.tournaments.services.participant_identity import ParticipantIdentityService
        identity_map = ParticipantIdentityService.for_match_participants(
            tournament,
            participant_ids,
        )
        team_map = {}
        if is_team:
            if participant_ids:
                try:
                    from apps.organizations.models.team import Team as OrgTeam
                    teams = OrgTeam.objects.filter(
                        id__in=participant_ids
                    ).select_related('organization')
                    for t in teams:
                        logo_url = ''
                        try:
                            if t.logo:
                                logo_url = t.logo.url
                            elif t.organization and getattr(t.organization, 'enforce_brand', False) and getattr(t.organization, 'logo', None):
                                logo_url = t.organization.logo.url
                        except (ValueError, Exception):
                            pass
                        team_map[t.id] = {
                            'name': t.name,
                            'tag': t.tag or '',
                            'logo_url': logo_url,
                        }
                except Exception:
                    pass

        # For double elimination, annotate GF / GFR nodes so the frontend
        # can render them with special labels and visual treatment.
        is_double_elim = (bracket.format == Bracket.DOUBLE_ELIMINATION)
        gf_round = gfr_round = None
        if is_double_elim:
            bstruct = bracket.bracket_structure or {}
            wb_rounds = bstruct.get("wb_rounds", 0)
            if wb_rounds:
                gf_round = wb_rounds + 1
                gfr_round = wb_rounds + 2

        from apps.tournaments.services import knockout_plan
        planned = knockout_plan.planned_times(tournament)

        def _final_name(name):
            # "Grand Final" belongs to double elimination; a single-elimination last round is the Final.
            if not is_double_elim and str(name or '').strip().lower() in ('grand final', 'grand finals'):
                return 'Final'
            return name

        def _annotate(n):
            data = TOCBracketsService._serialize_node(
                n,
                team_map=team_map,
                is_team=is_team,
                identity_map=identity_map,
            )
            if not n.match_id and n.id in planned:
                data["planned_time"] = planned[n.id].isoformat()
            if gf_round and n.bracket_type == BracketNode.MAIN:
                data["is_gf"] = n.round_number == gf_round
                data["is_gf_reset"] = n.round_number == gfr_round
            else:
                data["is_gf"] = False
                data["is_gf_reset"] = False
            if bstruct.get("seeding_mode") == "playoff_cross_group":
                rn_key = str(n.match_number_in_round)
                r1_codes = bstruct.get("playoff_codes") or {}
                r2_codes = bstruct.get("r2_match_codes") or {}
                r3_codes = bstruct.get("r3_match_codes") or {}
                r4_codes = bstruct.get("r4_match_codes") or {}
                code_map = {1: r1_codes, 2: r2_codes, 3: r3_codes, 4: r4_codes}.get(n.round_number, {})
                if rn_key in code_map:
                    data["card_label"] = code_map[rn_key]
                data["round_name"] = _final_name(bracket.get_round_name(n.round_number))
                if n.parent_node_id and getattr(n, "parent_node", None):
                    data["parent_match_number"] = n.parent_node.match_number_in_round
            return data

        current_stage = None
        if hasattr(tournament, 'get_current_stage'):
            current_stage = tournament.get_current_stage()

        round_names = {
            str(r.get("round_number")): _final_name(r.get("round_name"))
            for r in (bstruct.get("rounds") or [])
            if isinstance(r, dict) and r.get("round_number") and r.get("round_name")
        }

        return {
            "exists": True,
            "bracket": {
                **TOCBracketsService._serialize_bracket(bracket),
                "seeding_mode": bstruct.get("seeding_mode", ""),
                # Seeds are fixed once any knockout match exists; the TOC hides the seed editor.
                "has_matches": any(n.match_id for n in nodes),
                "round_names": round_names,
            },
            "visualization": viz,
            "nodes": [_annotate(n) for n in nodes],
            "current_stage": current_stage,
            # The same Tree / Matches model the Detail page and Hub draw, so all three agree.
            "view_model": TOCBracketsService._bracket_view_model(tournament),
        }

    @staticmethod
    def _bracket_view_model(tournament):
        from apps.tournaments.services import bracket_view_model
        try:
            return bracket_view_model.build(tournament)
        except Exception:
            logger.exception("TOC bracket view model failed for tournament %s", tournament.pk)
            return None

    @staticmethod
    def reorder_seeds(tournament, seeds: List[Dict], user) -> Dict[str, Any]:
        """Reorder seeding — expects [{registration_id, seed}] list."""
        bracket = Bracket.objects.filter(tournament=tournament).first()
        if not bracket:
            raise ValueError("No bracket exists. Generate first.")
        if bracket.is_finalized:
            raise ValueError("Cannot reorder seeds on a published bracket.")

        seed_map = {s["registration_id"]: s["seed"] for s in seeds}
        BracketService.apply_seeding(
            tournament_id=tournament.id,
            seeding_map=seed_map,
        )
        return {"status": "reordered", "count": len(seeds)}

    # ── Group Stage ────────────────────────────────────────────

    @staticmethod
    def get_groups(tournament) -> Dict[str, Any]:
        """Get group stage configuration and groups."""
        stage = GroupStage.objects.filter(tournament=tournament).first()
        if not stage:
            return {"exists": False, "stage": None, "groups": []}

        # Ranks and unresolved ties must reflect the latest results.
        if Match.objects.filter(
            tournament=tournament, bracket__isnull=True, state=Match.COMPLETED, is_deleted=False,
        ).exists():
            GroupStageService.calculate_group_standings(stage.id, include_scored_data=False)

        groups = list(Group.objects.filter(
            tournament=tournament, is_deleted=False
        ).order_by("display_order"))
        group_ids = {g.id for g in groups}
        match_stats = TOCBracketsService._group_stage_match_stats(tournament, group_ids)

        standings_qs = GroupStanding.objects.filter(
            group__in=groups,
            is_deleted=False,
        ).select_related('group', 'user').order_by('group_id', 'rank')
        standings = list(standings_qs)

        team_ids = {s.team_id for s in standings if s.team_id}
        team_name_map: Dict[int, str] = {}
        if team_ids:
            try:
                from apps.organizations.models.team import Team as OrgTeam

                teams = OrgTeam.objects.filter(id__in=team_ids).only('id', 'name')
                for team in teams:
                    team_name_map[team.id] = team.name
            except Exception:
                pass

        registration_name_map: Dict[int, str] = {}
        missing_team_ids = team_ids - set(team_name_map.keys())
        if missing_team_ids:
            try:
                name_rows = (
                    Registration.objects.filter(
                        tournament=tournament,
                        team_id__in=missing_team_ids,
                        is_deleted=False,
                    )
                    .exclude(display_name_override='')
                    .values_list('team_id', 'display_name_override')
                )
                for team_id, display_name in name_rows:
                    if team_id and display_name:
                        registration_name_map[int(team_id)] = display_name
            except Exception:
                pass

        standings_by_group: Dict[int, List[Dict[str, Any]]] = {}
        has_drawn_assignments = False
        for standing in standings:
            has_drawn_assignments = True

            display_name = '—'
            if standing.team_id:
                display_name = (
                    team_name_map.get(standing.team_id)
                    or registration_name_map.get(standing.team_id)
                    or f'Team {standing.team_id}'
                )
            elif getattr(standing, 'user', None):
                user = standing.user
                display_name = getattr(user, 'username', '') or str(standing.user_id)
            elif standing.user_id:
                display_name = str(standing.user_id)

            standings_by_group.setdefault(standing.group_id, []).append({
                "id": standing.id,
                "rank": standing.rank,
                "team_id": standing.team_id,
                "team_name": display_name,
                "user_id": standing.user_id,
                "matches_played": standing.matches_played,
                "wins": standing.matches_won,
                "draws": standing.matches_drawn,
                "losses": standing.matches_lost,
                "points": float(standing.points) if standing.points else 0,
                "goals_for": standing.goals_for,
                "goals_against": standing.goals_against,
                "goal_difference": standing.goal_difference,
                "is_advancing": standing.is_advancing,
                "is_eliminated": standing.is_eliminated,
            })

        result_groups = []
        total_matches = 0
        total_completed = 0
        for g in groups:
            group_standings = standings_by_group.get(g.id, [])

            g_stats = match_stats.get(g.id, {"total": 0, "completed": 0})
            g_total = int(g_stats.get("total") or 0)
            g_completed = int(g_stats.get("completed") or 0)
            is_completed = g_total > 0 and g_completed == g_total
            total_matches += g_total
            total_completed += g_completed

            g_cfg = g.config or {}
            g_stage_role = (
                "play_in"
                if (g_cfg.get("stage_role") == "play_in" or g_cfg.get("stage_key") == "play_in_stage")
                else "primary"
            )
            result_groups.append({
                "id": str(g.id),
                "name": g.name,
                "stage_role": g_stage_role,
                "display_order": g.display_order,
                "max_participants": g.max_participants,
                "advancement_count": g.advancement_count,
                "is_finalized": is_completed,
                "is_drawn": g.is_finalized,
                "matches_total": g_total,
                "matches_completed": g_completed,
                "standings": group_standings,
                "unresolved_ties": [
                    [
                        {
                            "participant_id": pid,
                            "name": next((
                                row["team_name"] for row in group_standings
                                if (row["team_id"] or row["user_id"]) == pid
                            ), str(pid)),
                        }
                        for pid in tie["participants"]
                    ]
                    for tie in (g.config or {}).get("unresolved_ties", [])
                ],
                "tie_resolutions": (g.config or {}).get("tie_resolutions", []),
            })

        stage_state = stage.state
        # Backfill draw state if standings exist but stage flag is stale (e.g. legacy/live-draw flows).
        if stage_state not in ("active", "completed") and has_drawn_assignments:
            stage_state = "active"

        from apps.tournaments.services.play_in_stage_service import (
            get_play_in_config,
            get_play_in_group,
        )
        play_in_cfg = get_play_in_config(tournament)
        play_in_grp = get_play_in_group(tournament)

        from apps.tournaments.services.round_naming import is_playoff_cross_group_mode
        playoff_cg = is_playoff_cross_group_mode(tournament)

        return {
            "exists": True,
            "stage": {
                "id": str(stage.id),
                "name": stage.name,
                "num_groups": stage.num_groups,
                "group_size": stage.group_size,
                "format": stage.format,
                "state": stage_state,
                "advancement_count_per_group": stage.advancement_count_per_group,
                "draw_audit": (stage.config or {}).get("draw_audit"),
                "matches_total": total_matches,
                "matches_completed": total_completed,
            },
            "current_stage": tournament.get_current_stage(),
            "playoff_cross_group": playoff_cg,
            "play_in_stage": {
                **play_in_cfg,
                "has_group": play_in_grp is not None,
                "group_id": str(play_in_grp.id) if play_in_grp else None,
            },
            "matches_total": total_matches,
            "matches_completed": total_completed,
            "groups": result_groups,
        }

    @staticmethod
    def configure_groups(tournament, data: Dict, user) -> Dict[str, Any]:
        """Configure group stage settings."""
        from apps.tournaments.services.play_in_stage_service import get_play_in_group
        if Bracket.objects.filter(tournament=tournament).exists():
            raise ValueError("Cannot reconfigure groups after the Knockout bracket is generated. Reset the bracket first.")
        if get_play_in_group(tournament) is not None:
            raise ValueError("Cannot reconfigure Stage 1 groups after the Second Chance Group is generated. Reset Stage 2 first.")
        num_groups = data.get("num_groups", 4)
        group_size = data.get("group_size", 4)
        match_format = data.get("format", "round_robin")
        advancement_count = data.get("advancement_count", 2)

        groups = GroupStageService.configure_groups(
            tournament_id=tournament.id,
            num_groups=num_groups,
            match_format=match_format,
            advancement_count=advancement_count,
        )

        # Create or update GroupStage record (the TOC UI queries this)
        stage, _ = GroupStage.objects.update_or_create(
            tournament=tournament,
            defaults={
                'name': 'Group Stage',
                'num_groups': num_groups,
                'group_size': group_size,
                'format': match_format,
                'state': 'pending',
                'advancement_count_per_group': advancement_count,
            }
        )
        return TOCBracketsService.get_groups(tournament)

    @staticmethod
    def draw_groups(tournament, data: Dict, user) -> Dict[str, Any]:
        """Execute group draw.

        Sprint 29: Added re-draw guard — prevents accidental
        destruction of already-drawn groups.
        """
        draw_method = data.get("method", "random")
        stage = GroupStage.objects.filter(tournament=tournament).first()
        if not stage:
            raise ValueError("Configure groups first.")
        if stage.state in ('active', 'completed'):
            raise ValueError(
                "Groups have already been drawn (stage is "
                f"'{stage.state}'). Reset the group stage before "
                "re-drawing."
            )

        GroupStageService.draw_groups(
            tournament_id=tournament.id,
            draw_method=draw_method,
        )
        # Update stage state
        stage.state = 'active'
        stage.save(update_fields=['state'])

        notify_participants = bool(data.get("notify_participants", True))
        force_email = bool(data.get("force_email", notify_participants))

        # Fire auto-notification for group draw completion
        if notify_participants:
            try:
                from apps.tournaments.api.toc.notifications_service import TOCNotificationsService
                TOCNotificationsService.fire_auto_event(
                    tournament,
                    "group_draw_completed",
                    {
                        "force_email": force_email,
                        "dedupe": False,
                        "url": f"/tournaments/{tournament.slug}/hub/",
                    },
                )
            except Exception:
                pass
        return TOCBracketsService.get_groups(tournament)

    @staticmethod
    def generate_group_matches(tournament, data: Dict, user) -> Dict[str, Any]:
        """Generate round-robin matches for drawn groups."""
        stage = GroupStage.objects.filter(tournament=tournament).first()
        if not stage:
            raise ValueError("Configure groups first.")

        groups_snapshot = TOCBracketsService.get_groups(tournament)
        groups = [g for g in groups_snapshot.get("groups", []) if g.get("stage_role") != "play_in"]
        if not groups:
            raise ValueError("No groups configured.")

        stage_snapshot = groups_snapshot.get("stage") or {}
        stage_state = str(stage_snapshot.get("state") or stage.state or "").lower()
        has_drawn_assignments = any(bool(g.get("standings")) for g in groups)
        if stage_state not in ("active", "completed") and not has_drawn_assignments:
            raise ValueError("Draw groups first, then generate matches.")

        stage_group_ids = {
            TOCBracketsService._coerce_group_id(g.get("id"))
            for g in groups
            if g.get("id") is not None
        }
        stage_group_ids.discard(None)
        existing_group_match_ids = TOCBracketsService._group_stage_match_ids(tournament, stage_group_ids)
        existing_total = len(existing_group_match_ids)

        allow_regenerate = bool(data.get("allow_regenerate", False))
        if existing_total > 0:
            if not allow_regenerate:
                raise ValueError(
                    "Group matches already exist. Use Re-Generate Matches to replace the current schedule."
                )
            Match.objects.filter(id__in=existing_group_match_ids).delete()

        default_rounds = 2 if (stage.format or "").lower() == "double_round_robin" else 1
        rounds = int(data.get("rounds") or default_rounds)
        if rounds not in (1, 2):
            raise ValueError("rounds must be 1 or 2.")

        diagnostics = TOCBracketsService._group_generation_diagnostics(groups, rounds)
        if diagnostics["ready_group_count"] <= 0:
            blocked = diagnostics.get("blocked_groups") or []
            if blocked:
                raise GroupMatchGenerationError(
                    blocked[0].get("reason") or "No groups are eligible for match generation.",
                    details=diagnostics,
                    code="group_generation_blocked",
                )
            raise GroupMatchGenerationError(
                "No active groups with at least 2 participants were found.",
                details=diagnostics,
                code="group_generation_blocked",
            )

        generated = GroupStageService.generate_group_matches(stage.id, rounds=rounds)
        if generated <= 0:
            blocked = diagnostics.get("blocked_groups") or []
            if blocked:
                raise GroupMatchGenerationError(
                    blocked[0].get("reason") or "No matches were generated due to invalid group rosters.",
                    details=diagnostics,
                    code="group_generation_zero_output",
                )
            raise GroupMatchGenerationError(
                "No matches were generated even though groups appear eligible. Reset and draw groups again, then retry.",
                details=diagnostics,
                code="group_generation_zero_output",
            )

        if stage.state != "active":
            stage.state = "active"
            stage.save(update_fields=["state"])

        return {
            "status": "generated",
            "generated_matches": generated,
            "rounds": rounds,
            "generation_summary": diagnostics,
            "groups": TOCBracketsService.get_groups(tournament).get("groups", []),
        }

    @staticmethod
    def reset_groups(tournament, user) -> Dict[str, Any]:
        """Reset group draw — clears standings and returns stage to pending.

        Sprint 29: Allows re-drawing groups after reset.
        """
        from apps.tournaments.services.play_in_stage_service import get_play_in_group
        if Bracket.objects.filter(tournament=tournament).exists():
            raise ValueError("Reset the Knockout bracket before resetting the group stage.")
        if get_play_in_group(tournament) is not None:
            raise ValueError("Reset the Second Chance Group before resetting Stage 1 groups.")
        stage = GroupStage.objects.filter(tournament=tournament).first()
        if not stage:
            raise ValueError("No group stage configured.")

        # Clear all standings
        GroupStanding.objects.filter(
            group__tournament=tournament,
        ).delete()

        # Reset group draw markers on active groups.
        Group.objects.filter(tournament=tournament, is_deleted=False).update(is_finalized=False)

        # Clear only generated group-stage matches tied to current groups.
        group_ids = set(
            Group.objects.filter(tournament=tournament, is_deleted=False).values_list("id", flat=True)
        )
        group_match_ids = TOCBracketsService._group_stage_match_ids(tournament, group_ids)
        if group_match_ids:
            Match.objects.filter(id__in=group_match_ids).delete()

        # Reset stage state
        stage.state = 'pending'
        stage.config = {
            k: v for k, v in (stage.config or {}).items()
            if k != 'draw_audit'
        }
        stage.save(update_fields=['state', 'config'])

        return {
            "status": "reset",
            "message": "Group draw reset. You can now re-draw.",
        }

    @staticmethod
    @transaction.atomic
    def resolve_group_tie(tournament, user, *, group_id, order, reason: str) -> Dict[str, Any]:
        """Record the organizer's documented decision for a level group table."""
        reason = str(reason or "").strip()
        if len(reason) < 10:
            raise ValueError("Say how the tie was decided (for example the deciding-match score).")
        if Match.objects.filter(tournament=tournament, bracket__isnull=False, is_deleted=False).exists():
            raise ValueError("The playoffs are already drawn. Reset the playoff bracket first.")
        # A refused playoff draw rolls its recalculation back, so work from fresh figures.
        stage = GroupStage.objects.filter(tournament=tournament).first()
        if stage:
            GroupStageService.calculate_group_standings(stage.id, include_scored_data=False)
        try:
            group = Group.objects.select_for_update().get(
                pk=int(group_id), tournament=tournament, is_deleted=False,
            )
            order = [int(pid) for pid in order]
        except (Group.DoesNotExist, TypeError, ValueError):
            raise ValueError("Unknown group or finishing order.")
        config = dict(group.config or {})
        tie = next((
            tie for tie in config.get("unresolved_ties", [])
            if len(order) == len(set(order)) and set(order) == set(tie["participants"])
        ), None)
        if not tie:
            raise ValueError("That order does not match an unresolved tie. Refresh the standings.")
        config["tie_resolutions"] = [*config.get("tie_resolutions", []), {
            "order": order,
            "signature": tie["signature"],
            "reason": reason[:500],
            "decided_by": user.get_username(),
            "decided_at": timezone.now().isoformat(),
        }]
        group.config = config
        group.save(update_fields=["config"])
        GroupStageService.calculate_group_standings(stage.id, include_scored_data=False)
        return {"status": "resolved", "message": "Tie resolved and recorded."}

    @staticmethod
    def get_group_standings(tournament) -> Dict[str, Any]:
        """Get all group standings."""
        stage = GroupStage.objects.filter(tournament=tournament).first()
        if not stage:
            return {"groups": []}
        try:
            standings = GroupStageService.calculate_group_standings(stage.id)
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(
                f"calculate_group_standings failed for stage {stage.id}: {e}"
            )
            standings = {}
        return {"groups": standings}

    # ── Schedule ──────────────────────────────────────────────

    @staticmethod
    def get_schedule(tournament) -> Dict[str, Any]:
        """
        Full schedule: all matches with times, stations, status,
        group names, conflict detection, and summary statistics.

        Sprint 27: Enhanced with conflict detection, group info,
        per-day breakdown, and estimated completion time.
        """
        matches_qs = Match.objects.filter(
            tournament=tournament,
            is_deleted=False,
        ).exclude(
            state=Match.CANCELLED,
        ).only(
            'id',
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
            'scheduled_time',
            'started_at',
            'completed_at',
            'stream_url',
            'best_of',
            'game_scores',
            'bracket_id',
            'lobby_info',
        ).order_by("scheduled_time", "round_number", "match_number")
        matches = list(matches_qs)

        participant_ids = set()
        for match in matches:
            if match.participant1_id:
                participant_ids.add(match.participant1_id)
            if match.participant2_id:
                participant_ids.add(match.participant2_id)

        # ── Build group lookup (match → group name) ──
        group_lookup = {}
        if participant_ids:
            try:
                standings = GroupStanding.objects.filter(
                    group__tournament=tournament,
                ).filter(
                    Q(team_id__in=participant_ids) | Q(user_id__in=participant_ids)
                ).select_related('group').only('team_id', 'user_id', 'group__name')
                for standing in standings:
                    if standing.team_id:
                        group_lookup[standing.team_id] = standing.group.name
                    if standing.user_id:
                        group_lookup.setdefault(standing.user_id, standing.group.name)
            except Exception:
                pass

        # ── Batch-resolve team names & logos ──
        is_team = tournament.participation_type != 'solo'
        team_map = {}
        if is_team:
            if participant_ids:
                try:
                    from apps.organizations.models.team import Team as OrgTeam
                    teams = OrgTeam.objects.filter(
                        id__in=participant_ids
                    ).select_related('organization')
                    for t in teams:
                        logo_url = ''
                        try:
                            if t.logo:
                                logo_url = t.logo.url
                            elif t.organization and getattr(t.organization, 'enforce_brand', False) and getattr(t.organization, 'logo', None):
                                logo_url = t.organization.logo.url
                        except (ValueError, Exception):
                            pass
                        team_map[t.id] = {
                            'name': t.name,
                            'tag': t.tag or '',
                            'logo_url': logo_url,
                        }
                except Exception:
                    pass

        # ── Serialize matches by round ──
        # Pre-load bracket for round name resolution
        bracket_obj = None
        bracket_ids = {m.bracket_id for m in matches if m.bracket_id}
        if bracket_ids:
            try:
                bracket_obj = Bracket.objects.filter(id__in=bracket_ids).first()
            except Exception:
                pass

        # Canonical knockout labels: route ALL via match_classification so the
        # schedule, TOC matches, HUB schedule, and public detail Matches stay
        # in lockstep.
        from apps.tournaments.services.round_naming import knockout_round_label
        from apps.tournaments.services.match_classification import (
            compute_round_label as _canonical_round_label,
            classify_stage as _canonical_classify_stage,
            tournament_total_rounds as _canonical_total_rounds,
            is_pure_knockout as _is_pure_knockout,
        )
        fmt = (getattr(tournament, 'format', '') or '').lower()
        is_pure_knockout = _is_pure_knockout(fmt)
        bracket_total_rounds = _canonical_total_rounds(tournament, bracket=bracket_obj)

        # Canonical read model — stage/round_number sourced from BracketNode
        # when linked, so knockout semifinal/final matches never leak as
        # group_stage rows.
        from apps.tournaments.services.match_read_model import MatchReadModel
        schedule_read_model = MatchReadModel.for_tournament(tournament)
        schedule_view_by_id = {v['match_id']: v for v in schedule_read_model.list()}

        rounds = {}
        all_serialized = []
        for m in matches:
            canonical_view = schedule_view_by_id.get(m.id) or {}
            rn = canonical_view.get('round_number') or m.round_number or 0
            if rn not in rounds:
                rounds[rn] = []
            serialized = TOCBracketsService._serialize_match_schedule(
                m, team_map=team_map, is_team=is_team
            )
            # Overlay canonical values so schedule/TOC matches/HUB agree.
            serialized["round_number"] = rn
            if canonical_view.get('match_number') is not None:
                serialized["match_number"] = canonical_view['match_number']
            # Canonical participants — node-first. Preserve any team_map
            # display-name enrichment that already ran in _serialize_match_schedule
            # by only overriding when the canonical id differs from the raw id.
            if canonical_view:
                c_p1_id = canonical_view.get('participant1_id')
                c_p2_id = canonical_view.get('participant2_id')
                c_p1_name = canonical_view.get('participant1_name') or ''
                c_p2_name = canonical_view.get('participant2_name') or ''
                c_p1_logo = (
                    canonical_view.get('participant1_logo_url')
                    or canonical_view.get('participant1_avatar_url')
                    or ''
                )
                c_p2_logo = (
                    canonical_view.get('participant2_logo_url')
                    or canonical_view.get('participant2_avatar_url')
                    or ''
                )
                # Only overlay when canonical differs from raw — keeps team_map
                # enrichment (logos/display_name_override) intact.
                if (
                    c_p1_id != m.participant1_id or
                    TOCBracketsService._is_placeholder_name(serialized.get('participant1_name'))
                ):
                    serialized["participant1_id"] = c_p1_id
                    if c_p1_name:
                        serialized["participant1_name"] = c_p1_name
                    if c_p1_logo:
                        serialized["participant1_logo"] = c_p1_logo
                        serialized["participant1_logo_url"] = c_p1_logo
                    # Refresh logo for new id
                    if is_team and team_map and c_p1_id in team_map:
                        serialized["participant1_logo"] = team_map[c_p1_id]['logo_url'] or c_p1_logo
                        serialized["participant1_logo_url"] = team_map[c_p1_id]['logo_url'] or c_p1_logo
                        serialized["participant1_name"] = team_map[c_p1_id]['name']
                if (
                    c_p2_id != m.participant2_id or
                    TOCBracketsService._is_placeholder_name(serialized.get('participant2_name'))
                ):
                    serialized["participant2_id"] = c_p2_id
                    if c_p2_name:
                        serialized["participant2_name"] = c_p2_name
                    if c_p2_logo:
                        serialized["participant2_logo"] = c_p2_logo
                        serialized["participant2_logo_url"] = c_p2_logo
                    if is_team and team_map and c_p2_id in team_map:
                        serialized["participant2_logo"] = team_map[c_p2_id]['logo_url'] or c_p2_logo
                        serialized["participant2_logo_url"] = team_map[c_p2_id]['logo_url'] or c_p2_logo
                        serialized["participant2_name"] = team_map[c_p2_id]['name']
                if c_p1_logo and not serialized.get("participant1_logo"):
                    serialized["participant1_logo"] = c_p1_logo
                    serialized["participant1_logo_url"] = c_p1_logo
                if c_p2_logo and not serialized.get("participant2_logo"):
                    serialized["participant2_logo"] = c_p2_logo
                    serialized["participant2_logo_url"] = c_p2_logo
                if canonical_view.get('winner_id'):
                    serialized["winner_id"] = canonical_view['winner_id']
            lobby_gname = (getattr(m, 'lobby_info', None) or {}).get('group_name') or ''
            gname = lobby_gname or group_lookup.get(serialized.get('participant1_id')) or group_lookup.get(serialized.get('participant2_id')) or ""
            serialized["group_name"] = gname
            serialized["stage"] = canonical_view.get('stage') or _canonical_classify_stage(tournament, m)
            serialized["bracket_round_label"] = (
                canonical_view.get('round_label')
                or _canonical_round_label(
                    tournament, m, bracket=bracket_obj,
                    total_rounds=bracket_total_rounds,
                )
                or ''
            )
            serialized["bracket_node_id"] = canonical_view.get('bracket_node_id')
            serialized["source"] = canonical_view.get('source', 'match')
            rounds[rn].append(serialized)
            all_serialized.append(serialized)

        # ── Conflict detection ──
        conflicts = TOCBracketsService._detect_schedule_conflicts(matches)

        # ── Summary statistics ──
        total = len(matches)
        scheduled = sum(1 for m in matches if m.state in ("scheduled", "check_in", "ready"))
        live = sum(1 for m in matches if m.state == "live")
        completed = sum(1 for m in matches if m.state in ("completed", "forfeit"))
        pending = sum(1 for m in matches if m.state == "pending_result")
        disputed = sum(1 for m in matches if m.state == "disputed")

        # Estimated end time (latest scheduled + 1h buffer)
        scheduled_times = [m.scheduled_time for m in matches if m.scheduled_time]
        est_end = None
        if scheduled_times:
            from datetime import timedelta
            est_end = (max(scheduled_times) + timedelta(hours=1)).isoformat()

        # Per-day breakdown
        day_counts = {}
        for m in matches:
            if m.scheduled_time:
                day_key = m.scheduled_time.strftime("%Y-%m-%d")
                day_counts[day_key] = day_counts.get(day_key, 0) + 1

        # Context flags so the frontend can show smarter empty states
        has_bracket = Bracket.objects.filter(tournament=tournament).exists()
        has_groups = Group.objects.filter(tournament=tournament, is_deleted=False).exists()
        current_stage = None
        if hasattr(tournament, 'get_current_stage'):
            current_stage = tournament.get_current_stage()

        # Compute one canonical label per round so the frontend dropdown +
        # timeline header stay in lockstep with TOC matches/cards.
        def _round_label_for(rn: int, sample_matches) -> str:
            if not rn:
                return ""
            if is_pure_knockout:
                return knockout_round_label(rn, bracket_total_rounds) or f"Round {rn}"
            sample = sample_matches[0] if sample_matches else None
            if sample and getattr(sample, 'bracket_id', None) and bracket_obj is not None:
                try:
                    name = bracket_obj.get_round_name(rn) or ""
                    if name:
                        return name
                except Exception:
                    pass
            return f"Round {rn}"

        rounds_payload = []
        for rn, ms in sorted(rounds.items()):
            # Prefer the canonical label/stage already attached to the
            # serialized matches — falls back to _round_label_for only if the
            # bucket is empty (shouldn't happen, but safe).
            if ms:
                round_label = ms[0].get('bracket_round_label') or _round_label_for(rn, [])
                stage_value = ms[0].get('stage') or 'knockout'
            else:
                round_label = _round_label_for(rn, [])
                stage_value = 'knockout' if is_pure_knockout else (
                    'swiss' if fmt == 'swiss' else 'group_stage'
                )
            rounds_payload.append({
                "round": rn,
                "round_label": round_label,
                "stage": stage_value,
                "matches": ms,
            })

        phase_info = TOCBracketsService._schedule_phases(tournament, all_serialized, fmt)

        return {
            "total_matches": total,
            "matches": all_serialized,
            "rounds": rounds_payload,
            # Stage-aware view (group rounds and knockout rounds never share a bucket) plus the
            # knockout slots whose match does not exist yet, so later rounds can be planned.
            "phases": phase_info["phases"],
            "planned_slots": phase_info["planned_slots"],
            "third_place": phase_info.get("third_place"),
            "summary": {
                "total": total,
                "total_matches": total,
                "scheduled": scheduled,
                "live": live,
                "completed": completed,
                "pending": pending,
                "disputed": disputed,
                "estimated_end": est_end,
                "conflicts": len(conflicts),
                "per_day": [
                    {"date": d, "count": c}
                    for d, c in sorted(day_counts.items())
                ],
            },
            "conflicts": conflicts,
            "current_stage": current_stage,
            "context": {
                "has_bracket": has_bracket,
                "has_groups": has_groups,
            },
        }

    @staticmethod
    def _schedule_phases(tournament, rows, fmt) -> Dict[str, Any]:
        """Tag each schedule row with its stage phase and list the bracket slots still waiting
        for a match. Knockout phases follow the bracket (Playoff Round, Quarter-finals...)."""
        from apps.tournaments.services import bracket_view_model, knockout_plan

        try:
            vm = bracket_view_model.build(tournament)
        except Exception:
            logger.exception("schedule phases: bracket model failed for tournament %s", tournament.pk)
            vm = None
        plan = knockout_plan.planned_times(tournament)

        def side(slot):
            if slot.get('name'):
                return f"{slot['name']} ({slot['seed']})" if slot.get('seed') else slot['name']
            return slot.get('tbd') or 'To be decided'

        ko_by_match, slots, order = {}, [], {}
        for rnd in (vm or {}).get('rounds') or []:
            key = f"ko:{rnd['n']}"
            order[key] = (2, 0, rnd['n'], 0, rnd['name'])
            for it in rnd['items']:
                if it.get('kind') != 'match':
                    continue
                if it.get('mid'):
                    ko_by_match[it['mid']] = (key, rnd['name'], it.get('code') or '', it)
                    continue
                node_id = int(str(it['id']).lstrip('n'))
                when = plan.get(node_id)
                slots.append({
                    "node_id": node_id, "code": it.get('code') or '', "phase_key": key,
                    "phase_label": rnd['name'], "side_a": side(it['a']), "side_b": side(it['b']),
                    "planned_time": when.isoformat() if when else None,
                })

        group_word = {'swiss': 'Swiss', 'round_robin': 'League', 'battle_royale': 'Lobbies'}.get(fmt, 'Group stage')
        for row in rows:
            rn = row.get('round_number') or 0
            hit = ko_by_match.get(row.get('id'))
            if hit:
                # Display names with seeds ("Name (A1)"), as the bracket shows them.
                row.update(phase_key=hit[0], phase_label=hit[1], code=hit[2], stage='knockout',
                           side_a=side(hit[3]['a']), side_b=side(hit[3]['b']))
            elif row.get('stage') == 'knockout':
                label = row.get('bracket_round_label') or f"Round {rn}"
                key = f"ko:{label}"  # double elimination numbers upper and lower rounds from 1
                # Upper before lower bracket in each round; the grand final (and reset) after both.
                low = label.lower()
                order.setdefault(key, (2, 1 if 'grand final' in low else 0, rn, 1 if low.startswith('lb') or 'lower' in low else 0, label))
                row.update(phase_key=key, phase_label=label, code='')
            else:
                key = f"grp:{rn}"
                order.setdefault(key, (0, 0, rn, 0, ''))
                row.update(phase_key=key, phase_label=f"{group_word} · Round {rn}" if rn else group_word, code='')

        done_states = {'completed', 'forfeit', 'cancelled'}
        phases, current_found = [], False
        for key in sorted(order, key=lambda k: order[k]):
            ms = [r for r in rows if r.get('phase_key') == key]
            sl = [x for x in slots if x['phase_key'] == key]
            if not ms and not sl:
                continue
            done = sum(1 for r in ms if r.get('state') in done_states)
            live = sum(1 for r in ms if r.get('state') == 'live')
            finished = not sl and done == len(ms)
            status = 'done' if finished else 'live' if live else ('upcoming' if current_found else 'current')
            current_found = current_found or not finished
            label = ms[0]['phase_label'] if ms else sl[0]['phase_label']
            phases.append({
                "key": key, "label": label, "stage": 'knockout' if key.startswith('ko:') else 'group_stage',
                "status": status, "total": len(ms) + len(sl), "matches": len(ms), "done": done, "live": live,
                "timed": sum(1 for r in ms if r.get('scheduled_time')) + sum(1 for x in sl if x['planned_time']),
                "waiting": len(sl),
            })
        third = None
        if vm is not None:
            t_item = vm.get('third')
            planned = knockout_plan.planned_third(tournament)
            third = {
                "enabled": t_item is not None,
                "match_id": (t_item or {}).get('mid'),
                "side_a": side((t_item or {}).get('a') or {}) if t_item else 'Loser of SF1',
                "side_b": side((t_item or {}).get('b') or {}) if t_item else 'Loser of SF2',
                "planned_time": planned.isoformat() if planned else None,
            }
        return {"phases": phases, "planned_slots": slots, "third_place": third}

    @staticmethod
    def _validate_planned_slots(tournament, slot_changes, match_changes=None):
        """Planned knockout kick-offs must follow the round order: after every earlier round ends
        and before any later round starts (60 minutes assumed for a slot with no match yet)."""
        from datetime import timedelta
        from apps.tournaments.models.bracket import BracketNode
        from apps.tournaments.services import knockout_plan

        if not slot_changes:
            return
        now = timezone.now()
        if any(when is not None and when < now for when in slot_changes.values()):
            raise ValueError("Pick a kick-off time in the future.")
        plan = {**knockout_plan.planned_times(tournament), **slot_changes}
        rounds = dict(BracketNode.objects.filter(id__in=list(plan), bracket__tournament=tournament)
                      .values_list('id', 'round_number'))
        if set(slot_changes) - set(rounds):
            raise ValueError("That bracket slot was not found.")
        entries = []
        for match in Match.objects.filter(tournament=tournament, is_deleted=False).exclude(state=Match.CANCELLED):
            start = (match_changes or {}).get(match.id, match.scheduled_time)
            if start:
                key = (2, match.round_number or 0) if match.bracket_id else (0, match.round_number or 0)
                entries.append((key, start, start + timedelta(minutes=TOCBracketsService._schedule_duration(match)), None))
        for node_id, when in plan.items():
            if when is not None and node_id in rounds:
                entries.append(((2, rounds[node_id]), when, when + timedelta(minutes=60), node_id))
        for node_id in slot_changes:
            mine = next((e for e in entries if e[3] == node_id), None)
            if mine is None:
                continue
            for other in entries:
                if other is mine:
                    continue
                if (other[0] < mine[0] and other[2] > mine[1]) or (other[0] > mine[0] and other[1] < mine[2]):
                    raise ValueError("This time conflicts with the order of the tournament rounds: "
                                     "each round must start after the previous round ends.")

    @staticmethod
    @transaction.atomic
    def plan_slot(tournament, data: Dict, user) -> Dict[str, Any]:
        """Set (or clear) the planned kick-off of one knockout slot. A slot whose match already
        exists is scheduled directly."""
        from django.utils.dateparse import parse_datetime
        from apps.tournaments.models.bracket import BracketNode
        from apps.tournaments.services import knockout_plan

        tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
        try:
            node = BracketNode.objects.get(id=int(data.get("node_id")), bracket__tournament=tournament)
        except (BracketNode.DoesNotExist, TypeError, ValueError):
            raise ValueError("That bracket slot was not found.")
        raw = data.get("scheduled_time")
        if node.match_id:
            if not raw:
                raise ValueError("scheduled_time is required.")
            return TOCBracketsService.manual_schedule_match(tournament, node.match_id, {"scheduled_time": raw}, user)
        when = None
        if raw:
            when = parse_datetime(str(raw))
            if when is None:
                raise ValueError("Invalid datetime format.")
            if timezone.is_naive(when):
                when = timezone.make_aware(when)
        TOCBracketsService._validate_planned_slots(tournament, {node.id: when})
        knockout_plan.save_planned(tournament, {node.id: when})
        return {"node_id": node.id, "planned_time": when.isoformat() if when else None,
                "message": "Planned kick-off saved." if when else "Planned kick-off cleared."}

    @staticmethod
    @transaction.atomic
    def plan_fixture(tournament, data: Dict, user) -> Dict[str, Any]:
        """Save the whole knockout fixture in one go, as the organizer laid it out in the planner.

        ``items``: [{"node_id": 73 | "third", "scheduled_time": "2026-12-25T21:00" or null}].
        Naive times are read in the tournament's time zone. Matches that already exist and have not
        started get the time directly; waiting slots keep it as a planned kick-off. ``third_place``
        (bool, optional) switches the third-place match on or off before its match exists.
        """
        from datetime import timedelta
        from zoneinfo import ZoneInfo
        from django.utils.dateparse import parse_datetime
        from apps.tournaments.models.bracket import Bracket, BracketNode
        from apps.tournaments.services import knockout_plan

        tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
        if tournament.status in {Tournament.COMPLETED, Tournament.ARCHIVED, Tournament.CANCELLED}:
            raise ValueError("Scheduling is closed for this tournament.")
        zone = ZoneInfo(tournament.timezone_name or "Asia/Dhaka")
        bracket = Bracket.objects.filter(tournament=tournament).first()  # None while only group matches exist

        def when_of(raw):
            if raw in (None, ""):
                return None
            when = parse_datetime(str(raw))
            if when is None:
                raise ValueError("Invalid date or time.")
            return when.replace(tzinfo=zone) if timezone.is_naive(when) else when

        # Third-place switch (only before its match exists).
        third_node = BracketNode.objects.filter(bracket=bracket, bracket_type=BracketNode.THIRD_PLACE).first() if bracket else None
        if "third_place" in data and bracket is not None:
            want = bool(data.get("third_place"))
            from apps.tournaments.services.bracket_service import BracketService
            have = BracketService._bronze_match_enabled(tournament, bracket)
            if want != have:
                if third_node is not None:
                    raise ValueError("The third-place match already exists and cannot be switched off here.")
                config = dict(tournament.config or {})
                settings_ = dict(config.get("bracket_settings") or {})
                settings_["third_place_match_enabled"] = want
                settings_["bronze_match_enabled"] = want
                config["bracket_settings"] = settings_
                for key in ("third_place_match_enabled", "bronze_match_enabled"):
                    config.pop(key, None)
                knockout = dict(config.get("knockout_config") or {})
                for key in ("third_place_match_enabled", "bronze_match_enabled"):
                    knockout.pop(key, None)
                config["knockout_config"] = knockout
                tournament.config = config
                tournament.save(update_fields=["config"])
                structure = dict(bracket.bracket_structure or {})
                structure["third_place_match_enabled"] = want
                structure["bronze_match_enabled"] = want
                bracket.bracket_structure = structure
                bracket.save(update_fields=["bracket_structure"])
                if want:
                    BracketService._ensure_bronze_match_if_enabled(bracket)  # Semi-finals may be done already
                    third_node = BracketNode.objects.filter(bracket=bracket, bracket_type=BracketNode.THIRD_PLACE).first()

        nodes = {n.id: n for n in BracketNode.objects.filter(bracket=bracket).select_related("match")} if bracket else {}
        open_states = {Match.SCHEDULED, Match.CHECK_IN, Match.READY}
        match_changes, slot_changes, third_change, skipped = {}, {}, "unset", []
        node_by_match = {n.match_id: n.id for n in nodes.values() if n.match_id}
        for row in data.get("items") or []:
            key = row.get("node_id")
            when = when_of(row.get("scheduled_time"))
            if key in (None, "") and row.get("match_id") is not None:
                try:
                    mid = int(row["match_id"])
                except (TypeError, ValueError):
                    raise ValueError("That match was not found.")
                if mid not in node_by_match:
                    # Group, league or Swiss match: no bracket slot, schedule it directly.
                    match = Match.objects.filter(id=mid, tournament=tournament, is_deleted=False).first()
                    if match is None:
                        raise ValueError("That match was not found.")
                    if match.state in open_states:
                        if when is None:
                            raise ValueError("A match that already exists needs a time; it cannot be cleared here.")
                        if match.scheduled_time != when:
                            match_changes[match.id] = when
                    elif when is not None and match.scheduled_time != when:
                        skipped.append(f"m{match.id}")
                    continue
                key = node_by_match[mid]
            if key == knockout_plan.THIRD:
                if bracket is None:
                    raise ValueError("Generate the knockout bracket first.")
                if third_node is not None and third_node.match_id:
                    key = third_node.id
                else:
                    third_change = when
                    continue
            try:
                node = nodes[int(key)]
            except (KeyError, TypeError, ValueError):
                raise ValueError("That bracket slot was not found.")
            match = node.match
            if match is None:
                slot_changes[node.id] = when
            elif match.state in open_states:
                if when is None:
                    raise ValueError("A match that already exists needs a time; it cannot be cleared here.")
                if match.scheduled_time != when:
                    match_changes[match.id] = when
            elif when is not None and match.scheduled_time != when:
                skipped.append(node.id)  # already started or played: its time is history

        now = timezone.now()
        if any(w is not None and w < now for w in [*match_changes.values(), *slot_changes.values()]
               + ([third_change] if third_change not in ("unset", None) else [])):
            raise ValueError("Pick kick-off times in the future.")
        if match_changes:
            TOCBracketsService._validate_schedule_edits(tournament, match_changes)
        TOCBracketsService._validate_planned_slots(tournament, slot_changes, match_changes)
        if third_change not in ("unset", None):
            # After every Semi-final (60 minutes assumed for one without a match yet).
            final_round = max((n.round_number for n in nodes.values() if n.bracket_type == BracketNode.MAIN), default=0)
            plan = {**knockout_plan.planned_times(tournament), **slot_changes}
            for n in nodes.values():
                if n.bracket_type != BracketNode.MAIN or n.round_number != final_round - 1 or n.is_bye:
                    continue
                start = (match_changes.get(n.match_id) or n.match.scheduled_time) if n.match else plan.get(n.id)
                if start and third_change < start + timedelta(minutes=60):
                    raise ValueError("The third-place match must start after the Semi-finals end.")

        for match in Match.objects.select_for_update().filter(id__in=list(match_changes), tournament=tournament):
            match.scheduled_time = match_changes[match.id]
            match.lobby_info, _ = hydrate_match_lobby_info(match, create_if_missing=True, reset_reminder_marks=True)
            match.save(update_fields=["scheduled_time", "lobby_info"])
        plan_changes = dict(slot_changes)
        if third_change != "unset":
            plan_changes[knockout_plan.THIRD] = third_change
        if plan_changes:
            knockout_plan.save_planned(tournament, plan_changes)
        notify = bool(match_changes and data.get("notify_participants", True))
        if notify:
            TOCBracketsService._fire_schedule_generated_event(
                tournament, scheduled_count=len(match_changes), round_count=1,
                force_email=False, reason="fixture_plan",
            )
        saved = len(match_changes) + len([w for w in plan_changes.values() if w is not None])
        return {
            "matches_scheduled": len(match_changes), "slots_planned": len(plan_changes),
            "skipped_started": skipped, "notified_participants": notify,
            "message": f"Fixture saved: {saved} kick-off{'s' if saved != 1 else ''} set."
                       + (f" {len(skipped)} started match{'es' if len(skipped) != 1 else ''} kept {'their' if len(skipped) != 1 else 'its'} time." if skipped else ""),
        }

    @staticmethod
    @transaction.atomic
    def plan_round(tournament, data: Dict, user) -> Dict[str, Any]:
        """Give one round a timetable: first kick-off, minutes between kick-offs and how many play at
        once. Touches only that round's matches that have not started, plus its waiting slots."""
        import re
        from datetime import timedelta
        from django.utils.dateparse import parse_datetime
        from apps.tournaments.services import knockout_plan

        tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
        key = str(data.get("phase_key") or "")
        start = parse_datetime(str(data.get("start_time") or ""))
        if not key or start is None:
            raise ValueError("Choose a round and a first kick-off time.")
        if timezone.is_naive(start):
            from zoneinfo import ZoneInfo
            start = start.replace(tzinfo=ZoneInfo(tournament.timezone_name or "Asia/Dhaka"))
        try:
            gap = int(data.get("gap_minutes") or 30)
            together = max(1, int(data.get("concurrent") or 1))
        except (TypeError, ValueError):
            raise ValueError("Minutes between kick-offs must be a number.")
        if not 5 <= gap <= 24 * 60:
            raise ValueError("Minutes between kick-offs must be between 5 and 1440.")

        sched = TOCBracketsService.get_schedule(tournament)
        open_states = {Match.SCHEDULED, Match.CHECK_IN, Match.READY}
        rows = [m for m in sched["matches"] if m.get("phase_key") == key and m.get("state") in open_states]
        slots = [x for x in sched["planned_slots"] if x["phase_key"] == key]

        def natural(code, fallback):
            num = re.search(r"(\d+)$", code or "")
            return (int(num.group(1)) if num else fallback)
        items = sorted(
            [("match", r["id"], natural(r.get("code"), r.get("match_number") or 0)) for r in rows]
            + [("slot", x["node_id"], natural(x["code"], 0)) for x in slots],
            key=lambda t: (t[2], t[1]),
        )
        if not items:
            raise ValueError("Nothing in this round is waiting for a time.")
        match_changes, slot_changes = {}, {}
        for i, (kind, ident, _) in enumerate(items):
            when = start + timedelta(minutes=gap * (i // together))
            (match_changes if kind == "match" else slot_changes)[ident] = when
        if match_changes:
            TOCBracketsService._validate_schedule_edits(tournament, match_changes)
        TOCBracketsService._validate_planned_slots(tournament, slot_changes, match_changes)

        for match in Match.objects.select_for_update().filter(id__in=list(match_changes), tournament=tournament):
            match.scheduled_time = match_changes[match.id]
            match.lobby_info, _ = hydrate_match_lobby_info(match, create_if_missing=True, reset_reminder_marks=True)
            match.save(update_fields=["scheduled_time", "lobby_info"])
        if slot_changes:
            knockout_plan.save_planned(tournament, slot_changes)
        notify = bool(match_changes and data.get("notify_participants", True))
        if notify:
            TOCBracketsService._fire_schedule_generated_event(
                tournament, scheduled_count=len(match_changes), round_count=1,
                force_email=False, reason="round_plan",
            )
        return {
            "phase_key": key, "matches_scheduled": len(match_changes), "slots_planned": len(slot_changes),
            "first_kickoff": start.isoformat(), "notified_participants": notify,
            "message": f"{len(match_changes) + len(slot_changes)} kick-offs set for this round.",
        }

    @staticmethod
    @transaction.atomic
    def auto_schedule(tournament, data: Dict, user) -> Dict[str, Any]:
        """Plan or publish the same conflict-checked set of assignments."""
        from collections import Counter, defaultdict
        from datetime import datetime, timedelta
        from hashlib import sha256
        import json
        from zoneinfo import ZoneInfo
        from django.utils.dateparse import parse_datetime

        tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
        if tournament.status in {Tournament.COMPLETED, Tournament.ARCHIVED, Tournament.CANCELLED}:
            raise ValueError("Scheduling is closed for this tournament.")
        local_zone = ZoneInfo(tournament.timezone_name or "Asia/Dhaka")
        now = timezone.localtime(timezone.now(), local_zone)
        start = data.get("start_time")
        def local_start(value):
            result = parse_datetime(value) if isinstance(value, str) else value
            return result.replace(tzinfo=local_zone) if result and timezone.is_naive(result) else result

        current = local_start(start) if start else now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        if current is None:
            raise ValueError("Enter a valid schedule start time.")
        if timezone.is_naive(current):
            current = timezone.make_aware(current, local_zone)
        current = current.astimezone(local_zone)
        duration_minutes = data.get("match_duration_minutes", 60)
        duration = timedelta(minutes=duration_minutes)
        slot_step = duration + timedelta(minutes=data.get("break_minutes", 15))
        round_break = timedelta(minutes=data.get("round_break_minutes", 30))
        count_limit = data.get("matches_per_day") or 10000
        concurrent = max(1, data.get("max_concurrent", 1))
        matchdays = set(data.get("matchdays") or range(7))
        opens, closes = data.get("daily_start"), data.get("daily_end")
        if bool(opens) != bool(closes):
            raise ValueError("Provide both a daily start time and daily end time.")
        if opens and closes == opens:
            raise ValueError("Choose a daily window whose end time differs from its start time.")
        spans_midnight = bool(opens and closes < opens)
        if opens:
            window_end_date = now.date() + timedelta(days=1) if spans_midnight else now.date()
            if datetime.combine(window_end_date, closes) - datetime.combine(now.date(), opens) < duration:
                raise ValueError("The daily time window is shorter than one match.")

        def session_day_for(dt):
            local_dt = dt.astimezone(local_zone)
            d = local_dt.date()
            if spans_midnight and local_dt.time() < closes:
                return d - timedelta(days=1)
            return d

        def resolve_window(dt):
            d = dt.date()
            if not opens:
                return d, None, None
            if spans_midnight and dt.time() < closes:
                prev_day = d - timedelta(days=1)
                w_start = datetime.combine(prev_day, opens, local_zone)
                w_end = datetime.combine(d, closes, local_zone)
                if prev_day.weekday() in matchdays and day_counts[prev_day] < count_limit and dt + duration <= w_end:
                    return prev_day, w_start, w_end
            w_start = datetime.combine(d, opens, local_zone)
            w_end = datetime.combine(d + (timedelta(days=1) if spans_midnight else timedelta(0)), closes, local_zone)
            return d, w_start, w_end

        busy_until = defaultdict(list)
        for block in data.get("unavailable", []):
            blocked_start = local_start(block["starts_at"])
            blocked_end = local_start(block["ends_at"])
            if not blocked_start or not blocked_end or blocked_end <= blocked_start:
                raise ValueError("Participant availability must have a valid time range.")
            busy_until[block["participant_id"]].append((blocked_start, blocked_end))

        matches = list(Match.objects.select_for_update().filter(
            tournament=tournament, is_deleted=False,
        ).order_by("round_number", "match_number", "id"))
        round_filter = data.get("round_number")
        def stage_order(match):
            if match.bracket_id:
                stage_rank = 2
            elif (match.lobby_info or {}).get("stage_key") == "play_in_stage" or (match.lobby_info or {}).get("stage_role") == "play_in":
                stage_rank = 1
            else:
                stage_rank = 0
            return (stage_rank, match.round_number or 0)

        candidates = defaultdict(list)
        fixed = []
        for match in matches:
            can_edit = match.state == Match.SCHEDULED or (
                data.get("reschedule_existing") and match.state in {Match.CHECK_IN, Match.READY}
            )
            if (can_edit and match.participant1_id and match.participant2_id
                    and (round_filter is None or match.round_number == round_filter)
                    and (not match.scheduled_time or data.get("reschedule_existing"))):
                candidates[stage_order(match)].append(match)
            elif match.scheduled_time and match.state != Match.CANCELLED:
                fixed.append(match)

        plan = []
        round_starts = {}
        day_counts = Counter(session_day_for(match.scheduled_time) for match in fixed)
        for match in fixed:
            end = match.scheduled_time + timedelta(minutes=TOCBracketsService._schedule_duration(match))
            for participant in (match.participant1_id, match.participant2_id):
                if participant:
                    busy_until[participant].append((match.scheduled_time, end))

        for key in sorted(candidates):
            earliest = max(
                (m.scheduled_time + timedelta(minutes=TOCBracketsService._schedule_duration(m))
                 for m in fixed if stage_order(m) < key),
                default=current,
            )
            current = max(current, earliest)
            deadline = min((m.scheduled_time for m in fixed if stage_order(m) > key), default=None)
            pending = candidates[key][:]
            while pending:
                if (current - now).days > 366:
                    raise ValueError("The selected windows offer no available slots in the next year.")
                session_day, win_start, win_end = resolve_window(current)
                if session_day.weekday() not in matchdays or day_counts[session_day] >= count_limit:
                    current = datetime.combine(session_day + timedelta(days=1), opens or datetime.min.time(), local_zone)
                    continue
                if opens:
                    current = max(current, win_start)
                    if current + duration > win_end:
                        current = datetime.combine(session_day + timedelta(days=1), opens, local_zone)
                        continue
                end = current + duration
                if deadline and end > deadline:
                    raise ValueError("The proposed schedule would overlap a later round. Move that round or select it for rescheduling.")
                overlapping_fixed = sum(
                    m.scheduled_time < end
                    and m.scheduled_time + timedelta(minutes=TOCBracketsService._schedule_duration(m)) > current
                    for m in fixed
                )
                capacity = min(concurrent - overlapping_fixed, count_limit - day_counts[session_day])
                selected = []
                for match in pending:
                    if capacity <= 0:
                        break
                    sides = {match.participant1_id, match.participant2_id}
                    if any(current < stop and end > start for side in sides for start, stop in busy_until[side]):
                        continue
                    selected.append(match)
                    capacity -= 1
                    for side in sides:
                        busy_until[side].append((current, end))
                    plan.append((match, current))
                    day_counts[session_day] += 1
                    round_starts.setdefault(key[1], current.isoformat())
                for match in selected:
                    pending.remove(match)
                current += slot_step
            current += round_break

        plan = [
            (match, start) for match, start in plan
            if match.scheduled_time != start or TOCBracketsService._schedule_duration(match) != duration_minutes
        ]
        result_rows = [
            {"match_id": match.id, "round_number": match.round_number,
             "participant1": match.participant1_name, "participant2": match.participant2_name,
             "scheduled_time": start.isoformat()}
            for match, start in plan
        ]
        plan_id = sha256(json.dumps(result_rows, sort_keys=True).encode()).hexdigest()
        if data.get("plan_id") and data["plan_id"] != plan_id:
            raise ValueError("The schedule changed. Preview the latest assignments before publishing.")
        preview = data.get("preview", False)
        if not preview:
            for match, start in plan:
                match.scheduled_time = start
                match.lobby_info = {**(match.lobby_info or {}), "schedule_duration_minutes": duration_minutes}
                match.lobby_info, _ = hydrate_match_lobby_info(match, create_if_missing=True, reset_reminder_marks=True)
                match.save(update_fields=["scheduled_time", "lobby_info"])
        notify = bool(plan and not preview and data.get("notify_participants", True))
        if notify:
            TOCBracketsService._fire_schedule_generated_event(
                tournament, scheduled_count=len(plan), round_count=len(round_starts),
                force_email=data.get("force_email", True), reason="auto_schedule",
            )
        return {
            "scheduled": len(plan), "preview": preview, "plan_id": plan_id, "matches": result_rows,
            "round_starts": round_starts, "start_time": plan[0][1].isoformat() if plan else None,
            "estimated_end": (plan[-1][1] + duration).isoformat() if plan else None,
            "notified_participants": notify,
            "message": f"{len(plan)} matches {'ready to schedule' if preview else 'scheduled'}.",
        }

    @staticmethod
    def _schedule_duration(match) -> int:
        value = (match.lobby_info or {}).get("schedule_duration_minutes", 60)
        return value if isinstance(value, int) and value > 0 else 60

    @staticmethod
    def send_match_reminders(tournament, data: Dict, user) -> Dict[str, Any]:
        """Send reminders for upcoming scheduled matches."""
        from datetime import timedelta

        minutes_ahead = int(data.get("minutes_ahead", 30))
        if minutes_ahead < 1 or minutes_ahead > 240:
            raise ValueError("minutes_ahead must be between 1 and 240.")

        include_live = bool(data.get("include_live", False))
        force_email = bool(data.get("force_email", True))

        now = timezone.now()
        window_end = now + timedelta(minutes=minutes_ahead)

        states = [Match.SCHEDULED, Match.CHECK_IN, Match.READY]
        if include_live:
            states.append(Match.LIVE)

        upcoming_matches = Match.objects.filter(
            tournament=tournament,
            is_deleted=False,
            scheduled_time__isnull=False,
            scheduled_time__gte=now,
            scheduled_time__lte=window_end,
            state__in=states,
        ).order_by("scheduled_time", "round_number", "match_number")

        from apps.tournaments.api.toc.notifications_service import TOCNotificationsService

        reminders_sent = 0
        recipients_notified = 0

        for match in upcoming_matches:
            target_user_ids = TOCBracketsService._match_participant_user_ids(tournament, match)
            if not target_user_ids:
                continue

            try:
                scheduled_display = timezone.localtime(match.scheduled_time).strftime("%b %d, %Y %I:%M %p")
            except Exception:
                scheduled_display = str(match.scheduled_time)

            TOCNotificationsService.fire_auto_event(
                tournament,
                "match_ready",
                {
                    "target_user_ids": target_user_ids,
                    "participant1": match.participant1_name or "Participant 1",
                    "participant2": match.participant2_name or "Participant 2",
                    "round_number": match.round_number or 0,
                    "match_number": match.match_number or 0,
                    "scheduled_time": scheduled_display,
                    "minutes_until": minutes_ahead,
                    "force_email": force_email,
                    "dedupe": False,
                    "url": f"/tournaments/{tournament.slug}/hub/",
                },
            )
            reminders_sent += 1
            recipients_notified += len(target_user_ids)

        return {
            "reminders_sent": reminders_sent,
            "recipients_notified": recipients_notified,
            "minutes_ahead": minutes_ahead,
            "message": (
                f"Sent reminders for {reminders_sent} upcoming match(es)."
                if reminders_sent
                else "No upcoming matches found in the selected window."
            ),
        }

    @staticmethod
    @transaction.atomic
    def manual_schedule_match(tournament, match_id: int, data: Dict, user) -> Dict[str, Any]:
        """
        Manually schedule a single match — sets time + optional check-in deadline.
        Sprint 27: Distinct from reschedule (no state restriction for unscheduled matches).
        """
        from datetime import timedelta
        from django.utils.dateparse import parse_datetime

        try:
            Tournament.objects.select_for_update().get(pk=tournament.pk)
            match = Match.objects.select_for_update().get(id=match_id, tournament=tournament, is_deleted=False)
        except Match.DoesNotExist:
            raise ValueError("Match not found.")

        new_time_str = data.get("scheduled_time")
        if not new_time_str:
            raise ValueError("scheduled_time is required.")

        new_time = parse_datetime(new_time_str)
        if not new_time:
            raise ValueError("Invalid datetime format.")

        if timezone.is_naive(new_time):
            from django.utils.timezone import make_aware
            new_time = make_aware(new_time)

        TOCBracketsService._validate_schedule_edits(tournament, {match.id: new_time})
        match.scheduled_time = new_time

        # Optionally set check-in deadline (e.g., 15 min before)
        check_in_minutes = data.get("check_in_minutes")
        if check_in_minutes and int(check_in_minutes) > 0:
            match.check_in_deadline = new_time - timedelta(minutes=int(check_in_minutes))

        lobby_info, lobby_changed = hydrate_match_lobby_info(
            match,
            create_if_missing=True,
            reset_reminder_marks=True,
        )

        update_fields = ["scheduled_time", "check_in_deadline"]
        if lobby_changed:
            match.lobby_info = lobby_info
            update_fields.append("lobby_info")

        match.save(update_fields=update_fields)

        TOCBracketsService._fire_schedule_generated_event(
            tournament,
            scheduled_count=1,
            round_count=1,
            force_email=False,
            target_user_ids=TOCBracketsService._match_participant_user_ids(tournament, match),
            reason="manual_schedule",
        )

        return {
            "match_id": match.id,
            "scheduled_time": new_time.isoformat(),
            "check_in_deadline": match.check_in_deadline.isoformat() if match.check_in_deadline else None,
            "message": f"Match #{match.match_number} (R{match.round_number}) scheduled.",
        }

    @staticmethod
    @transaction.atomic
    def bulk_shift(tournament, data: Dict, user) -> Dict[str, Any]:
        """Validate the new timetable, then shift eligible matches together."""
        from datetime import timedelta

        minutes = int(data.get("shift_minutes", 0))
        if not minutes:
            raise ValueError("shift_minutes must be non-zero.")
        rounds = {}
        if data.get("round_number") is not None:
            rounds["round_number"] = data["round_number"]
        count = TOCBracketsService._shift_schedule(
            tournament, timedelta(minutes=minutes), rounds, "bulk_shift", data.get("operation_id"), user,
        )
        return {"shifted": count, "delta_minutes": minutes}

    @staticmethod
    @transaction.atomic
    def add_break(tournament, data: Dict, user) -> Dict[str, Any]:
        """Shift untouched matches after the selected round."""
        from datetime import timedelta

        after_round = int(data.get("after_round", 1))
        minutes = int(data.get("break_minutes", 15))
        count = TOCBracketsService._shift_schedule(
            tournament, timedelta(minutes=minutes), {"round_number__gt": after_round}, "add_break", data.get("operation_id"), user,
        )
        return {
            "label": data.get("label", "Break"), "after_round": after_round,
            "break_minutes": minutes, "matches_shifted": count,
        }

    @staticmethod
    def _shift_schedule(tournament, delta, rounds, reason, operation_id, user):
        tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
        config = tournament.config or {}
        recent = config.get("recent_schedule_changes", [])
        actor_id = getattr(user, "id", None)
        for operation in recent:
            if operation_id and operation["id"] == operation_id:
                if (operation["actor_id"] != actor_id or operation["reason"] != reason
                        or operation.get("rounds") != rounds or operation["minutes"] != delta.total_seconds() / 60):
                    raise ValueError("This schedule operation ID is already in use.")
                return operation["count"]
        matches = list(Match.objects.select_for_update().filter(
            tournament=tournament, is_deleted=False, scheduled_time__isnull=False,
            state__in=[Match.SCHEDULED, Match.CHECK_IN, Match.READY],
            **rounds,
        ))
        changes = {match.id: match.scheduled_time + delta for match in matches}
        TOCBracketsService._validate_schedule_edits(tournament, changes)
        for match in matches:
            match.scheduled_time = changes[match.id]
            if match.check_in_deadline:
                match.check_in_deadline += delta
            match.lobby_info, _ = hydrate_match_lobby_info(match, reset_reminder_marks=True)
            match.save(update_fields=["scheduled_time", "check_in_deadline", "lobby_info"])
        if operation_id:
            tournament.config = {**config, "recent_schedule_changes": [
                *recent[-31:], {"id": operation_id, "actor_id": actor_id, "reason": reason,
                                "at": timezone.now().isoformat(), "count": len(matches),
                                "match_ids": [match.id for match in matches],
                                "minutes": delta.total_seconds() / 60, "rounds": rounds},
            ]}
            tournament.save(update_fields=["config"])
        if matches:
            TOCBracketsService._fire_schedule_generated_event(
                tournament, scheduled_count=len(matches), round_count=len({m.round_number for m in matches}),
                force_email=False, reason=reason,
            )
        return len(matches)

    @staticmethod
    def _validate_schedule_edits(tournament, changes):
        from datetime import timedelta

        if not changes:
            return
        if tournament.status in {Tournament.COMPLETED, Tournament.ARCHIVED, Tournament.CANCELLED}:
            raise ValueError("Scheduling is closed for this tournament.")
        rows = list(Match.objects.filter(tournament=tournament, is_deleted=False).exclude(state=Match.CANCELLED))
        for match in rows:
            if match.id in changes:
                if match.state not in {Match.SCHEDULED, Match.CHECK_IN, Match.READY}:
                    raise ValueError("Only matches that have yet to start can be scheduled.")
                match.scheduled_time = changes[match.id]
        for conflict in TOCBracketsService._detect_schedule_conflicts(rows):
            if conflict["match_a"] in changes or conflict["match_b"] in changes:
                raise ValueError("This time overlaps another fixture for the same participant.")
        for match in rows:
            if match.id not in changes:
                continue
            def _match_stage_key(row):
                if row.bracket_id:
                    return (2, row.round_number or 0)
                if (row.lobby_info or {}).get("stage_key") == "play_in_stage" or (row.lobby_info or {}).get("stage_role") == "play_in":
                    return (1, row.round_number or 0)
                return (0, row.round_number or 0)
            key = _match_stage_key(match)
            start = match.scheduled_time
            end = start + timedelta(minutes=TOCBracketsService._schedule_duration(match))
            for other in rows:
                if not other.scheduled_time:
                    continue
                other_key = _match_stage_key(other)
                other_end = other.scheduled_time + timedelta(minutes=TOCBracketsService._schedule_duration(other))
                if (other_key < key and other_end > start) or (other_key > key and other.scheduled_time < end):
                    raise ValueError("This time conflicts with the order of the tournament rounds.")

    # ── Per-match reschedule ──────────────────────────────────

    @staticmethod
    @transaction.atomic
    def reschedule_match(tournament, match_id: int, data: Dict, user) -> Dict[str, Any]:
        """Reschedule a single match to a new time. Sprint 27."""
        from django.utils.dateparse import parse_datetime

        try:
            Tournament.objects.select_for_update().get(pk=tournament.pk)
            match = Match.objects.select_for_update().get(id=match_id, tournament=tournament, is_deleted=False)
        except Match.DoesNotExist:
            raise ValueError("Match not found.")

        if match.state in ("completed", "forfeit", "cancelled"):
            raise ValueError(f"Cannot reschedule a match in '{match.state}' state.")

        new_time_str = data.get("scheduled_time")
        if not new_time_str:
            raise ValueError("scheduled_time is required.")

        new_time = parse_datetime(new_time_str)
        if not new_time:
            raise ValueError("Invalid datetime format.")

        if timezone.is_naive(new_time):
            from django.utils.timezone import make_aware
            new_time = make_aware(new_time)

        old_time = match.scheduled_time
        TOCBracketsService._validate_schedule_edits(tournament, {match.id: new_time})
        match.scheduled_time = new_time
        lobby_info, lobby_changed = hydrate_match_lobby_info(
            match,
            create_if_missing=True,
            reset_reminder_marks=True,
        )

        update_fields = ["scheduled_time"]
        if lobby_changed:
            match.lobby_info = lobby_info
            update_fields.append("lobby_info")

        match.save(update_fields=update_fields)

        TOCBracketsService._fire_schedule_generated_event(
            tournament,
            scheduled_count=1,
            round_count=1,
            force_email=False,
            target_user_ids=TOCBracketsService._match_participant_user_ids(tournament, match),
            reason="match_rescheduled",
        )

        return {
            "match_id": match.id,
            "old_time": old_time.isoformat() if old_time else None,
            "new_time": new_time.isoformat(),
            "message": f"Match #{match.match_number} rescheduled.",
        }

    # ── Conflict detection helper ──────────────────────────────

    @staticmethod
    def _detect_schedule_conflicts(matches) -> List[Dict]:
        """
        Detect schedule conflicts where an entrant appears in overlapping time slots.
        Sprint 27.
        """
        from datetime import timedelta

        conflicts = []
        by_participant = {}

        for m in matches:
            if not m.scheduled_time:
                continue
            start = m.scheduled_time
            end = start + timedelta(minutes=TOCBracketsService._schedule_duration(m))
            for pid in [m.participant1_id, m.participant2_id]:
                if pid:
                    by_participant.setdefault(pid, []).append({
                        "match_id": m.id,
                        "match_number": m.match_number,
                        "round_number": m.round_number,
                        "start": start,
                        "end": end,
                    })

        seen_pairs = set()
        for participant_id, slots in by_participant.items():
            slots.sort(key=lambda s: s["start"])
            prev = None
            for current in slots:
                if prev is None:
                    prev = current
                    continue

                if prev["match_id"] != current["match_id"] and prev["end"] > current["start"]:
                    pair_key = tuple(sorted([prev["match_id"], current["match_id"]]))
                    if pair_key not in seen_pairs:
                        seen_pairs.add(pair_key)
                        conflicts.append({
                            "match_a": prev["match_id"],
                            "match_b": current["match_id"],
                            "participant_id": participant_id,
                            "overlap_start": max(prev["start"], current["start"]).isoformat(),
                            "overlap_end": min(prev["end"], current["end"]).isoformat(),
                        })

                # Keep the interval that extends furthest right for next overlap checks.
                if current["end"] > prev["end"]:
                    prev = current

        return conflicts

    # ── Qualifier Pipelines ────────────────────────────────────

    @staticmethod
    def list_pipelines(tournament) -> List[Dict]:
        """List qualifier pipelines for a tournament."""
        pipelines = QualifierPipeline.objects.filter(
            tournament=tournament
        ).prefetch_related("stages", "stages__promotion_rules_out")

        return [TOCBracketsService._serialize_pipeline(p) for p in pipelines]

    @staticmethod
    def create_pipeline(tournament, data: Dict, user) -> Dict:
        pipeline = QualifierPipeline.objects.create(
            tournament=tournament,
            name=data["name"],
            description=data.get("description", ""),
        )
        return TOCBracketsService._serialize_pipeline(pipeline)

    @staticmethod
    def update_pipeline(tournament, pipeline_id: str, data: Dict) -> Dict:
        pipeline = QualifierPipeline.objects.get(
            id=pipeline_id, tournament=tournament
        )
        for field in ("name", "description", "status"):
            if field in data:
                setattr(pipeline, field, data[field])
        pipeline.save()
        return TOCBracketsService._serialize_pipeline(pipeline)

    @staticmethod
    def delete_pipeline(tournament, pipeline_id: str):
        QualifierPipeline.objects.filter(
            id=pipeline_id, tournament=tournament
        ).delete()

    # ── Serializers ───────────────────────────────────────────

    @staticmethod
    def _serialize_bracket(bracket) -> Dict:
        return {
            "id": str(bracket.id) if hasattr(bracket.id, "hex") else bracket.id,
            "format": bracket.format,
            "total_rounds": bracket.total_rounds,
            "total_matches": bracket.total_matches,
            "seeding_method": bracket.seeding_method,
            "is_finalized": bracket.is_finalized,
            "generated_at": (
                bracket.generated_at.isoformat() if bracket.generated_at else None
            ),
        }

    @staticmethod
    def _serialize_node(node, team_map=None, is_team=False, identity_map=None) -> Dict:
        # Canonical Match resolution: prefer the linked node.match, then fall
        # back to a coordinate lookup so older data where the FK was never
        # set still surfaces real scores/state. Order: (bracket, round, mNo)
        # → (tournament, round, mNo).
        match_obj = getattr(node, 'match', None)
        if not match_obj and node.bracket_id and node.match_number_in_round:
            try:
                from apps.tournaments.services.match_classification import resolve_match_for_node
                match_obj = resolve_match_for_node(node)
            except Exception:
                match_obj = None

        match_data = None
        if match_obj:
            match_data = {
                "id": match_obj.id,
                "state": match_obj.state,
                "participant1_score": match_obj.participant1_score,
                "participant2_score": match_obj.participant2_score,
                "winner_id": match_obj.winner_id,
                "scheduled_time": (
                    match_obj.scheduled_time.isoformat()
                    if match_obj.scheduled_time
                    else None
                ),
                "best_of": getattr(match_obj, "best_of", 1) or 1,
                "game_scores": TOCBracketsService._safe_game_scores(match_obj),
            }

        # Resolve participant names & logos from team_map (overrides denormalized names)
        p1_id = node.participant1_id or (match_obj.participant1_id if match_obj else None)
        p2_id = node.participant2_id or (match_obj.participant2_id if match_obj else None)
        p1_name = node.participant1_name
        p2_name = node.participant2_name
        if match_obj and TOCBracketsService._is_placeholder_name(p1_name):
            p1_name = match_obj.participant1_name
        if match_obj and TOCBracketsService._is_placeholder_name(p2_name):
            p2_name = match_obj.participant2_name
        p1_logo = ''
        p2_logo = ''
        p1_identity = (identity_map or {}).get(int(p1_id)) if p1_id else None
        p2_identity = (identity_map or {}).get(int(p2_id)) if p2_id else None
        if p1_identity and TOCBracketsService._is_placeholder_name(p1_name):
            p1_name = p1_identity.get('name') or p1_name
        if p2_identity and TOCBracketsService._is_placeholder_name(p2_name):
            p2_name = p2_identity.get('name') or p2_name
        if p1_identity:
            p1_logo = (
                p1_identity.get('logo_url')
                or p1_identity.get('avatar_url')
                or p1_identity.get('image_url')
                or ''
            )
        if p2_identity:
            p2_logo = (
                p2_identity.get('logo_url')
                or p2_identity.get('avatar_url')
                or p2_identity.get('image_url')
                or ''
            )
        p1_tag = ''
        p2_tag = ''
        if is_team and team_map:
            if p1_id and p1_id in team_map:
                info = team_map[p1_id]
                p1_name = info['name']
                p1_logo = info['logo_url'] or p1_logo
                p1_tag = info['tag']
            if p2_id and p2_id in team_map:
                info = team_map[p2_id]
                p2_name = info['name']
                p2_logo = info['logo_url'] or p2_logo
                p2_tag = info['tag']

        return {
            "id": node.id,
            "position": node.position,
            "round_number": node.round_number,
            "match_number": node.match_number_in_round,
            "bracket_type": node.bracket_type,
            "participant1_id": p1_id,
            "participant1_name": p1_name,
            "participant1_logo": p1_logo,
            "participant1_logo_url": p1_logo,
            "participant1_avatar_url": (p1_identity or {}).get('avatar_url') or p1_logo,
            "participant1_tag": p1_tag,
            "participant2_id": p2_id,
            "participant2_name": p2_name,
            "participant2_logo": p2_logo,
            "participant2_logo_url": p2_logo,
            "participant2_avatar_url": (p2_identity or {}).get('avatar_url') or p2_logo,
            "participant2_tag": p2_tag,
            "winner_id": node.winner_id,
            "is_bye": node.is_bye,
            "match": match_data,
        }

    @staticmethod
    def _serialize_standing(s) -> Dict:
        # Sprint 29: Resolve team or user name via OrgTeam (not legacy Team stub)
        display_name = None
        if s.team_id:
            try:
                from apps.organizations.models.team import Team as OrgTeam
                team = OrgTeam.objects.filter(id=s.team_id).values_list('name', flat=True).first()
                display_name = team
            except Exception:
                pass
            if not display_name:
                # Fallback: check Registration for display_name_override
                try:
                    reg = Registration.objects.filter(
                        team_id=s.team_id,
                        tournament=s.group.tournament
                    ).values_list('display_name_override', flat=True).first()
                    display_name = reg
                except Exception:
                    pass
            if not display_name:
                display_name = f'Team {s.team_id}'
        elif hasattr(s, 'user') and s.user:
            display_name = s.user.get_display_name() if hasattr(s.user, 'get_display_name') else str(s.user)
        else:
            display_name = '—'

        return {
            "id": s.id,
            "rank": s.rank,
            "team_id": s.team_id,
            "team_name": display_name,
            "user_id": s.user_id if hasattr(s, "user_id") else None,
            "matches_played": s.matches_played,
            "wins": s.matches_won,
            "draws": s.matches_drawn,
            "losses": s.matches_lost,
            "points": float(s.points) if s.points else 0,
            "goals_for": s.goals_for,
            "goals_against": s.goals_against,
            "goal_difference": s.goal_difference,
            "is_advancing": s.is_advancing,
            "is_eliminated": s.is_eliminated,
        }

    @staticmethod
    def _safe_game_scores(m):
        """
        Always return a normalised list of game-score dicts for the frontend.
        The DB can store either:
          - A list of dicts: [{p1_score, p2_score, ...}]     (canonical)
          - A Valorant-style dict: {"maps": [{team1_rounds, team2_rounds, ...}]}
          - A JSON string of either shape
          - None
        Frontend expects:  [{p1_score: int, p2_score: int, map_name: str, ...}, ...]
        """
        import json as _json
        raw = getattr(m, 'game_scores', None)
        if raw is None:
            return []
        if isinstance(raw, str):
            try:
                raw = _json.loads(raw)
            except (ValueError, TypeError):
                return []
        # Dict with "maps" key → normalise to list
        if isinstance(raw, dict):
            maps = raw.get('maps', [])
            if not isinstance(maps, list):
                return []
            result = []
            for i, mp in enumerate(maps):
                result.append({
                    'game': i + 1,
                    'map_name': mp.get('map_name', ''),
                    'p1_score': mp.get('team1_rounds', 0),
                    'p2_score': mp.get('team2_rounds', 0),
                    'winner_side': mp.get('winner_side', 0),
                })
            return result
        if isinstance(raw, list):
            return raw
        return []

    @staticmethod
    def _serialize_match_schedule(m, team_map=None, is_team=False) -> Dict:
        p1_name = m.participant1_name
        p2_name = m.participant2_name
        p1_logo = ''
        p2_logo = ''
        if is_team and team_map:
            if m.participant1_id and m.participant1_id in team_map:
                p1_name = team_map[m.participant1_id]['name']
                p1_logo = team_map[m.participant1_id]['logo_url']
            if m.participant2_id and m.participant2_id in team_map:
                p2_name = team_map[m.participant2_id]['name']
                p2_logo = team_map[m.participant2_id]['logo_url']
        return {
            "id": m.id,
            "round_number": m.round_number,
            "match_number": m.match_number,
            "participant1_id": m.participant1_id,
            "participant1_name": p1_name,
            "participant1_logo": p1_logo,
            "participant1_logo_url": p1_logo,
            "participant2_id": m.participant2_id,
            "participant2_name": p2_name,
            "participant2_logo": p2_logo,
            "participant2_logo_url": p2_logo,
            "participant1_score": m.participant1_score,
            "participant2_score": m.participant2_score,
            "state": m.state,
            "winner_id": m.winner_id,
            "scheduled_time": (
                m.scheduled_time.isoformat() if m.scheduled_time else None
            ),
            "started_at": m.started_at.isoformat() if m.started_at else None,
            "completed_at": (
                m.completed_at.isoformat() if m.completed_at else None
            ),
            "stream_url": m.stream_url or "",
            "best_of": getattr(m, 'best_of', 1) or 1,
            "game_scores": TOCBracketsService._safe_game_scores(m),
        }

    @staticmethod
    def _serialize_pipeline(pipeline) -> Dict:
        stages = []
        for s in pipeline.stages.all().order_by("order"):
            rules_out = []
            for r in s.promotion_rules_out.all():
                rules_out.append({
                    "id": str(r.id),
                    "to_stage_id": str(r.to_stage_id),
                    "criteria": r.criteria,
                    "value": r.value,
                    "auto_promote": r.auto_promote,
                })
            stages.append({
                "id": str(s.id),
                "name": s.name,
                "format": s.format,
                "max_teams": s.max_teams,
                "order": s.order,
                "tournament_stage_id": (
                    str(s.tournament_stage_id) if s.tournament_stage_id else None
                ),
                "promotion_rules": rules_out,
            })

        return {
            "id": str(pipeline.id),
            "name": pipeline.name,
            "description": pipeline.description,
            "status": pipeline.status,
            "stages": stages,
            "created_at": pipeline.created_at.isoformat(),
        }
