"""
End-to-End 20-Player Kickoff Format Verification (51 Matches Total).

Format under test:
  - Stage 1 (Group Stage): 20 players -> 4 groups (A-D) x 5 players -> single RR -> 40 matches
    - 1st in each group (A1, B1, C1, D1): Direct qualification to Quarter-Finals
    - 2nd & 3rd in each group: Qualify for Playoff Round (8 players)
    - 4th & 5th in each group: Eliminated (8 players)
  - Stage 2 (Playoff Round): 4 single-elimination matches
    - P1: A2 vs B3 -> Winner to QF3
    - P2: B2 vs A3 -> Winner to QF4
    - P3: C2 vs D3 -> Winner to QF1
    - P4: D2 vs C3 -> Winner to QF2
  - Quarter-Finals (4 matches):
    - QF1: A1 vs Winner P3
    - QF2: B1 vs Winner P4
    - QF3: C1 vs Winner P1
    - QF4: D1 vs Winner P2
  - Semi-Finals (2 matches):
    - SF1: Winner QF1 vs Winner QF2
    - SF2: Winner QF3 vs Winner QF4
  - Grand Final (1 match):
    - Winner SF1 vs Winner SF2
  - Total matches: 40 + 4 + 4 + 2 + 1 = 51 matches.
"""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.games.models import Game
from apps.tournaments.api.toc.brackets_service import TOCBracketsService
from apps.tournaments.api.toc.standings_service import TOCStandingsService
from apps.tournaments.consumers.group_draw_consumer import GroupDrawConsumer
from apps.tournaments.models import (
    Bracket,
    BracketNode,
    Group,
    GroupStage,
    GroupStanding,
    Match,
    PrizeTransaction,
    Registration,
    Tournament,
    TournamentResult,
)
from apps.tournaments.services.bracket_service import BracketService
from apps.tournaments.services.completion_pipeline import CompletionPipeline
from apps.tournaments.services.group_stage_service import GroupStageService
from apps.tournaments.services.payout_service import PayoutService
from apps.tournaments.services.play_in_stage_service import PlayInStageService
from apps.tournaments.services.rewards_read_model import TournamentRewardsReadModel
from apps.tournaments.services.tournament_service import TournamentService

User = get_user_model()


def _create_20_player_playoff_cg_tournament(slug="kickoff-20p-e2e"):
    game, _ = Game.objects.get_or_create(
        slug="efootball",
        defaults={
            "name": "eFootball",
            "display_name": "eFootball",
            "category": "SPORTS",
            "is_active": True,
        },
    )
    organizer = User.objects.create_user(
        username=f"org_{slug}",
        email=f"org_{slug}@example.com",
        password="test-password-123",
        is_staff=True,
    )
    now = timezone.now()
    tournament = Tournament.objects.create(
        name="OwnLobby eFootball Cup — Kickoff Test",
        slug=slug,
        game=game,
        organizer=organizer,
        format=Tournament.GROUP_PLAYOFF,
        participation_type=Tournament.SOLO,
        max_participants=20,
        min_participants=4,
        status=Tournament.LIVE,
        registration_start=now - timedelta(days=5),
        registration_end=now - timedelta(days=1),
        tournament_start=now,
        config={
            "points_system": {"win": 3, "draw": 1, "loss": 0},
            "knockout_config": {
                "format": "single-elimination",
                "seeding_method": "playoff_cross_group",
            },
            "prizes": {
                "currency": "BDT",
                "fiat_pool": 1500,
                "coin_pool": 1500,
                "placements": [
                    {"rank": 1, "title": "1st", "percent": 60, "fiat": 900, "coins": 900},
                    {"rank": 2, "title": "2nd", "percent": 30, "fiat": 450, "coins": 450},
                    {"rank": 3, "title": "3rd", "percent": 10, "fiat": 150, "coins": 150},
                ],
                "special_awards": [],
                "certificates_enabled": False,
            },
        },
    )
    players = []
    for i in range(1, 21):
        u = User.objects.create_user(
            username=f"p{i:02d}_{slug}",
            email=f"p{i:02d}_{slug}@example.com",
            password="test-password-123",
        )
        Registration.objects.create(
            tournament=tournament,
            user=u,
            status=Registration.CONFIRMED,
        )
        players.append(u)
    return tournament, organizer, players


