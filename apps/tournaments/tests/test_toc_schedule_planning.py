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


@pytest.mark.django_db
def test_plan_fixture_saves_the_whole_knockout_with_third_place_in_local_time():
    from zoneinfo import ZoneInfo
    from apps.tournaments.services import bracket_view_model, knockout_plan

    t, org, playoff, kickoff = _groups_done("sched-fixture")
    zone = ZoneInfo(t.timezone_name or "Asia/Dhaka")
    slots = {x["code"]: x["node_id"] for x in TOCBracketsService.get_schedule(t)["planned_slots"]}
    day = timezone.localtime(kickoff, zone).date() + timedelta(days=1)
    at = lambda d, hm: f"{(day + timedelta(days=d)).isoformat()}T{hm}"
    p1 = playoff[0]
    items = [{"match_id": p1.id, "scheduled_time": at(-1, "23:30")}]
    items += [{"node_id": slots[f"QF{i}"], "scheduled_time": at(0, hm)} for i, hm in enumerate(["21:00", "21:30", "22:00", "22:30"], 1)]
    items += [{"node_id": slots["SF1"], "scheduled_time": at(1, "21:30")}, {"node_id": slots["SF2"], "scheduled_time": at(1, "22:15")},
              {"node_id": slots["Final"], "scheduled_time": at(2, "22:00")}, {"node_id": "third", "scheduled_time": at(2, "21:15")}]
    res = TOCBracketsService.plan_fixture(t, {"items": items, "third_place": True, "notify_participants": False}, org)
    assert res["matches_scheduled"] == 1 and res["slots_planned"] == 8

    t.refresh_from_db()
    p1.refresh_from_db()
    assert timezone.localtime(p1.scheduled_time, zone).strftime("%H:%M") == "23:30"
    plan = knockout_plan.planned_times(t)
    assert timezone.localtime(plan[slots["QF1"]], zone).strftime("%d %H:%M") == f"{day.day:02d} 21:00"
    assert timezone.localtime(knockout_plan.planned_third(t), zone).strftime("%H:%M") == "21:15"

    vm = bracket_view_model.build(t)
    qf = next(r for r in vm["rounds"] if r["name"] == "Quarter-finals")
    assert qf["items"][0]["when"].endswith("9:00 PM")
    assert vm["third"]["code"] == "Third place" and vm["third"]["a"] == {"tbd": "Loser of SF1"}
    assert vm["third"]["when"].endswith("9:15 PM")
    assert TOCBracketsService.get_schedule(t)["third_place"]["enabled"] is True


@pytest.mark.django_db
def test_plan_fixture_refuses_out_of_order_rounds_and_keeps_played_matches():
    t, org, playoff, kickoff = _groups_done("sched-fixture-guard")
    slots = {x["code"]: x["node_id"] for x in TOCBracketsService.get_schedule(t)["planned_slots"]}
    with pytest.raises(ValueError, match="order of the tournament rounds"):
        TOCBracketsService.plan_fixture(t, {"items": [{"node_id": slots["SF1"], "scheduled_time": kickoff.isoformat()}]}, org)
    with pytest.raises(ValueError, match="future"):
        TOCBracketsService.plan_fixture(t, {"items": [{"node_id": slots["QF1"], "scheduled_time": (timezone.now() - timedelta(hours=1)).isoformat()}]}, org)

    played = playoff[0]
    _complete_match(played, 2, 1)
    before = played.scheduled_time
    res = TOCBracketsService.plan_fixture(t, {"items": [{"match_id": played.id, "scheduled_time": (kickoff + timedelta(days=3)).isoformat()}]}, org)
    played.refresh_from_db()
    assert played.scheduled_time == before and res["skipped_started"]


@pytest.mark.django_db
def test_plan_fixture_schedules_group_matches_before_a_bracket_exists():
    t, org, players = _create_20_player_playoff_cg_tournament("sched-fixture-groups")
    TOCBracketsService.configure_groups(t, {"num_groups": 4, "group_size": 5, "format": "round_robin", "advancement_count": 3}, org)
    TOCBracketsService.draw_groups(t, {"method": "random", "notify_participants": False}, org)
    TOCBracketsService.generate_group_matches(t, {}, org)
    assert not Bracket.objects.filter(tournament=t).exists()
    first, second = list(Match.objects.filter(tournament=t, round_number=1, is_deleted=False).order_by('id')[:2])
    when = (timezone.now() + timedelta(days=2)).replace(second=0, microsecond=0)
    res = TOCBracketsService.plan_fixture(t, {"items": [
        {"match_id": first.id, "scheduled_time": when.isoformat()},
        {"match_id": second.id, "scheduled_time": (when + timedelta(minutes=30)).isoformat()},
    ], "notify_participants": False}, org)
    assert res["matches_scheduled"] == 2
    first.refresh_from_db(); second.refresh_from_db()
    assert first.scheduled_time == when and second.scheduled_time == when + timedelta(minutes=30)
    with pytest.raises(ValueError, match="knockout bracket"):
        TOCBracketsService.plan_fixture(t, {"items": [{"node_id": "third", "scheduled_time": when.isoformat()}]}, org)


@pytest.mark.django_db
def test_hub_fixtures_list_planned_knockout_slots_with_their_kickoff():
    from apps.tournaments.views.hub import _planned_knockout_rows
    t, org, playoff, kickoff = _groups_done("sched-hub-rows")
    qf_start = kickoff + timedelta(hours=3)
    TOCBracketsService.plan_round(t, {"phase_key": "ko:2", "start_time": qf_start.isoformat(), "gap_minutes": 30}, org)
    t.refresh_from_db()
    rows = _planned_knockout_rows(t)
    assert [r["match_code"] for r in rows] == ["QF1", "QF2", "QF3", "QF4", "SF1", "SF2", "Final"]
    qf1 = rows[0]
    assert qf1["is_planned"] and qf1["state"] == "scheduled" and qf1["stage"] == "knockout"
    assert qf1["scheduled_at"] == qf_start.isoformat()
    assert rows[4]["scheduled_at"] is None  # semi-finals not planned yet
