"""TOC Schedule by stage: group rounds and knockout rounds never share a bucket, later knockout
rounds can be planned before their matches exist, and played matches never move."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.tournaments.api.toc.brackets_service import TOCBracketsService
from apps.tournaments.models import Match
from apps.tournaments.models.bracket import Bracket, BracketNode
from apps.tournaments.models.group import Group, GroupStage, GroupStanding
from apps.tournaments.services.bracket_service import BracketService
from apps.tournaments.services.group_stage_service import GroupStageService
from apps.tournaments.tests.test_playoff_cross_group_e2e import (
    _complete_match,
    _create_20_player_playoff_cg_tournament,
)


def _groups_done(slug):
    """Group + Playoff event with every group match played and the knockout drawn."""
    t, org, players = _create_20_player_playoff_cg_tournament(slug)
    TOCBracketsService.configure_groups(t, {"num_groups": 4, "group_size": 5, "format": "round_robin", "advancement_count": 3}, org)
    TOCBracketsService.draw_groups(t, {"method": "random", "notify_participants": False}, org)
    TOCBracketsService.generate_group_matches(t, {}, org)
    for g in Group.objects.filter(tournament=t, is_deleted=False):
        pids = list(GroupStanding.objects.filter(group=g, is_deleted=False).order_by('id').values_list('user_id', flat=True))
        strength = {pid: 5 - i for i, pid in enumerate(pids)}
        for m in Match.objects.filter(tournament=t, bracket__isnull=True, lobby_info__group_id=g.id, is_deleted=False):
            _complete_match(m, 3, 0) if strength[m.participant1_id] > strength[m.participant2_id] else _complete_match(m, 0, 2)
    GroupStageService.calculate_group_standings(GroupStage.objects.get(tournament=t).id, include_scored_data=False)
    TOCBracketsService.generate_bracket(t, org, {"seeding_method": "group_standings"})
    kickoff = timezone.now() + timedelta(days=1)
    playoff = list(Match.objects.filter(tournament=t, bracket__isnull=False, round_number=1, is_deleted=False).order_by('match_number'))
    for i, m in enumerate(playoff):
        m.scheduled_time = kickoff + timedelta(minutes=30 * i)
        m.save(update_fields=['scheduled_time'])
    t.refresh_from_db()
    return t, org, playoff, kickoff


@pytest.mark.django_db
def test_schedule_lists_group_and_knockout_rounds_apart_with_waiting_slots():
    t, org, playoff, _ = _groups_done("sched-phases")
    data = TOCBracketsService.get_schedule(t)
    phases = [(p["key"], p["label"], p["status"]) for p in data["phases"]]
    assert phases[:5] == [(f"grp:{n}", f"Group stage · Round {n}", "done") for n in range(1, 6)]
    assert phases[5:] == [("ko:1", "Playoff Round", "current"), ("ko:2", "Quarter-finals", "upcoming"),
                          ("ko:3", "Semi-finals", "upcoming"), ("ko:4", "Final", "upcoming")]
    playoff_rows = [m for m in data["matches"] if m["phase_key"] == "ko:1"]
    assert sorted(m["code"] for m in playoff_rows) == ["P1", "P2", "P3", "P4"]
    slots = data["planned_slots"]
    assert [x["code"] for x in slots] == ["QF1", "QF2", "QF3", "QF4", "SF1", "SF2", "Final"]
    assert slots[0]["side_b"] == "Winner of P3" and slots[0]["side_a"].endswith("(A1)")


@pytest.mark.django_db
def test_plan_round_times_waiting_slots_and_the_match_takes_it_when_created():
    t, org, playoff, kickoff = _groups_done("sched-plan")
    qf_start = kickoff + timedelta(hours=3)
    res = TOCBracketsService.plan_round(t, {"phase_key": "ko:2", "start_time": qf_start.isoformat(), "gap_minutes": 30}, org)
    assert res["slots_planned"] == 4 and res["matches_scheduled"] == 0
    t.refresh_from_db()
    slots = {x["code"]: x for x in TOCBracketsService.get_schedule(t)["planned_slots"]}
    assert slots["QF1"]["planned_time"] == qf_start.isoformat()
    assert slots["QF4"]["planned_time"] == (qf_start + timedelta(minutes=90)).isoformat()

    # P3 feeds QF1: once it is played the QF1 match exists and carries the planned kick-off.
    qf1_node = BracketNode.objects.get(id=slots["QF1"]["node_id"])
    feeder = BracketNode.objects.get(parent_node=qf1_node, is_bye=False)
    _complete_match(feeder.match, 2, 0)
    BracketService.update_bracket_after_match(feeder.match)
    qf1_node.refresh_from_db()
    assert qf1_node.match is not None
    assert qf1_node.match.scheduled_time == qf_start
    t.refresh_from_db()
    assert str(qf1_node.id) not in (t.config.get("knockout_plan") or {})


@pytest.mark.django_db
def test_planned_slot_must_follow_round_order():
    t, org, playoff, kickoff = _groups_done("sched-order")
    with pytest.raises(ValueError, match="order of the tournament rounds"):
        TOCBracketsService.plan_round(t, {"phase_key": "ko:2", "start_time": kickoff.isoformat(), "gap_minutes": 30}, org)
    TOCBracketsService.plan_round(t, {"phase_key": "ko:2", "start_time": (kickoff + timedelta(hours=3)).isoformat(), "gap_minutes": 30}, org)
    t.refresh_from_db()
    final = next(x for x in TOCBracketsService.get_schedule(t)["planned_slots"] if x["code"] == "Final")
    with pytest.raises(ValueError, match="order of the tournament rounds"):
        TOCBracketsService.plan_slot(t, {"node_id": final["node_id"], "scheduled_time": (kickoff + timedelta(hours=3)).isoformat()}, org)
    later = kickoff + timedelta(days=2)
    assert TOCBracketsService.plan_slot(t, {"node_id": final["node_id"], "scheduled_time": later.isoformat()}, org)["planned_time"] == later.isoformat()
    assert TOCBracketsService.plan_slot(t, {"node_id": final["node_id"], "scheduled_time": None}, org)["planned_time"] is None


@pytest.mark.django_db
def test_plan_round_never_moves_played_matches():
    t, org, playoff, kickoff = _groups_done("sched-played")
    _complete_match(playoff[0], 1, 0)
    played_at = Match.objects.get(pk=playoff[0].pk).scheduled_time
    group_times = dict(Match.objects.filter(tournament=t, bracket__isnull=True).values_list('id', 'scheduled_time'))
    new_start = kickoff + timedelta(hours=1)
    res = TOCBracketsService.plan_round(t, {"phase_key": "ko:1", "start_time": new_start.isoformat(), "gap_minutes": 20}, org)
    assert res["matches_scheduled"] == 3
    assert Match.objects.get(pk=playoff[0].pk).scheduled_time == played_at
    assert dict(Match.objects.filter(tournament=t, bracket__isnull=True).values_list('id', 'scheduled_time')) == group_times
    assert Bracket.objects.filter(tournament=t).exists()