def _complete_match(match: Match, p1_score: int, p2_score: int):
    match.participant1_score = p1_score
    match.participant2_score = p2_score
    if p1_score > p2_score:
        match.winner_id = match.participant1_id
        match.loser_id = match.participant2_id
    elif p2_score > p1_score:
        match.winner_id = match.participant2_id
        match.loser_id = match.participant1_id
    else:
        match.winner_id = None
        match.loser_id = None
    match.state = Match.COMPLETED
    match.completed_at = timezone.now()
    match.save()


@pytest.mark.django_db
def test_20_player_playoff_cross_group_51_matches_full_lifecycle():
    """Verify full 20-player -> 4x5 groups -> Playoff P1-P4 -> QF1-QF4 -> SF1-SF2 -> Final lifecycle."""
    tournament, organizer, players = _create_20_player_playoff_cg_tournament("e2e20")

    # Configure 4 groups of 5 players with top 3 advancing from group stage (1st direct QF, 2nd/3rd Playoff).
    TOCBracketsService.configure_groups(
        tournament,
        {"num_groups": 4, "group_size": 5, "format": "round_robin", "advancement_count": 3},
        organizer,
    )
    TOCBracketsService.draw_groups(
        tournament, {"method": "random", "notify_participants": False}, organizer
    )
    gen_res = TOCBracketsService.generate_group_matches(tournament, {}, organizer)
    assert gen_res["generated_matches"] == 40

    groups = list(
        Group.objects.filter(tournament=tournament, is_deleted=False).order_by("display_order", "id")
    )
    assert len(groups) == 4
    assert all(g.standings.filter(is_deleted=False).count() == 5 for g in groups)

    # Check Hub bracket endpoint exposes projected Playoff + QF path before matches finish
    client = APIClient()
    client.force_authenticate(user=players[0])
    hub_bk_pre = client.get(f"/tournaments/{tournament.slug}/hub/api/bracket/")
    assert hub_bk_pre.status_code == 200
    pre_json = hub_bk_pre.json()
    po_cg_ctx = pre_json["group_context"]["playoff_cross_group"]
    assert po_cg_ctx["enabled"] is True
    assert pre_json["group_context"]["projected_seeding_pairs"] == [
        {"p1_label": "A2", "p2_label": "B3", "code": "P1", "feeds_qf": "QF3"},
        {"p1_label": "B2", "p2_label": "A3", "code": "P2", "feeds_qf": "QF4"},
        {"p1_label": "C2", "p2_label": "D3", "code": "P3", "feeds_qf": "QF1"},
        {"p1_label": "D2", "p2_label": "C3", "code": "P4", "feeds_qf": "QF2"},
    ]

    # Play all 40 group matches deterministically (order inside each group gives clear 1st..5th)
    seeded_by_group = {}
    for g_idx, g in enumerate(groups):
        label = chr(65 + g_idx)
        ordered_pids = list(
            GroupStanding.objects.filter(group=g, is_deleted=False)
            .order_by("id")
            .values_list("user_id", flat=True)
        )
        assert len(ordered_pids) == 5
        strength = {pid: 5 - idx for idx, pid in enumerate(ordered_pids)}
        g_matches = list(
            Match.objects.filter(
                tournament=tournament, bracket__isnull=True, lobby_info__group_id=g.id, is_deleted=False
            )
        )
        assert len(g_matches) == 10
        for m in g_matches:
            if strength[m.participant1_id] > strength[m.participant2_id]:
                _complete_match(m, 3, 0)
            else:
                _complete_match(m, 0, 2)
        seeded_by_group[label] = ordered_pids  # [0]=1st, [1]=2nd, [2]=3rd, [3]=4th, [4]=5th

    stage = GroupStage.objects.get(tournament=tournament)
    GroupStageService.calculate_group_standings(stage.id, include_scored_data=False)

    # Verify group standings: 1st..3rd advancing, 4th..5th eliminated, and TOC zones match
    for g in groups:
        rows = list(GroupStanding.objects.filter(group=g, is_deleted=False).order_by("rank"))
        assert [r.matches_played for r in rows] == [4, 4, 4, 4, 4]
        assert [r.is_advancing for r in rows] == [True, True, True, False, False]
        assert [r.is_eliminated for r in rows] == [False, False, False, True, True]

    toc_standings = TOCStandingsService.get_standings(tournament)
    for g_tbl in toc_standings["groups"]:
        zones = [r["qualification_zone"] for r in g_tbl["standings"]]
        assert zones == ["direct_qf", "playoff_round", "playoff_round", "eliminated", "eliminated"]

    hub_standings = client.get(f"/tournaments/{tournament.slug}/hub/api/standings/").json()
    assert hub_standings["playoff_cross_group"] is True
    assert [r["qualification_zone"] for r in hub_standings["groups"][0]["standings"]] == [
        "direct_qf",
        "playoff_round",
        "playoff_round",
        "eliminated",
        "eliminated",
    ]

    # Verify participant status clarity (1st = direct_qf_waiting, 2nd/3rd = playoff_round_waiting, 4th = eliminated)
    assert PlayInStageService.get_participant_stage_status(tournament, seeded_by_group["A"][0])["code"] == "direct_qf_waiting"
    assert PlayInStageService.get_participant_stage_status(tournament, seeded_by_group["A"][1])["code"] == "playoff_round_waiting"
    assert PlayInStageService.get_participant_stage_status(tournament, seeded_by_group["A"][3])["code"] == "eliminated"

    # Transition to Knockout via TOCBracketsService (idempotent when signal auto-transitioned)
    client.force_authenticate(user=organizer)
    TOCBracketsService.generate_bracket(tournament, organizer, {"seeding_method": "group_standings"})
    bracket = Bracket.objects.get(tournament=tournament)
    assert bracket.total_rounds == 4
    assert bracket.total_matches == 11

    A1, A2, A3 = seeded_by_group["A"][0], seeded_by_group["A"][1], seeded_by_group["A"][2]
    B1, B2, B3 = seeded_by_group["B"][0], seeded_by_group["B"][1], seeded_by_group["B"][2]
    C1, C2, C3 = seeded_by_group["C"][0], seeded_by_group["C"][1], seeded_by_group["C"][2]
    D1, D2, D3 = seeded_by_group["D"][0], seeded_by_group["D"][1], seeded_by_group["D"][2]

    # Playoff Round (Round 1): ONLY 4 real matches (no BYE Match objects created)
    playoff_matches = list(
        Match.objects.filter(tournament=tournament, bracket=bracket, round_number=1, is_deleted=False).order_by("match_number")
    )
    assert len(playoff_matches) == 4
    po_pairs_by_mno = {m.match_number: (m.participant1_id, m.participant2_id) for m in playoff_matches}
    assert po_pairs_by_mno[6] == (A2, B3)  # P1
    assert po_pairs_by_mno[8] == (B2, A3)  # P2
    assert po_pairs_by_mno[2] == (C2, D3)  # P3
    assert po_pairs_by_mno[4] == (D2, C3)  # P4

    # Complete Playoff Round: choose P1 winner=A2, P2 winner=A3, P3 winner=D3, P4 winner=D2
    winner_targets = {6: A2, 8: A3, 2: D3, 4: D2}
    for m in playoff_matches:
        target = winner_targets[m.match_number]
        if m.participant1_id == target:
            _complete_match(m, 2, 1)
        else:
            _complete_match(m, 0, 1)
        BracketService.update_bracket_after_match(m)

    # Hub Bracket API must expose 4 rounds: Playoff Round (4), Quarterfinal (4), Semifinal (2), Grand Final (1)
    client.force_authenticate(user=players[0])
    hub_bk_live = client.get(f"/tournaments/{tournament.slug}/hub/api/bracket/").json()
    assert hub_bk_live["generated"] is True
    assert hub_bk_live["total_matches"] == 11
    assert [r["round_name"] for r in hub_bk_live["rounds"]] == [
        "Playoff Round",
        "Quarterfinal",
        "Semifinal",
        "Grand Final",
    ]
    assert [len(r["matches"]) for r in hub_bk_live["rounds"]] == [4, 4, 2, 1]
    assert {m.get("card_label") for m in hub_bk_live["rounds"][0]["matches"]} == {"P1", "P2", "P3", "P4"}

    # The shared Tree / Matches model follows the bracket tree: byes beside their Playoff feeder, QF1..QF4 in order.
    vm = hub_bk_live["view_model"]
    assert [r["name"] for r in vm["rounds"]] == ["Playoff Round", "Quarter-finals", "Semi-finals", "Final"]
    r1 = vm["rounds"][0]["items"]
    assert [i["kind"] for i in r1] == ["bye", "match"] * 4
    assert [i["p"]["seed"] for i in r1 if i["kind"] == "bye"] == ["A1", "B1", "C1", "D1"]
    assert [i["code"] for i in r1 if i["kind"] == "match"] == ["P3", "P4", "P1", "P2"]
    assert all(i["state"] == "ft" for i in r1 if i["kind"] == "match")
    p3 = r1[1]
    assert (p3["a"]["seed"], p3["b"]["seed"], p3["win"]) == ("C2", "D3", 2)
    assert p3["next"] == f"{p3['b']['name']} goes to QF1"
    qf = vm["rounds"][1]["items"]
    assert [i["code"] for i in qf] == ["QF1", "QF2", "QF3", "QF4"]
    assert (qf[0]["a"]["id"], qf[0]["b"]["id"]) == (A1, D3)
    assert vm["rounds"][2]["items"][0]["a"] == {"tbd": "Winner of QF1"}
    assert len(vm["edges"]) == 14 and vm["champion"] is None

    # Detail stage road follows the tree too: the Quarter-finals wait on byes but still show (TA-02).
    detail = client.get(f"/tournaments/{tournament.slug}/")
    assert [s["label"] for s in detail.context["dx"]["road"]] == [
        "Groups", "Playoff Round", "Quarter-finals", "Semi-finals", "Final"]
    # /bracket/ opens the Detail Bracket tab instead of the old standalone page (TA-01).
    assert client.get(f"/tournaments/{tournament.slug}/bracket/")["Location"].endswith("/#bracket")

    # Match Center names the match the way the bracket does (TA-06) and uses display names (TA-05).
    p3_page = client.get(f"/tournaments/{tournament.slug}/matches/{p3['mid']}/")
    assert p3_page.status_code == 200
    assert p3_page.context["match_core"]["code"] == "P3"
    assert p3_page.context["match_core"]["participant1_name"] == p3["a"]["name"]
    # Spectators count the QF/SF/Final slots that are still waiting for a winner (TA-11): 40 + 11.
    assert client.get(f"/tournaments/{tournament.slug}/spectate/").context["total_matches"] == 51

    # Quarter-Finals (Round 2): verify exact fixed pairings
    qf_matches = list(
        Match.objects.filter(tournament=tournament, bracket=bracket, round_number=2, is_deleted=False).order_by("match_number")
    )
    assert len(qf_matches) == 4
    qf_pairs = {m.match_number: (m.participant1_id, m.participant2_id) for m in qf_matches}
    assert qf_pairs[1] == (A1, D3)  # QF1: A1 vs Winner P3
    assert qf_pairs[2] == (B1, D2)  # QF2: B1 vs Winner P4
    assert qf_pairs[3] == (C1, A2)  # QF3: C1 vs Winner P1
    assert qf_pairs[4] == (D1, A3)  # QF4: D1 vs Winner P2

    # TOC serialized bracket hides the 4 R1 BYEs so Playoff Round has 4 cards (P3, P4, P1, P2)
    toc_bk = TOCBracketsService.get_bracket(tournament)
    assert toc_bk["bracket"]["seeding_mode"] == "playoff_cross_group"
    r1_nodes = [n for n in toc_bk["nodes"] if n["round_number"] == 1]
    assert len(r1_nodes) == 4
    assert {n["card_label"] for n in r1_nodes} == {"P1", "P2", "P3", "P4"}
    assert r1_nodes[0]["round_name"] == "Playoff Round"

    # Complete Quarter-Finals (all 4 group #1s win) -> SF1: A1 vs B1, SF2: C1 vs D1
    for m in qf_matches:
        _complete_match(m, 3, 1)
        BracketService.update_bracket_after_match(m)

    sf_matches = list(
        Match.objects.filter(tournament=tournament, bracket=bracket, round_number=3, is_deleted=False).order_by("match_number")
    )
    assert len(sf_matches) == 2
    assert (sf_matches[0].participant1_id, sf_matches[0].participant2_id) == (A1, B1)  # SF1: W-QF1 vs W-QF2
    assert (sf_matches[1].participant1_id, sf_matches[1].participant2_id) == (C1, D1)  # SF2: W-QF3 vs W-QF4

    for m in sf_matches:
        _complete_match(m, 2, 0)
        BracketService.update_bracket_after_match(m)

    # Grand Final: A1 vs C1
    final_matches = list(
        Match.objects.filter(tournament=tournament, bracket=bracket, round_number=4, is_deleted=False)
    )
    assert len(final_matches) == 1
    gf = final_matches[0]
    assert (gf.participant1_id, gf.participant2_id) == (A1, C1)
    _complete_match(gf, 4, 2)
    BracketService.update_bracket_after_match(gf)
    client.force_authenticate(user=players[0])
    final_vm = client.get(f"/tournaments/{tournament.slug}/hub/api/bracket/").json()["view_model"]
    assert final_vm["champion"]["id"] == A1
    assert [r["status"] for r in final_vm["rounds"]] == ["done"] * 4

    # Exact total match count: 40 (Groups) + 4 (Playoff) + 4 (QF) + 2 (SF) + 1 (Final) = 51!
    assert Match.objects.filter(tournament=tournament, is_deleted=False).count() == 51

    # Tournament completes cleanly with A1 champion and C1 runner-up (no fake 3rd place)
    tournament.refresh_from_db()
    assert tournament.status == Tournament.COMPLETED
    report = CompletionPipeline.run(tournament.id, skip_certificates=True, skip_notifications=True)
    assert report.errors == []

    res = TournamentResult.objects.filter(tournament=tournament, is_deleted=False).first()
    assert res is not None
    assert res.winner.user_id == A1
    assert res.runner_up.user_id == C1
    assert res.third_place_id is None

    # Rewards & placements without third-place match: 1st & 2nd ready, 3rd blocked safely (no bronze button!)
    toc_prizes = TournamentRewardsReadModel.toc_payload(tournament, user=organizer)
    pub_prizes = TournamentRewardsReadModel.public_payload(tournament)
    assert [row["team_name"] for row in pub_prizes["standings"]] == [
        res.winner.user.username,
        res.runner_up.user.username,
    ]
    assert toc_prizes["operations"]["status"]["placement_resolution"]["can_create_third_place_match"] is False
    assert pub_prizes["result_status"]["placement_resolution"]["can_create_third_place_match"] is False
    rank3_pub = next(r for r in pub_prizes["placements"] if r["rank"] == 3)
    assert rank3_pub["winner"] is None
    assert rank3_pub["payout_blocked"] is True

    # Only 1st & 2nd PrizeTransactions auto-created (never arbitrary SF loser for 3rd)
    tx_placements = set(
        PrizeTransaction.objects.filter(tournament=tournament).values_list("placement", flat=True)
    )
    assert tx_placements == {PrizeTransaction.Placement.FIRST, PrizeTransaction.Placement.SECOND}

    # Organizer can optionally manually assign 3rd place via TOC endpoint without creating a 52nd match
    sf_loser = Registration.objects.get(tournament=tournament, user_id=B1)
    client.force_authenticate(user=organizer)
    assign_resp = client.post(
        f"/api/toc/{tournament.slug}/prizes/placements/assign/",
        {"rank": 3, "recipient_id": sf_loser.id},
        format="json",
    )
    assert assign_resp.status_code == 200
    assert Match.objects.filter(tournament=tournament, is_deleted=False).count() == 51
    tx_placements_after = set(
        PrizeTransaction.objects.filter(tournament=tournament).values_list("placement", flat=True)
    )
    assert tx_placements_after == {
        PrizeTransaction.Placement.FIRST,
        PrizeTransaction.Placement.SECOND,
        PrizeTransaction.Placement.THIRD,
    }


