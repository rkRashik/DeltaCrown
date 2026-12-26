"""
Reusable Play-In / Second Chance Group Stage Service.

Supports multi-stage ``group_playoff`` tournaments where:
  1. Stage 1 (Primary Group Stage): N groups of M participants play round-robin.
     - Top ``group.advancement_count`` per group qualify directly for Knockout.
     - Finishers at ``source_rank`` (default: advancement_count + 1, e.g. 3rd place)
       advance to Stage 2 (Play-In / Second Chance Group).
  2. Stage 2 (Play-In / Second Chance Group): One fresh round-robin group containing
     all ``source_rank`` qualifiers from Stage 1 with zero carry-over points.
     - Top ``advancement_count`` (e.g. 4 of 6) qualify for Stage 3 (Knockout).
     - Remaining finishers (e.g. bottom 2) are eliminated.
  3. Stage 3 (Knockout Stage): Combines direct qualifiers from Stage 1 and
     qualifiers from Stage 2 into a deterministic, fair knockout bracket.

Configuration is stored on ``tournament.config['play_in_stage']`` and is never
hardcoded to a specific participant count or tournament.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.tournaments.models import (
    Bracket,
    DisputeRecord,
    Group,
    GroupStage,
    GroupStanding,
    Match,
    Tournament,
)
from apps.tournaments.services.group_stage_service import GroupStageService
from apps.tournaments.services.series_length import usual_best_of

logger = logging.getLogger(__name__)

STAGE_ROLE_PRIMARY = "primary"
STAGE_ROLE_PLAY_IN = "play_in"
STAGE_KEY_PLAY_IN = "play_in_stage"

TERMINAL_MATCH_STATES = (Match.COMPLETED, Match.FORFEIT, Match.CANCELLED)


def get_play_in_config(tournament: Tournament) -> Dict[str, Any]:
    """Return normalized play-in / second-chance stage config from tournament.config."""
    raw = (getattr(tournament, "config", None) or {}).get("play_in_stage")
    if not isinstance(raw, dict):
        raw = {}

    enabled = bool(raw.get("enabled", False))
    name = str(raw.get("name") or "Second Chance Group").strip() or "Second Chance Group"

    try:
        source_rank = int(raw.get("source_rank") or 3)
    except (TypeError, ValueError):
        source_rank = 3
    source_rank = max(2, source_rank)

    try:
        advancement_count = int(raw.get("advancement_count") or 4)
    except (TypeError, ValueError):
        advancement_count = 4
    advancement_count = max(1, advancement_count)

    match_format = str(raw.get("format") or "round_robin").strip().lower()
    if match_format not in ("round_robin", "double_round_robin"):
        match_format = "round_robin"

    points_system = raw.get("points_system")
    if not isinstance(points_system, dict):
        points_system = (getattr(tournament, "config", None) or {}).get("points_system") or {
            "win": 3,
            "draw": 1,
            "loss": 0,
        }
    points_system = {
        "win": points_system.get("win", 3),
        "draw": points_system.get("draw", 1),
        "loss": points_system.get("loss", 0),
    }

    tiebreaker_rules = raw.get("tiebreaker_rules")
    if not isinstance(tiebreaker_rules, list) or not tiebreaker_rules:
        tiebreaker_rules = ["points", "wins", "head_to_head", "goal_difference", "goals_for"]

    return {
        "enabled": enabled,
        "name": name,
        "source_rank": source_rank,
        "advancement_count": advancement_count,
        "format": match_format,
        "points_system": points_system,
        "tiebreaker_rules": tiebreaker_rules,
    }


def is_play_in_enabled(tournament: Tournament) -> bool:
    """True when the tournament is GROUP_PLAYOFF with play_in_stage enabled."""
    if not tournament or getattr(tournament, "format", None) != Tournament.GROUP_PLAYOFF:
        return False
    return bool(get_play_in_config(tournament).get("enabled"))


def is_play_in_group(group: Group) -> bool:
    """True if a Group row represents the Stage 2 Play-In / Second Chance group."""
    cfg = getattr(group, "config", None) or {}
    return cfg.get("stage_role") == STAGE_ROLE_PLAY_IN or cfg.get("stage_key") == STAGE_KEY_PLAY_IN


def get_primary_groups(tournament: Tournament) -> List[Group]:
    """Return active Stage 1 primary groups ordered by display_order, id."""
    groups = list(
        Group.objects.filter(tournament=tournament, is_deleted=False).order_by("display_order", "id")
    )
    return [g for g in groups if not is_play_in_group(g)]


def get_play_in_group(tournament: Tournament) -> Optional[Group]:
    """Return the active Stage 2 play-in group if it has been created."""
    groups = Group.objects.filter(tournament=tournament, is_deleted=False).order_by("display_order", "id")
    for g in groups:
        if is_play_in_group(g):
            return g
    return None


def _matches_for_group_ids(tournament: Tournament, group_ids: List[int]):
    if not group_ids:
        return Match.objects.none()
    return Match.objects.filter(
        tournament=tournament,
        bracket__isnull=True,
        is_deleted=False,
    ).filter(
        Q(lobby_info__group_id__in=group_ids)
        | Q(lobby_info__group_id__in=[str(g) for g in group_ids])
    )


def _participant_name_map(tournament: Tournament, standings: List[GroupStanding]) -> Dict[int, str]:
    """Batch-resolve display names for solo or team GroupStanding rows."""
    names: Dict[int, str] = {}
    team_ids = [s.team_id for s in standings if s.team_id]
    user_ids = [s.user_id for s in standings if s.user_id]
    if team_ids:
        try:
            from apps.organizations.models.team import Team as OrgTeam

            for tid, tname in OrgTeam.objects.filter(id__in=team_ids).values_list("id", "name"):
                names[int(tid)] = tname or f"Team #{tid}"
        except Exception:
            pass
    if user_ids:
        from django.contrib.auth import get_user_model

        User = get_user_model()
        for u in User.objects.filter(id__in=user_ids).only("id", "username", "first_name", "last_name"):
            names[int(u.id)] = u.username or u.get_full_name() or f"Player #{u.id}"
    return names


def _serialize_qualifier(standing: GroupStanding, name_map: Dict[int, str], destination: str) -> Dict[str, Any]:
    pid = standing.team_id if standing.team_id else standing.user_id
    return {
        "participant_id": pid,
        "user_id": standing.user_id,
        "team_id": standing.team_id,
        "name": name_map.get(int(pid), standing.participant_name) if pid else "Unknown",
        "group_id": standing.group_id,
        "group_name": standing.group.name,
        "rank": standing.rank,
        "points": float(standing.points or 0),
        "wins": standing.matches_won,
        "draws": standing.matches_drawn,
        "losses": standing.matches_lost,
        "goals_for": standing.goals_for,
        "goals_against": standing.goals_against,
        "goal_difference": standing.goal_difference,
        "destination": destination,
    }


def _recalculate_groups(tournament: Tournament, groups: List[Group]) -> None:
    if not groups:
        return
    stage = GroupStage.objects.filter(tournament=tournament).first()
    if stage:
        GroupStageService.calculate_group_standings(
            stage.id,
            group_ids=[g.id for g in groups],
            include_scored_data=False,
        )
    else:
        game_slug = getattr(getattr(tournament, "game", None), "slug", "") or ""
        for g in groups:
            GroupStageService.calculate_standings(group_id=g.id, game_slug=game_slug)


class PlayInStageService:
    """Manage Stage 2 (Second Chance / Play-In Group) configuration, preview, generation & reset."""

    @staticmethod
    @transaction.atomic
    def configure(tournament: Tournament, data: Dict[str, Any]) -> Dict[str, Any]:
        """Validate and persist ``tournament.config['play_in_stage']``."""
        tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
        if tournament.format != Tournament.GROUP_PLAYOFF:
            raise ValidationError("Second Chance / Play-In stage is only supported for Group + Playoff tournaments.")
        if Bracket.objects.filter(tournament=tournament).exists():
            raise ValidationError("Cannot change Second Chance stage settings after the Knockout bracket is generated.")
        if get_play_in_group(tournament) is not None:
            raise ValidationError("Reset the Second Chance Group before changing its configuration.")

        current = get_play_in_config(tournament)
        enabled = bool(data.get("enabled", current["enabled"]))
        name = str(data.get("name", current["name"]) or "Second Chance Group").strip()[:100]
        if not name:
            name = "Second Chance Group"

        try:
            source_rank = int(data.get("source_rank", current["source_rank"]))
        except (TypeError, ValueError):
            raise ValidationError("source_rank must be an integer.")
        if source_rank < 2:
            raise ValidationError("source_rank must be at least 2 (e.g. 3 for third-place finishers).")

        try:
            advancement_count = int(data.get("advancement_count", current["advancement_count"]))
        except (TypeError, ValueError):
            raise ValidationError("advancement_count must be an integer.")
        if advancement_count < 1:
            raise ValidationError("advancement_count must be at least 1.")

        match_format = str(data.get("format", current["format"]) or "round_robin").strip().lower()
        if match_format not in ("round_robin", "double_round_robin"):
            raise ValidationError("format must be 'round_robin' or 'double_round_robin'.")

        points_system = data.get("points_system", current["points_system"])
        if not isinstance(points_system, dict):
            raise ValidationError("points_system must be an object with win/draw/loss values.")
        clean_points = {
            "win": int(points_system.get("win", 3)),
            "draw": int(points_system.get("draw", 1)),
            "loss": int(points_system.get("loss", 0)),
        }

        tiebreaker_rules = data.get("tiebreaker_rules", current["tiebreaker_rules"])
        if not isinstance(tiebreaker_rules, list) or not tiebreaker_rules:
            tiebreaker_rules = ["points", "wins", "head_to_head", "goal_difference", "goals_for"]

        config = dict(tournament.config or {})
        config["play_in_stage"] = {
            "enabled": enabled,
            "name": name,
            "source_rank": source_rank,
            "advancement_count": advancement_count,
            "format": match_format,
            "points_system": clean_points,
            "tiebreaker_rules": [str(r) for r in tiebreaker_rules],
        }
        tournament.config = config
        tournament.save(update_fields=["config"])
        return get_play_in_config(tournament)

    @staticmethod
    def preview_play_in_stage(tournament_id: int) -> Dict[str, Any]:
        """Preview Stage 1 completion, direct qualifiers, Second Chance qualifiers, and any blockers."""
        tournament = Tournament.objects.select_related("game").get(pk=tournament_id)
        cfg = get_play_in_config(tournament)
        primary_groups = get_primary_groups(tournament)
        existing_play_in = get_play_in_group(tournament)

        blockers: List[str] = []
        if not cfg["enabled"]:
            blockers.append("Second Chance / Play-In stage is not enabled for this tournament.")
        if not primary_groups:
            blockers.append("No Stage 1 groups have been configured yet.")

        primary_group_ids = [g.id for g in primary_groups]
        stage1_matches = _matches_for_group_ids(tournament, primary_group_ids)
        total_s1 = stage1_matches.count()
        completed_s1 = stage1_matches.filter(state__in=TERMINAL_MATCH_STATES).count()

        if primary_groups and total_s1 == 0:
            blockers.append("Stage 1 group matches have not been generated yet.")
        elif completed_s1 < total_s1:
            blockers.append(
                f"{total_s1 - completed_s1} of {total_s1} Stage 1 group match(es) are still incomplete."
            )

        open_disputes = DisputeRecord.objects.filter(
            submission__match__in=stage1_matches,
            status__in=[DisputeRecord.OPEN, DisputeRecord.UNDER_REVIEW, DisputeRecord.ESCALATED],
        ).count()
        if open_disputes:
            blockers.append(f"{open_disputes} Stage 1 dispute(s) must be resolved first.")

        # Refresh standings cleanly before evaluating qualifiers & ties
        if primary_groups and completed_s1 > 0:
            _recalculate_groups(tournament, primary_groups)
            primary_groups = get_primary_groups(tournament)

        tied_groups = [g.name for g in primary_groups if (g.config or {}).get("unresolved_ties")]
        if tied_groups:
            blockers.append(
                f"Unresolved tie(s) in {', '.join(tied_groups)} decide qualification. Resolve them before advancing."
            )

        standings = list(
            GroupStanding.objects.filter(group__in=primary_groups, is_deleted=False)
            .select_related("group", "user")
            .order_by("group__display_order", "rank", "id")
        )
        name_map = _participant_name_map(tournament, standings)

        source_rank = cfg["source_rank"]
        direct_qualifiers: List[Dict[str, Any]] = []
        play_in_qualifiers: List[Dict[str, Any]] = []
        eliminated: List[Dict[str, Any]] = []

        for s in standings:
            if s.rank <= 0:
                continue
            if s.rank <= s.group.advancement_count:
                direct_qualifiers.append(_serialize_qualifier(s, name_map, "knockout"))
            elif s.rank == source_rank:
                play_in_qualifiers.append(_serialize_qualifier(s, name_map, "play_in"))
            else:
                eliminated.append(_serialize_qualifier(s, name_map, "eliminated"))

        if primary_groups and len(play_in_qualifiers) < 2:
            blockers.append(
                f"Need at least 2 participants at rank #{source_rank} for {cfg['name']}; found {len(play_in_qualifiers)}."
            )
        if cfg["advancement_count"] >= max(2, len(play_in_qualifiers)) and play_in_qualifiers:
            blockers.append(
                f"Play-in advancement_count ({cfg['advancement_count']}) must be less than play-in group size ({len(play_in_qualifiers)})."
            )

        existing_info = None
        if existing_play_in:
            pi_matches = _matches_for_group_ids(tournament, [existing_play_in.id])
            existing_info = {
                "group_id": existing_play_in.id,
                "name": existing_play_in.name,
                "advancement_count": existing_play_in.advancement_count,
                "matches_total": pi_matches.count(),
                "matches_completed": pi_matches.filter(state__in=TERMINAL_MATCH_STATES).count(),
            }

        expected_matches = 0
        if len(play_in_qualifiers) >= 2:
            rounds = 2 if cfg["format"] == "double_round_robin" else 1
            n = len(play_in_qualifiers)
            expected_matches = (n * (n - 1) // 2) * rounds

        return {
            "config": cfg,
            "ready": len(blockers) == 0,
            "already_generated": existing_play_in is not None,
            "existing_play_in": existing_info,
            "blockers": blockers,
            "stage1_matches_total": total_s1,
            "stage1_matches_completed": completed_s1,
            "expected_play_in_matches": expected_matches,
            "direct_qualifiers": direct_qualifiers,
            "play_in_qualifiers": play_in_qualifiers,
            "eliminated": eliminated,
            "current_stage": tournament.get_current_stage(),
        }

    @staticmethod
    @transaction.atomic
    def generate_play_in_stage(tournament_id: int) -> Dict[str, Any]:
        """Create and populate the Stage 2 Second Chance / Play-In Group and its round-robin fixtures.

        Idempotent: if the play-in group already exists with matches, returns it without creating duplicates.
        """
        from apps.tournament_ops.services.bracket_generators.base import generate_round_robin_pairings

        tournament = Tournament.objects.select_for_update().select_related("game").get(pk=tournament_id)
        cfg = get_play_in_config(tournament)

        existing = get_play_in_group(tournament)
        if existing:
            existing_matches = _matches_for_group_ids(tournament, [existing.id]).count()
            if existing_matches > 0:
                return {
                    "status": "already_exists",
                    "group_id": existing.id,
                    "group_name": existing.name,
                    "participants_count": existing.standings.filter(is_deleted=False).count(),
                    "matches_created": existing_matches,
                    "current_stage": tournament.get_current_stage(),
                }

        preview = PlayInStageService.preview_play_in_stage(tournament_id)
        if not preview["ready"]:
            raise ValidationError(" ".join(preview["blockers"]))

        play_in_qualifiers = preview["play_in_qualifiers"]
        direct_ids = {q["participant_id"] for q in preview["direct_qualifiers"] if q.get("participant_id")}
        play_in_ids = [q["participant_id"] for q in play_in_qualifiers if q.get("participant_id")]
        if len(play_in_ids) != len(set(play_in_ids)):
            raise ValidationError("Duplicate participant detected in Second Chance qualifiers.")
        if direct_ids.intersection(play_in_ids):
            raise ValidationError("A directly qualified participant cannot also enter the Second Chance Group.")

        is_team = tournament.participation_type == Tournament.TEAM
        rounds = 2 if cfg["format"] == "double_round_robin" else 1

        if existing is None:
            group = Group.objects.create(
                tournament=tournament,
                name=cfg["name"],
                display_order=100,
                max_participants=len(play_in_qualifiers),
                advancement_count=cfg["advancement_count"],
                config={
                    "stage_role": STAGE_ROLE_PLAY_IN,
                    "stage_key": STAGE_KEY_PLAY_IN,
                    "source_rank": cfg["source_rank"],
                    "points_system": cfg["points_system"],
                    "tiebreaker_rules": cfg["tiebreaker_rules"],
                    "match_format": cfg["format"],
                },
                is_finalized=True,
            )
        else:
            group = existing

        # Create fresh 0-point standings (no carry-over from Stage 1)
        created_standings: List[GroupStanding] = []
        for idx, q in enumerate(play_in_qualifiers, start=1):
            standing, _ = GroupStanding.objects.get_or_create(
                group=group,
                team_id=q["team_id"] if is_team else None,
                user_id=None if is_team else q["user_id"],
                is_deleted=False,
                defaults={
                    "rank": idx,
                    "matches_played": 0,
                    "matches_won": 0,
                    "matches_drawn": 0,
                    "matches_lost": 0,
                    "points": Decimal("0.00"),
                    "goals_for": 0,
                    "goals_against": 0,
                    "goal_difference": 0,
                    "is_advancing": False,
                    "is_eliminated": False,
                },
            )
            created_standings.append(standing)

        # Generate round-robin matches for the Play-In Group
        base_pairings, booked, matchday = [], set(), 1
        for i, j in generate_round_robin_pairings(len(created_standings)):
            if booked & {i, j}:
                matchday, booked = matchday + 1, set()
            booked |= {i, j}
            base_pairings.append((matchday, created_standings[i], created_standings[j]))
        days_per_cycle = matchday

        name_map = _participant_name_map(tournament, created_standings)
        created_matches = 0
        match_counter = 0
        best_of = usual_best_of(tournament)
        for rnd in range(1, rounds + 1):
            for day, s1, s2 in base_pairings:
                match_counter += 1
                home, away = (s2, s1) if rnd % 2 == 0 else (s1, s2)
                home_id = home.team_id if is_team else home.user_id
                away_id = away.team_id if is_team else away.user_id
                if not home_id or not away_id:
                    continue
                Match.objects.create(
                    tournament=tournament,
                    participant1_id=home_id,
                    participant1_name=name_map.get(int(home_id), home.participant_name),
                    participant2_id=away_id,
                    participant2_name=name_map.get(int(away_id), away.participant_name),
                    round_number=(rnd - 1) * days_per_cycle + day,
                    match_number=match_counter,
                    best_of=best_of,
                    state=Match.SCHEDULED,
                    lobby_info={
                        "group_id": group.id,
                        "group_name": group.name,
                        "group_label": group.name,
                        "stage_key": STAGE_KEY_PLAY_IN,
                        "stage_role": STAGE_ROLE_PLAY_IN,
                        "rr_round": rnd,
                    },
                )
                created_matches += 1

        # Advance tournament stage to STAGE_PLAY_IN
        tournament.set_current_stage(Tournament.STAGE_PLAY_IN, save=True)
        tournament.add_stage_history_entry(
            name=Tournament.STAGE_GROUP,
            status="completed",
            completed_at=timezone.now().isoformat(),
        )
        tournament.add_stage_history_entry(
            name=Tournament.STAGE_PLAY_IN,
            status="live",
            started_at=timezone.now().isoformat(),
            group_id=group.id,
        )
        config = dict(tournament.config or {})
        config["current_stage"] = Tournament.STAGE_PLAY_IN
        tournament.config = config
        tournament.save(update_fields=["config"])

        logger.info(
            "Generated Play-In stage '%s' (group_id=%s) for tournament=%s: %s participants, %s matches",
            group.name,
            group.id,
            tournament.id,
            len(created_standings),
            created_matches,
        )
        return {
            "status": "generated",
            "group_id": group.id,
            "group_name": group.name,
            "participants_count": len(created_standings),
            "matches_created": created_matches,
            "current_stage": Tournament.STAGE_PLAY_IN,
        }

    @staticmethod
    @transaction.atomic
    def reset_play_in_stage(tournament_id: int, *, force: bool = False, actor=None) -> Dict[str, Any]:
        """Safely remove the Stage 2 Play-In group and its matches, returning to STAGE_GROUP."""
        tournament = Tournament.objects.select_for_update().get(pk=tournament_id)
        if Bracket.objects.filter(tournament=tournament).exists():
            raise ValidationError("Reset the Knockout bracket before resetting the Second Chance Group.")

        play_in_group = get_play_in_group(tournament)
        if not play_in_group:
            return {"status": "nothing_to_reset", "current_stage": tournament.get_current_stage()}

        pi_matches = _matches_for_group_ids(tournament, [play_in_group.id])
        dirty = pi_matches.exclude(state__in=[Match.SCHEDULED, Match.CHECK_IN, Match.READY])
        if dirty.exists():
            is_admin = bool(
                force and actor and (getattr(actor, "is_staff", False) or getattr(actor, "is_superuser", False))
            )
            if not is_admin:
                raise ValidationError(
                    f"{dirty.count()} Second Chance match(es) already have results or are live. "
                    "A platform admin must force-reset to clear played matches."
                )

        pi_matches.delete()
        GroupStanding.objects.filter(group=play_in_group).delete()
        play_in_group.is_deleted = True
        play_in_group.deleted_at = timezone.now()
        play_in_group.save(update_fields=["is_deleted", "deleted_at"])

        if tournament.get_current_stage() == Tournament.STAGE_PLAY_IN:
            tournament.set_current_stage(Tournament.STAGE_GROUP, save=True)

        return {"status": "reset", "current_stage": tournament.get_current_stage()}

    @staticmethod
    def build_combined_knockout_seeds(tournament: Tournament) -> Tuple[List[Dict[str, Any]], List[Tuple[int, int]]]:
        """Build deterministic, fair knockout seeding combining Stage 1 direct + Stage 2 play-in qualifiers.

        Tier ordering:
          - Tier 1 (Seeds 1..G): Stage 1 group winners, ordered by points, GD, GF, group_order
          - Tier 2 (Seeds G+1..2G): Stage 1 runners-up, ordered by points, GD, GF, group_order
          - Tier 3 (Seeds 2G+1..N): Stage 2 Play-In qualifiers, ordered by play-in rank (1..K)

        Avoids Round 1 same-group rematches by swapping adjacent seeds within Tier 2 when needed.
        """
        primary_groups = get_primary_groups(tournament)
        play_in_group = get_play_in_group(tournament)

        all_standings: List[GroupStanding] = []
        primary_entries: List[Dict[str, Any]] = []
        play_in_entries: List[Dict[str, Any]] = []

        for g_idx, g in enumerate(primary_groups):
            rows = list(
                GroupStanding.objects.filter(group=g, is_deleted=False)
                .select_related("group", "user")
                .order_by("rank", "id")[: g.advancement_count]
            )
            all_standings.extend(rows)
            for r in rows:
                primary_entries.append({"standing": r, "group_index": g_idx, "stage_role": STAGE_ROLE_PRIMARY})

        if play_in_group:
            rows = list(
                GroupStanding.objects.filter(group=play_in_group, is_deleted=False)
                .select_related("group", "user")
                .order_by("rank", "id")[: play_in_group.advancement_count]
            )
            all_standings.extend(rows)
            for r in rows:
                play_in_entries.append({"standing": r, "group_index": 100, "stage_role": STAGE_ROLE_PLAY_IN})

        name_map = _participant_name_map(tournament, all_standings)

        # Map every participant to their Stage 1 origin group so we can avoid R1 rematches
        origin_group_by_pid: Dict[int, str] = {}
        for s in GroupStanding.objects.filter(group__in=primary_groups, is_deleted=False).select_related("group"):
            pid = s.team_id or s.user_id
            if pid:
                origin_group_by_pid[int(pid)] = s.group.name

        def _entry_dict(item: Dict[str, Any], tier: int) -> Dict[str, Any]:
            s = item["standing"]
            pid = s.team_id if s.team_id else s.user_id
            return {
                "participant_id": pid,
                "team_id": s.team_id,
                "user_id": s.user_id,
                "name": name_map.get(int(pid), s.participant_name) if pid else "Unknown",
                "source_stage": item["stage_role"],
                "source_group": s.group.name,
                "origin_group": origin_group_by_pid.get(int(pid), s.group.name) if pid else s.group.name,
                "group_index": item["group_index"],
                "group_position": s.rank,
                "tier": tier,
                "points": float(s.points or 0),
                "wins": s.matches_won,
                "goal_difference": s.goal_difference,
                "goals_for": s.goals_for,
            }

        winners = sorted(
            [_entry_dict(it, 1) for it in primary_entries if it["standing"].rank == 1],
            key=lambda x: (-x["points"], -x["goal_difference"], -x["goals_for"], -x["wins"], x["group_index"]),
        )
        runners_up = sorted(
            [_entry_dict(it, 2) for it in primary_entries if it["standing"].rank > 1],
            key=lambda x: (x["group_position"], -x["points"], -x["goal_difference"], -x["goals_for"], x["group_index"]),
        )
        play_in_list = sorted(
            [_entry_dict(it, 3) for it in play_in_entries],
            key=lambda x: (x["group_position"], -x["points"], -x["goal_difference"], -x["goals_for"]),
        )

        combined = winners + runners_up + play_in_list

        # Guard against duplicates
        seen_pids = set()
        for row in combined:
            pid = row["participant_id"]
            if pid in seen_pids:
                raise ValidationError(f"Duplicate qualifier detected for participant #{pid}.")
            seen_pids.add(pid)

        n = len(combined)
        # Compute standard bracket pair positions for N (power of 2) to check R1 same-group clashes
        bracket_size = 1
        while bracket_size < n:
            bracket_size *= 2

        def _seed_pairs(size: int) -> List[Tuple[int, int]]:
            order = [1, 2]
            while len(order) < size:
                nxt = []
                total = len(order) * 2 + 1
                for s_num in order:
                    nxt.extend([s_num, total - s_num])
                order = nxt
            return [(order[i], order[i + 1]) for i in range(0, len(order), 2)]

        pairs = _seed_pairs(bracket_size)

        # Avoid same-origin-group R1 clashes by swapping within the same tier (Tier 2 or Tier 3)
        def _has_clash(arr: List[Dict[str, Any]]) -> bool:
            for s1, s2 in pairs:
                if s1 <= len(arr) and s2 <= len(arr):
                    if arr[s1 - 1]["origin_group"] == arr[s2 - 1]["origin_group"]:
                        return True
            return False

        if _has_clash(combined) and len(runners_up) >= 2:
            # Try deterministic adjacent swaps inside Tier 2 (runners-up) and Tier 3 (play-in)
            tier_ranges = [
                (len(winners), len(winners) + len(runners_up)),
                (len(winners) + len(runners_up), len(combined)),
            ]
            for start, end in tier_ranges:
                for i in range(start, end):
                    if not _has_clash(combined):
                        break
                    for j in range(i + 1, end):
                        combined[i], combined[j] = combined[j], combined[i]
                        if not _has_clash(combined):
                            break
                        combined[i], combined[j] = combined[j], combined[i]

        for idx, row in enumerate(combined, start=1):
            row["seed"] = idx

        return combined, pairs

    @staticmethod
    def preview_knockout_qualifiers(tournament_id: int) -> Dict[str, Any]:
        """Return organizer verification preview of the combined Knockout field & projected R1 matchups."""
        tournament = Tournament.objects.select_related("game").get(pk=tournament_id)
        cfg = get_play_in_config(tournament)
        primary_groups = get_primary_groups(tournament)
        play_in_group = get_play_in_group(tournament)

        blockers: List[str] = []
        all_groups = list(primary_groups) + ([play_in_group] if play_in_group else [])

        if cfg["enabled"] and not play_in_group:
            blockers.append(f"{cfg['name']} has not been generated yet.")

        if all_groups:
            _recalculate_groups(tournament, all_groups)
            primary_groups = get_primary_groups(tournament)
            play_in_group = get_play_in_group(tournament)
            all_groups = list(primary_groups) + ([play_in_group] if play_in_group else [])

        all_gids = [g.id for g in all_groups]
        group_matches = _matches_for_group_ids(tournament, all_gids)
        total_m = group_matches.count()
        completed_m = group_matches.filter(state__in=TERMINAL_MATCH_STATES).count()
        if total_m == 0:
            blockers.append("No group matches exist yet.")
        elif completed_m < total_m:
            blockers.append(f"{total_m - completed_m} group/play-in match(es) are still incomplete.")

        open_disputes = DisputeRecord.objects.filter(
            submission__match__in=group_matches,
            status__in=[DisputeRecord.OPEN, DisputeRecord.UNDER_REVIEW, DisputeRecord.ESCALATED],
        ).count()
        if open_disputes:
            blockers.append(f"{open_disputes} open dispute(s) must be resolved first.")

        tied_groups = [g.name for g in all_groups if (g.config or {}).get("unresolved_ties")]
        if tied_groups:
            blockers.append(f"Unresolved tie(s) in {', '.join(tied_groups)}.")

        seeded: List[Dict[str, Any]] = []
        matchups: List[Dict[str, Any]] = []
        if primary_groups:
            try:
                seeded, pairs = PlayInStageService.build_combined_knockout_seeds(tournament)
                for m_idx, (s1, s2) in enumerate(pairs, start=1):
                    p1 = seeded[s1 - 1] if s1 <= len(seeded) else None
                    p2 = seeded[s2 - 1] if s2 <= len(seeded) else None
                    if p1 or p2:
                        matchups.append({
                            "match_number": m_idx,
                            "seed1": s1,
                            "participant1": p1,
                            "seed2": s2,
                            "participant2": p2,
                        })
            except ValidationError as exc:
                blockers.append(str(exc))

        return {
            "ready": len(blockers) == 0 and len(seeded) >= 2,
            "blockers": blockers,
            "play_in_enabled": cfg["enabled"],
            "total_qualifiers": len(seeded),
            "direct_count": sum(1 for s in seeded if s["source_stage"] == STAGE_ROLE_PRIMARY),
            "play_in_count": sum(1 for s in seeded if s["source_stage"] == STAGE_ROLE_PLAY_IN),
            "seeded_participants": seeded,
            "projected_round1_matchups": matchups,
            "current_stage": tournament.get_current_stage(),
        }

    @staticmethod
    def get_participant_stage_status(tournament: Tournament, participant_id: Optional[int]) -> Optional[Dict[str, Any]]:
        """Authoritative participant stage status for Hub & Detail surfaces.

        Returns one of:
          - ``group_stage``: Playing in initial Group Stage
          - ``direct_knockout_waiting``: Directly qualified for Round of 16 while Second Chance Group runs
          - ``second_chance``: Playing in Stage 2 Second Chance Group
          - ``knockout_active``: Competing in Knockout Stage
          - ``eliminated``: Eliminated (Second Chance bottom finishers or Knockout loss)
          - ``champion`` / ``runner_up``: Final tournament placements
        """
        if not tournament or not participant_id or tournament.format != Tournament.GROUP_PLAYOFF:
            return None

        is_team = tournament.participation_type == Tournament.TEAM
        mine = Q(team_id=participant_id) if is_team else Q(user_id=participant_id)
        current_stage = tournament.get_current_stage()
        play_in_enabled = is_play_in_enabled(tournament)
        cfg = get_play_in_config(tournament)

        # Check final result first
        try:
            from apps.tournaments.models.result import TournamentResult

            res = TournamentResult.objects.filter(tournament=tournament, is_deleted=False).first()
            if res:
                reg_map = {}
                for attr, code, label in (
                    ("winner", "champion", "Tournament Champion"),
                    ("runner_up", "runner_up", "Runner-Up"),
                ):
                    reg = getattr(res, attr, None)
                    if reg:
                        rpid = reg.team_id if is_team else reg.user_id
                        if rpid == participant_id:
                            return {
                                "code": code,
                                "tone": "gold" if code == "champion" else "info",
                                "label": label,
                                "detail": "Final tournament placement confirmed.",
                            }
        except Exception:
            pass

        standings = list(
            GroupStanding.objects.filter(mine, group__tournament=tournament, group__is_deleted=False, is_deleted=False)
            .select_related("group")
            .order_by("group__display_order", "id")
        )
        primary_standing = next((s for s in standings if not is_play_in_group(s.group)), None)
        play_in_standing = next((s for s in standings if is_play_in_group(s.group)), None)

        if current_stage == Tournament.STAGE_KNOCKOUT:
            # Check if participant is in the knockout bracket
            in_ko = Match.objects.filter(
                tournament=tournament,
                bracket__isnull=False,
                is_deleted=False,
            ).filter(Q(participant1_id=participant_id) | Q(participant2_id=participant_id)).exists()
            if in_ko:
                lost_ko = Match.objects.filter(
                    tournament=tournament,
                    bracket__isnull=False,
                    is_deleted=False,
                    state__in=[Match.COMPLETED, Match.FORFEIT],
                    loser_id=participant_id,
                ).exists()
                if lost_ko:
                    return {
                        "code": "eliminated",
                        "tone": "muted",
                        "label": "Eliminated in Knockout",
                        "detail": "Your knockout run has ended. Follow the remaining bracket live.",
                    }
                via = (
                    f"via {play_in_standing.group.name}"
                    if play_in_standing
                    else (f"from {primary_standing.group.name}" if primary_standing else "")
                )
                return {
                    "code": "knockout_active",
                    "tone": "success",
                    "label": "Qualified · Knockout Stage",
                    "detail": f"You advanced {via}. Your knockout bracket is live.".strip(),
                }
            # Not in knockout bracket → eliminated earlier
            src = play_in_standing or primary_standing
            return {
                "code": "eliminated",
                "tone": "muted",
                "label": "Eliminated",
                "detail": (
                    f"Finished #{src.rank} in {src.group.name} — Watch the Knockout Stage live."
                    if src
                    else "Eliminated before the Knockout Stage."
                ),
            }

        if current_stage == Tournament.STAGE_PLAY_IN:
            if play_in_standing:
                return {
                    "code": "second_chance",
                    "tone": "warning",
                    "label": f"{cfg['name']} Active",
                    "detail": f"Fresh table (0 pts start). Top {play_in_standing.group.advancement_count} qualify for Knockout.",
                    "group_name": play_in_standing.group.name,
                    "rank": play_in_standing.rank,
                }
            if primary_standing and primary_standing.is_advancing:
                return {
                    "code": "direct_knockout_waiting",
                    "tone": "success",
                    "label": "Directly Qualified · Round of 16",
                    "detail": f"Finished #{primary_standing.rank} in {primary_standing.group.name}. Waiting for {cfg['name']} to finish.",
                    "group_name": primary_standing.group.name,
                    "rank": primary_standing.rank,
                }
            return {
                "code": "eliminated",
                "tone": "muted",
                "label": "Eliminated",
                "detail": "Your group stage run has ended.",
            }

        # Stage 1 (group_stage)
        if primary_standing:
            from apps.tournaments.services.round_naming import is_playoff_cross_group_mode
            playoff_cg = is_playoff_cross_group_mode(tournament)
            group_matches_qs = _matches_for_group_ids(tournament, [primary_standing.group_id])
            group_has_matches = group_matches_qs.exists()
            group_complete = group_has_matches and not group_matches_qs.exclude(state__in=TERMINAL_MATCH_STATES).exists()
            if group_complete and playoff_cg:
                if primary_standing.rank == 1 and primary_standing.is_advancing:
                    return {
                        "code": "direct_qf_waiting",
                        "tone": "success",
                        "label": "Directly Qualified · Quarter-Finals",
                        "detail": f"Finished #1 in {primary_standing.group.name}. You skip the Playoff Round.",
                        "group_name": primary_standing.group.name,
                        "rank": primary_standing.rank,
                    }
                if primary_standing.rank in (2, 3) and primary_standing.is_advancing:
                    return {
                        "code": "playoff_round_waiting",
                        "tone": "warning",
                        "label": "Qualified · Playoff Round",
                        "detail": f"Finished #{primary_standing.rank} in {primary_standing.group.name}. Playoff winner advances to Quarter-Finals.",
                        "group_name": primary_standing.group.name,
                        "rank": primary_standing.rank,
                    }
                if primary_standing.is_eliminated:
                    return {
                        "code": "eliminated",
                        "tone": "muted",
                        "label": "Eliminated",
                        "detail": f"Finished #{primary_standing.rank} in {primary_standing.group.name}.",
                        "group_name": primary_standing.group.name,
                        "rank": primary_standing.rank,
                    }
            if group_complete and primary_standing.is_advancing:
                return {
                    "code": "direct_knockout_waiting",
                    "tone": "success",
                    "label": "Directly Qualified · Knockout",
                    "detail": f"Finished #{primary_standing.rank} in {primary_standing.group.name}.",
                    "group_name": primary_standing.group.name,
                    "rank": primary_standing.rank,
                }
            if group_complete and play_in_enabled and primary_standing.rank == cfg["source_rank"]:
                return {
                    "code": "second_chance_pending",
                    "tone": "warning",
                    "label": f"Advancing to {cfg['name']}",
                    "detail": f"Finished #{primary_standing.rank} in {primary_standing.group.name}. Waiting for {cfg['name']} to open.",
                    "group_name": primary_standing.group.name,
                    "rank": primary_standing.rank,
                }
            return {
                "code": "group_stage",
                "tone": "info",
                "label": f"Group Stage · {primary_standing.group.name}",
                "detail": (
                    "1st advances directly to Quarter-Finals · 2nd & 3rd enter Playoff Round."
                    if playoff_cg
                    else (
                        f"Top {primary_standing.group.advancement_count} qualify directly · #{cfg['source_rank']} enters {cfg['name']}."
                        if play_in_enabled
                        else f"Top {primary_standing.group.advancement_count} advance to Knockout."
                    )
                ),
                "group_name": primary_standing.group.name,
                "rank": primary_standing.rank,
            }

        return None
