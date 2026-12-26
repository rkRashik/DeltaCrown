"""
TOC Standings / Leaderboards Service — Sprint 28.

Live standings with rank, W/L/D record, points, tiebreakers,
multi-stage views, historical snapshots, and qualification tracking.
"""

import logging
from datetime import datetime
from typing import Optional
from django.db.models import Q, F, Sum, Count, Case, When, IntegerField, Value
from django.utils import timezone

from apps.tournaments.models.tournament import Tournament
from apps.tournaments.models.match import Match

logger = logging.getLogger("toc.standings")


class TOCStandingsService:
    """All read operations for the Standings / Leaderboards tab."""

    @staticmethod
    def _sorted_group_rows(rows: list[dict]) -> list[dict]:
        def _num(value, default=0):
            try:
                return float(value)
            except (TypeError, ValueError):
                return float(default)

        return sorted(
            rows,
            key=lambda row: (
                # The persisted rank already applies the game's tiebreak order (head-to-head included).
                _num(row.get("rank"), 0) if _num(row.get("rank"), 0) > 0 else 10 ** 6,
                -_num(row.get("points"), 0),
                -_num(row.get("wins"), 0),
                -_num(row.get("goal_difference"), 0),
                -_num(row.get("goals_for"), 0),
                str(row.get("name") or "").lower(),
            ),
        )

    @staticmethod
    def _build_name_map(team_ids, user_ids, tournament):
        """Batch-resolve team/user names in 1-2 queries instead of N."""
        name_map = {}
        if team_ids:
            from apps.organizations.models.team import Team as OrgTeam
            for tid, tname in OrgTeam.objects.filter(id__in=team_ids).values_list("id", "name"):
                name_map[("team", tid)] = tname or f"Team #{tid}"
        if user_ids:
            from django.contrib.auth import get_user_model
            User = get_user_model()
            for uid, uname in User.objects.filter(id__in=user_ids).values_list("id", "username"):
                name_map[("user", uid)] = uname or f"Player #{uid}"
        # The same names as in matches and on the event page, not the account names.
        from apps.tournaments.services.participant_identity import ParticipantIdentityService
        for kind, ids in (("team", team_ids), ("user", user_ids)):
            for pid, name in (ParticipantIdentityService.names(tournament, ids) if ids else {}).items():
                name_map[(kind, pid)] = name
        return name_map

    @staticmethod
    def _batch_recent_form(tournament, participant_ids, limit=5):
        """Batch-fetch recent form for all participants in 1 query."""
        if not participant_ids:
            return {}
        matches = (
            Match.objects.filter(
                tournament=tournament,
                state="completed",
                is_deleted=False,
            )
            .filter(Q(participant1_id__in=participant_ids) | Q(participant2_id__in=participant_ids))
            .order_by("-completed_at")
            .values("participant1_id", "participant2_id", "winner_id")
        )
        # Collect per-participant results (capped at limit)
        form_map = {pid: [] for pid in participant_ids}
        for m in matches:
            for pid in (m["participant1_id"], m["participant2_id"]):
                if pid in form_map and len(form_map[pid]) < limit:
                    if m["winner_id"] == pid:
                        form_map[pid].append("W")
                    elif m["winner_id"] is None:
                        form_map[pid].append("D")
                    else:
                        form_map[pid].append("L")
        return form_map

    @staticmethod
    def get_standings(tournament: Tournament, group_id: str = "", stage: str = "") -> dict:
        """Return full standings data for the tournament."""
        from apps.tournaments.models.group import Group, GroupStanding, GroupStage
        from apps.tournaments.services.group_stage_service import GroupStageService

        groups = Group.objects.filter(tournament=tournament, is_deleted=False).order_by("display_order", "name")
        if group_id:
            groups = groups.filter(id=group_id)

        stages = GroupStage.objects.filter(tournament=tournament).values("id", "name", "format", "state")
        stage_list = list(stages)

        # Collect all standings first to batch-resolve names and form
        all_standings_by_group = {}
        all_team_ids = set()
        all_user_ids = set()
        all_participant_ids = set()
        for g in groups:
            standings = list(
                GroupStanding.objects.filter(group=g, is_deleted=False)
                .order_by("rank")
                .values(
                    "id", "rank", "team_id", "user_id",
                    "matches_played", "matches_won", "matches_drawn", "matches_lost",
                    "points", "goals_for", "goals_against", "goal_difference",
                    "rounds_won", "rounds_lost", "round_difference",
                    "total_kills", "total_deaths", "placement_points",
                    "average_placement", "total_assists", "kda_ratio",
                    "total_score", "game_stats",
                    "is_advancing", "is_eliminated",
                )
            )
            all_standings_by_group[g] = standings
            for s in standings:
                if s["team_id"]:
                    all_team_ids.add(s["team_id"])
                    all_participant_ids.add(s["team_id"])
                elif s["user_id"]:
                    all_user_ids.add(s["user_id"])
                    all_participant_ids.add(s["user_id"])

        # Batch resolve names (1-2 queries)
        name_map = TOCStandingsService._build_name_map(all_team_ids, all_user_ids, tournament)
        from apps.tournaments.services.participant_identity import ParticipantIdentityService
        faces = ParticipantIdentityService.for_match_participants(tournament, all_participant_ids)
        from apps.tournaments.services.play_in_stage_service import (
            get_play_in_config,
            is_play_in_enabled,
            is_play_in_group,
        )
        play_in_active = is_play_in_enabled(tournament)
        play_in_cfg = get_play_in_config(tournament)

        group_standings = []
        for g, standings in all_standings_by_group.items():
            # Scope recent form strictly to matches inside THIS group so Stage 1 results
            # never leak into Stage 2 (Second Chance Group) form.
            g_pids = [s["team_id"] or s["user_id"] for s in standings if (s["team_id"] or s["user_id"])]
            form_map = {pid: [] for pid in g_pids}
            if g_pids:
                g_matches = (
                    Match.objects.filter(
                        tournament=tournament,
                        bracket__isnull=True,
                        state="completed",
                        is_deleted=False,
                    )
                    .filter(Q(lobby_info__group_id=g.id) | Q(lobby_info__group_id=str(g.id)))
                    .order_by("-completed_at")
                    .values("participant1_id", "participant2_id", "winner_id")
                )
                for m in g_matches:
                    for pid in (m["participant1_id"], m["participant2_id"]):
                        if pid in form_map and len(form_map[pid]) < 5:
                            if m["winner_id"] == pid:
                                form_map[pid].append("W")
                            elif m["winner_id"] is None:
                                form_map[pid].append("D")
                            else:
                                form_map[pid].append("L")

            g_is_play_in = is_play_in_group(g)
            from apps.tournaments.services.round_naming import is_playoff_cross_group_mode
            playoff_cg = is_playoff_cross_group_mode(tournament) and not g_is_play_in
            rows = []
            for s in standings:
                # Resolve display name from batch map
                if s["team_id"]:
                    name = name_map.get(("team", s["team_id"]), f"Team #{s['team_id']}")
                elif s["user_id"]:
                    name = name_map.get(("user", s["user_id"]), f"Player #{s['user_id']}")
                else:
                    name = "Unknown"

                pid = s["team_id"] or s["user_id"]
                win_rate = round(s["matches_won"] / s["matches_played"] * 100, 1) if s["matches_played"] > 0 else 0
                form = form_map.get(pid, [])
                if s["is_advancing"]:
                    if g_is_play_in:
                        q_zone = "qualified"
                    elif playoff_cg:
                        q_zone = "direct_qf" if s["rank"] == 1 else "playoff_round"
                    else:
                        q_zone = "direct_knockout"
                elif s["is_eliminated"]:
                    q_zone = "eliminated"
                elif (
                    play_in_active
                    and not g_is_play_in
                    and s["rank"] == play_in_cfg["source_rank"]
                    and s["matches_played"] > 0
                ):
                    q_zone = "second_chance"
                else:
                    q_zone = "active"

                rows.append({
                    "id": s["id"],
                    "rank": s["rank"],
                    "team_id": s["team_id"],
                    "user_id": s["user_id"],
                    "name": name,
                    "image": (faces.get(pid) or {}).get("image_url") or "",
                    "matches_played": s["matches_played"],
                    "wins": s["matches_won"],
                    "draws": s["matches_drawn"],
                    "losses": s["matches_lost"],
                    "points": s["points"],
                    "goals_for": s["goals_for"],
                    "goals_against": s["goals_against"],
                    "goal_difference": s["goal_difference"],
                    "rounds_won": s["rounds_won"],
                    "rounds_lost": s["rounds_lost"],
                    "round_difference": s["round_difference"],
                    "kills": s["total_kills"],
                    "deaths": s["total_deaths"],
                    "assists": s["total_assists"],
                    "kda": s["kda_ratio"],
                    "placement_points": s["placement_points"],
                    "avg_placement": s["average_placement"],
                    "total_score": s["total_score"],
                    "game_stats": s["game_stats"] or {},
                    "is_advancing": s["is_advancing"],
                    "is_eliminated": s["is_eliminated"],
                    "qualification_zone": q_zone,
                    "win_rate": win_rate,
                    "form": form,
                })

            qualify_count = 0 if tournament.format in (Tournament.ROUND_ROBIN, Tournament.BATTLE_ROYALE) else g.advancement_count or 0  # no next stage
            config = g.config or {}

            rows = TOCStandingsService._sorted_group_rows(rows)
            for idx, row in enumerate(rows, start=1):
                row["rank"] = idx

            group_standings.append({
                "group_id": g.id,
                "group_name": g.name,
                "stage_role": "play_in" if g_is_play_in else "primary",
                "qualify_count": qualify_count,
                "points_system": GroupStageService.points_system(tournament, config),
                "tiebreaker_rules": config.get("tiebreaker_rules", ["goal_difference", "goals_for", "head_to_head"]),
                "match_format": config.get("match_format", "bo1"),
                "standings": rows,
            })

        if not group_standings and tournament.format == Tournament.SWISS:
            swiss = TOCStandingsService._swiss_table(tournament)
            if swiss:
                group_standings.append(swiss)

        # Overall summary
        total_teams = sum(len(gs["standings"]) for gs in group_standings)
        total_advancing = sum(gs["qualify_count"] for gs in group_standings)
        match_agg = Match.objects.filter(tournament=tournament, is_deleted=False).aggregate(
            total=Count("id"),
            completed=Count("id", filter=Q(state="completed")),
        )
        total_matches = match_agg["total"]
        completed_matches = match_agg["completed"]
        completion_pct = round(completed_matches / total_matches * 100) if total_matches > 0 else 0

        # Determine leader: team/player with highest points across all groups
        leader = "-"
        best_pts = -1
        for gs in group_standings:
            for row in gs["standings"]:
                if row["points"] > best_pts:
                    best_pts = row["points"]
                    leader = row["name"]

        # Current tournament stage
        current_stage = None
        if hasattr(tournament, 'get_current_stage'):
            current_stage = tournament.get_current_stage()

        # Knockout bracket standings — only relevant for formats that use a
        # Bracket tree.  Round Robin stores all results in GroupStanding rows,
        # so querying for a Bracket object would find any stale / legacy bracket
        # and incorrectly render a "Knockout Bracket" card on the standings tab.
        _bracket_formats = {
            Tournament.SINGLE_ELIM,
            Tournament.DOUBLE_ELIM,
            Tournament.GROUP_PLAYOFF,
        }
        if tournament.format in _bracket_formats:
            bracket_standings = TOCStandingsService._get_bracket_standings(tournament, group_standings)
        else:
            bracket_standings = None

        # Last card: the group leader means little once the knockout runs, so show the round in
        # play (or the champion) instead.
        focus_label, focus_value = "Current Leader", leader
        if bracket_standings and bracket_standings.get("champion"):
            focus_label, focus_value = "Champion", bracket_standings["champion"]
        elif bracket_standings and bracket_standings.get("current_round"):
            focus_label, focus_value = "Now Playing", bracket_standings["current_round"]

        return {
            "groups": group_standings,
            "stages": stage_list,
            "current_stage": current_stage,
            "bracket_standings": bracket_standings,
            "summary": {
                "total_teams": total_teams,
                "total_groups": len(group_standings),
                "advancing": total_advancing,
                "total_matches": total_matches,
                "completed_matches": completed_matches,
                "completion_pct": completion_pct,
                "leader": leader,
                "focus_label": focus_label,
                "focus_value": focus_value,
                "unit_label": "Teams" if tournament.participation_type != "solo" else "Players",
            },
        }

    @staticmethod
    def _swiss_table(tournament: Tournament) -> Optional[dict]:
        """Swiss keeps its table in the Swiss bracket, not in groups: show it as one table (score = wins)."""
        from apps.tournaments.models.bracket import Bracket
        from apps.tournaments.services.swiss_service import SwissService
        bracket = Bracket.objects.filter(tournament=tournament, format=Bracket.SWISS).first()
        if bracket is None:
            return None
        rows_in = SwissService.get_standings(bracket)
        solo = tournament.participation_type == "solo"
        ids = {r.get("id") for r in rows_in if r.get("id")}
        name_map = TOCStandingsService._build_name_map(set() if solo else ids, ids if solo else set(), tournament)
        from apps.tournaments.services.participant_identity import ParticipantIdentityService
        faces = ParticipantIdentityService.for_match_participants(tournament, ids)
        rows = []
        for rank, r in enumerate(rows_in, start=1):
            pid, wins, losses = r.get("id"), r.get("wins", 0), r.get("losses", 0)
            played = wins + losses
            rows.append({
                "id": pid, "rank": rank, "team_id": None if solo else pid, "user_id": pid if solo else None,
                "name": name_map.get(("user" if solo else "team", pid), r.get("name") or f"#{pid}"),
                "image": (faces.get(pid) or {}).get("image_url") or "",
                "matches_played": played, "wins": wins, "draws": 0, "losses": losses, "points": wins,
                "goals_for": 0, "goals_against": 0, "goal_difference": 0, "rounds_won": 0, "rounds_lost": 0,
                "round_difference": 0, "kills": 0, "deaths": 0, "assists": 0, "kda": 0, "placement_points": 0,
                "avg_placement": 0, "total_score": 0, "game_stats": {"buchholz": r.get("buchholz", 0)},
                "is_advancing": False, "is_eliminated": False, "qualification_zone": "active",
                "win_rate": round(wins / played * 100, 1) if played else 0, "form": [],
            })
        if not rows:
            return None
        structure = bracket.bracket_structure or {}
        return {
            "group_id": "", "group_name": f"Swiss table · Round {structure.get('current_round', 1)} of {bracket.total_rounds}",
            "stage_role": "primary", "qualify_count": 0, "points_system": {"win": 1, "draw": 0, "loss": 0},
            "tiebreaker_rules": ["buchholz"], "match_format": "bo1", "standings": rows,
        }

    @staticmethod
    def _get_bracket_standings(tournament: Tournament, groups=()) -> Optional[dict]:
        """Knockout standings. Single elimination and Group + Playoff use the shared bracket model
        (same codes, names and seeds as Detail and Hub); byes are listed as players waiting in the
        next round, not as pending matches."""
        try:
            from apps.tournaments.services import bracket_view_model
            vm = bracket_view_model.build(tournament)
        except Exception:
            logger.exception("standings: bracket model failed for tournament %s", tournament.pk)
            vm = None
        data = (TOCStandingsService._bracket_standings_from_model(tournament, vm) if vm
                else TOCStandingsService._legacy_bracket_standings(tournament))
        if data:
            from apps.tournaments.services import knockout_places
            data.update(knockout_places.build(tournament, groups, vm) or {})
        return data

    @staticmethod
    def _bracket_standings_from_model(tournament: Tournament, vm: dict) -> dict:
        def side(p):
            if p.get("name"):
                return f"{p['name']} ({p['seed']})" if p.get("seed") else p["name"]
            return p.get("tbd") or "To be decided"

        state_word = {"ft": "completed", "live": "live", "review": "pending_result", "up": "scheduled", "tba": "waiting"}
        rounds, total, done, current = [], 0, 0, ""
        for r in vm["rounds"]:
            matches, byes = [], []
            for it in r["items"]:
                if it["kind"] == "bye":
                    p = it.get("p") or {}
                    byes.append({"name": side(p), "note": it.get("note") or ""})
                    continue
                total += 1
                done += it["state"] == "ft"
                matches.append({
                    "code": it.get("code") or "",
                    "match_id": it.get("mid"),
                    "participant1_name": side(it["a"]),
                    "participant2_name": side(it["b"]),
                    "score1": it.get("sa"), "score2": it.get("sb"),
                    "winner": "p1" if it.get("win") == 1 else "p2" if it.get("win") == 2 else "",
                    "match_state": state_word.get(it["state"], it["state"]),
                    "when": it.get("when") or "",
                    "next": it.get("next") or "",
                    "round_label": r["name"],
                })
            if not current and r["status"] in ("now", "live"):
                current = r["name"]
            rounds.append({"round": r["n"], "round_label": r["name"], "status": r["status"],
                           "matches": matches, "byes": byes})
        champion = (vm.get("champion") or {}).get("name") or ""
        return {
            "format": "single-elimination", "model": "tree",
            "total_rounds": len(rounds), "is_finalized": bool(champion),
            "rounds": rounds, "total_matches": total, "completed_matches": done,
            "completion_pct": round(done / total * 100) if total else 0,
            "current_round": current, "champion": champion,
        }

    @staticmethod
    def _legacy_bracket_standings(tournament: Tournament) -> Optional[dict]:
        """Node-by-node standings for brackets the shared model does not draw (double elimination)."""
        try:
            from apps.brackets.models import Bracket, BracketNode
        except ImportError:
            return None

        bracket = Bracket.objects.filter(tournament=tournament).first()
        if not bracket:
            return None

        nodes = (
            BracketNode.objects.filter(bracket=bracket)
            .select_related("match")
            .order_by("round_number", "match_number_in_round")
        )
        if not nodes.exists():
            return None

        # Collect all participant IDs for name resolution
        pid_set = set()
        for n in nodes:
            if n.participant1_id:
                pid_set.add(n.participant1_id)
            if n.participant2_id:
                pid_set.add(n.participant2_id)

        from apps.tournaments.services.participant_identity import ParticipantIdentityService
        name_map = ParticipantIdentityService.names(tournament, pid_set)

        rounds = {}
        for n in nodes:
            rn = n.round_number or 0
            if rn not in rounds:
                rounds[rn] = []
            match_obj = getattr(n, "match", None)
            rounds[rn].append({
                "node_id": n.id,
                "round_number": rn,
                "match_number": n.match_number_in_round,
                "participant1_id": n.participant1_id,
                "participant1_name": name_map.get(n.participant1_id, "To be decided") if n.participant1_id else "To be decided",
                "participant2_id": n.participant2_id,
                "participant2_name": name_map.get(n.participant2_id, "To be decided") if n.participant2_id else "To be decided",
                "winner_id": n.winner_id,
                "winner_name": name_map.get(n.winner_id, "") if n.winner_id else "",
                "is_bye": n.is_bye,
                "match_id": match_obj.id if match_obj else None,
                "match_state": match_obj.state if match_obj else None,
                "round_label": bracket.get_round_name(rn),
            })

        total_nodes = sum(len(ms) for ms in rounds.values())
        completed_nodes = sum(
            1 for ms in rounds.values() for m in ms if m["winner_id"]
        )

        return {
            "bracket_id": bracket.id,
            "format": bracket.format,
            "total_rounds": bracket.total_rounds,
            "is_finalized": bracket.is_finalized,
            "rounds": [
                {"round": rn, "round_label": bracket.get_round_name(rn), "matches": ms}
                for rn, ms in sorted(rounds.items())
            ],
            "total_matches": total_nodes,
            "completed_matches": completed_nodes,
            "completion_pct": round(completed_nodes / total_nodes * 100) if total_nodes > 0 else 0,
        }

    @staticmethod
    def _get_recent_form(tournament, participant_id, is_team=True, limit=5):
        """Get last N match results as W/L/D form string."""
        if not participant_id:
            return []
        field = "participant1_id" if is_team else "participant1_id"
        matches = (
            Match.objects.filter(
                tournament=tournament,
                state="completed",
            )
            .filter(Q(participant1_id=participant_id) | Q(participant2_id=participant_id))
            .order_by("-completed_at")[:limit]
        )
        form = []
        for m in matches:
            if m.winner_id == participant_id:
                form.append("W")
            elif m.winner_id is None:
                form.append("D")
            else:
                form.append("L")
        return form

    @staticmethod
    def get_standings_snapshot(tournament: Tournament, round_number: int = 0) -> dict:
        """Get standings as they were after a specific round."""
        result = TOCStandingsService.get_standings(tournament)
        if round_number <= 0:
            return result

        # Only this group's own, live group-stage results up to the round: no deleted matches,
        # no knockout matches, nothing from another group.
        from apps.tournaments.services.group_stage_service import GroupStageService
        for group in result["groups"]:
            gid = group.get("group_id")
            played = [
                m for m in Match.objects.filter(
                    tournament=tournament, state="completed", is_deleted=False,
                    bracket__isnull=True, round_number__lte=round_number,
                ).filter(Q(lobby_info__group_id=gid) | Q(lobby_info__group_id=str(gid)))
            ]
            ps = {"win": 3, "draw": 1, "loss": 0, **(group.get("points_system") or {})}
            for row in group["standings"]:
                pid = row["team_id"] or row["user_id"]
                wins = losses = draws = gf = ga = 0
                for m in played:
                    if pid not in (m.participant1_id, m.participant2_id):
                        continue
                    is_p1 = m.participant1_id == pid
                    if m.winner_id == pid:
                        wins += 1
                    elif m.winner_id is None:
                        draws += 1
                    else:
                        losses += 1
                    gf += (m.participant1_score if is_p1 else m.participant2_score) or 0
                    ga += (m.participant2_score if is_p1 else m.participant1_score) or 0
                row.update({
                    "matches_played": wins + draws + losses,
                    "wins": wins, "draws": draws, "losses": losses,
                    "points": wins * ps["win"] + draws * ps["draw"] + losses * ps["loss"],
                    "goals_for": gf, "goals_against": ga, "goal_difference": gf - ga,
                    "participant_id": pid, "goal_diff": gf - ga,
                })
            ordered, _tied = GroupStageService._order_group(
                group["standings"], played, GroupStageService.rules_for(tournament.game.slug), ps,
            )
            group["standings"] = ordered
            for i, row in enumerate(group["standings"], start=1):
                row["rank"] = i

        return result

    @staticmethod
    def get_qualification_tracker(tournament: Tournament) -> dict:
        """Track which teams qualify from groups to playoffs."""
        from apps.tournaments.models.group import Group, GroupStanding

        groups = list(Group.objects.filter(tournament=tournament, is_deleted=False))

        # Collect all participant IDs across all groups for batch name resolution
        all_standings_by_group = {}
        all_team_ids = set()
        all_user_ids = set()
        for g in groups:
            standings = list(
                # The persisted rank already applies the game's tiebreak order and any organizer decision.
                GroupStanding.objects.filter(group=g, is_deleted=False).order_by("rank", "id").values("id", "team_id", "user_id", "points", "is_advancing", "is_eliminated")
            )
            all_standings_by_group[g] = standings
            for s in standings:
                if s["team_id"]:
                    all_team_ids.add(s["team_id"])
                elif s["user_id"]:
                    all_user_ids.add(s["user_id"])

        name_map = TOCStandingsService._build_name_map(all_team_ids, all_user_ids, tournament)

        tracker = []
        for g in groups:
            standings = all_standings_by_group[g]
            adv_count = g.advancement_count or 0
            rows = []
            qualified = []
            for idx, s in enumerate(standings, start=1):
                if s["team_id"]:
                    name = name_map.get(("team", s["team_id"]), f"Team #{s['team_id']}")
                elif s["user_id"]:
                    name = name_map.get(("user", s["user_id"]), f"Player #{s['user_id']}")
                else:
                    name = "Unknown"

                qualifies = idx <= adv_count if adv_count > 0 else False
                rows.append({
                    "rank": idx,
                    "team_id": s["team_id"],
                    "user_id": s["user_id"],
                    "name": name,
                    "points": s["points"],
                    "qualifies": qualifies,
                    "is_advancing": s["is_advancing"],
                    "is_eliminated": s["is_eliminated"],
                })
                if qualifies or s["is_advancing"]:
                    qualified.append({"name": name, "rank": idx})

            tracker.append({
                "group_id": g.id,
                "group_name": g.name,
                "qualify_count": adv_count,
                "teams": rows,
                "qualified": qualified,
            })
        return {"groups": tracker}

    @staticmethod
    def export_standings(tournament: Tournament, format: str = "csv") -> list[dict]:
        """Export all standings as flat rows for CSV/image export."""
        data = TOCStandingsService.get_standings(tournament)
        rows = []
        for group in data["groups"]:
            for row in group["standings"]:
                rows.append({
                    "Group": group["group_name"],
                    "Rank": row["rank"],
                    "Team": row["name"],
                    "P": row["matches_played"],
                    "W": row["wins"],
                    "D": row["draws"],
                    "L": row["losses"],
                    "GF": row["goals_for"],
                    "GA": row["goals_against"],
                    "GD": row["goal_difference"],
                    "Pts": row["points"],
                    "Form": "".join(row["form"]),
                    "Status": "Advancing" if row["is_advancing"] else ("Eliminated" if row["is_eliminated"] else "Active"),
                })
        return rows