@pytest.mark.django_db(transaction=True)
def test_unstarted_draw_session_reconciles_stale_advancement_count():
    """Stale cached draw_session with 4 advancers auto-reconciles to 3 when unstarted (drawn_count==0)."""
    from asgiref.sync import async_to_sync
    from django.core.cache import cache

    tournament, organizer, _players = _create_20_player_playoff_cg_tournament("stale20")
    GroupStageService.configure_groups(
        tournament_id=tournament.id,
        num_groups=4,
        match_format="round_robin",
        advancement_count=3,
    )
    GroupStage.objects.create(
        tournament=tournament,
        name="Group Stage",
        num_groups=4,
        group_size=5,
        advancement_count_per_group=3,
    )
    Group.objects.filter(tournament=tournament, is_deleted=False).update(max_participants=5, advancement_count=3)

    stale_session = {
        "tournament_id": tournament.id,
        "groups": ["A", "B", "C", "D"],
        "groups_info": [
            {"id": g.id, "name": g.name.split()[-1], "full_name": g.name, "max_participants": 5, "advancement_count": 4}
            for g in Group.objects.filter(tournament=tournament, is_deleted=False).order_by("display_order")
        ],
        "group_size": 5,
        "assignments": {"A": [], "B": [], "C": [], "D": []},
        "draw_log": [],
        "drawn_count": 0,
        "total": 20,
        "queue": [],
        "finalized": False,
    }
    cache.set(f"draw_session:{tournament.id}", stale_session, 300)
    try:
        consumer = GroupDrawConsumer()
        consumer.tournament_id = tournament.id
        consumer.user = organizer
        consumer.is_org = True
        sent = []

        async def _capture(payload, close=False):
            sent.append(payload)

        consumer.send_json = _capture
        async_to_sync(consumer._send_snapshot)()

        assert len(sent) == 1
        snap = sent[0]["session"]
        assert snap["advancement"] == {"A": 3, "B": 3, "C": 3, "D": 3}
        assert snap["group_size"] == 5
        assert snap["total"] == 20
        ceremony_fmt = sent[0]["ceremony"]["context"]["format"]
        assert ceremony_fmt["playoff_cross_group"] is True
        assert ceremony_fmt["total_matches"] == 51
        assert ceremony_fmt["direct_per_group"] == 1
    finally:
        cache.delete(f"draw_session:{tournament.id}")


@pytest.mark.django_db
def test_public_detail_renders_pre_bracket_and_match_center_for_kickoff(client):
    User = get_user_model()
    organizer = User.objects.create_user(
        username="kickoff-detail-org",
        email="kickoff-detail-org@example.com",
        password="pass",
    )
    game, _ = Game.objects.get_or_create(
        slug="efootball-kickoff-detail-qa",
        defaults={"name": "eFootball", "display_name": "eFootball", "is_active": True},
    )
    now = timezone.now()
    tournament = Tournament.objects.create(
        name="Kickoff Detail QA",
        slug="kickoff-detail-qa",
        organizer=organizer,
        game=game,
        format=Tournament.GROUP_PLAYOFF,
        participation_type=Tournament.SOLO,
        max_participants=20,
        status=Tournament.LIVE,
        registration_start=now - timedelta(days=2),
        registration_end=now - timedelta(hours=2),
        tournament_start=now + timedelta(hours=2),
        config={
            "knockout_config": {"seeding_method": "playoff_cross_group"},
            "play_in_stage": {"enabled": False},
        },
    )
    stage = GroupStage.objects.create(
        tournament=tournament,
        name="Group Stage",
        num_groups=4,
        group_size=5,
        format="round_robin",
        advancement_count_per_group=3,
        state="active",
    )
    for idx, letter in enumerate(["A", "B", "C", "D"]):
        Group.objects.create(
            tournament=tournament,
            name=f"Group {letter}",
            display_order=idx + 1,
            max_participants=5,
            advancement_count=3,
        )

    Match.objects.create(
        tournament=tournament,
        round_number=1,
        match_number=1,
        participant1_id=501,
        participant1_name="VeryLongParticipantAlphaName",
        participant2_id=502,
        participant2_name="VeryLongParticipantBetaName",
        state=Match.SCHEDULED,
        scheduled_time=now + timedelta(hours=3),
    )

    resp = client.get(f"/tournaments/{tournament.slug}/")
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")
    assert "Knockout path" in html
    assert "dx-bk__col" in html
    assert "Playoff Round" in html
    assert "quarter-finals" in html.lower()
    assert "Grand Final" in html
    assert "VeryLongParticipantAlphaName" in html
    assert "â€" not in html


@pytest.mark.django_db(transaction=True)
def test_random_group_fill_and_projected_bracket_ceremony_context():
    from asgiref.sync import async_to_sync

    User = get_user_model()
    organizer = User.objects.create_user(
        username="kickoff-rand-org",
        email="kickoff-rand-org@example.com",
        password="pass",
    )
    game, _ = Game.objects.get_or_create(
        slug="efootball-kickoff-rand-qa",
        defaults={"name": "eFootball", "display_name": "eFootball", "is_active": True},
    )
    now = timezone.now()
    tournament = Tournament.objects.create(
        name="Kickoff Random Draw QA",
        slug="kickoff-rand-qa",
        organizer=organizer,
        game=game,
        format=Tournament.GROUP_PLAYOFF,
        participation_type=Tournament.SOLO,
        max_participants=20,
        status=Tournament.LIVE,
        registration_start=now - timedelta(days=2),
        registration_end=now - timedelta(hours=2),
        tournament_start=now + timedelta(hours=2),
        config={
            "knockout_config": {"seeding_method": "playoff_cross_group"},
            "play_in_stage": {"enabled": False},
            "ceremony_copy": {"opening_title": "Grand Kickoff Live", "closing_note": "Matches start 9 PM BST"},
        },
    )
    GroupStage.objects.create(
        tournament=tournament,
        name="Group Stage",
        num_groups=4,
        group_size=5,
        format="round_robin",
        advancement_count_per_group=3,
        state="pending",
    )
    for idx, letter in enumerate(["A", "B", "C", "D"]):
        Group.objects.create(
            tournament=tournament,
            name=f"Group {letter}",
            display_order=idx + 1,
            max_participants=5,
            advancement_count=3,
        )

    consumer = GroupDrawConsumer()
    consumer.tournament_id = tournament.id
    consumer.user = organizer
    consumer.is_org = True

    session = {
        "groups": ["A", "B", "C", "D"],
        "group_size": 5,
        "assignments": {"A": [], "B": [], "C": [], "D": []},
        "next_group_index": 0,
    }
    picked_order = []
    for i in range(20):
        g = consumer._pick_target_group(session, "random", player={"user_id": i + 1})
        assert g in ("A", "B", "C", "D")
        session["assignments"][g].append({"user_id": i + 1})
        picked_order.append(g)

    assert all(len(session["assignments"][g]) == 5 for g in ("A", "B", "C", "D"))
    assert consumer._pick_target_group(session, "random") is None

    ceremony = async_to_sync(consumer._build_ceremony_payload)()
    ctx = ceremony["context"]
    assert ctx["ceremony_copy"]["opening_title"] == "Grand Kickoff Live"
    assert ctx["ceremony_copy"]["closing_note"] == "Matches start 9 PM BST"
    pb = ctx["projected_bracket"]
    assert [r["label"] for r in pb] == ["Playoff Round", "Quarter-Finals", "Semi-Finals", "Grand Final"]
    assert len(pb[0]["matches"]) == 4
    assert pb[0]["matches"][0]["code"] == "P3"
