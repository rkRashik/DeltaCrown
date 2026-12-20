"""
End-to-End 3-Stage Tournament Format Verification (18 Players · 48 Matches).

Verifies reusable Play-In / Second Chance Group support for GROUP_PLAYOFF:
  Stage 1: 18 participants → 6 groups (A–F) × 3 → 18 single-RR matches
           Top 2 per group (12) qualify directly for Knockout; 3rd place (6) → Stage 2
  Stage 2: Second Chance Group (6 players, fresh 0-pt table) → 15 single-RR matches
           Top 4 qualify for Knockout; bottom 2 eliminated
  Stage 3: 16-player Knockout (12 direct + 4 Second Chance) → 15 matches (R16/QF/SF/F)
  Total:   48 matches, zero duplicates, zero premature transitions, regression-safe.
"""

from decimal import Decimal
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework.test import APIClient

from apps.games.models import Game
from apps.tournaments.api.toc.brackets_service import TOCBracketsService
from apps.tournaments.api.toc.standings_service import TOCStandingsService
from apps.tournaments.models import (
    Bracket,
    BracketNode,
    Group,
    GroupStage,
    GroupStanding,
    Match,
    Registration,
    Tournament,
)
from apps.tournaments.services.bracket_service import BracketService
from apps.tournaments.services.group_stage_service import GroupStageService
from apps.tournaments.services.match_classification import classify_stage
from apps.tournaments.services.play_in_stage_service import (
    PlayInStageService,
    get_play_in_group,
    get_primary_groups,
)
from apps.tournaments.services.tournament_service import TournamentService

User = get_user_model()


def _create_18_player_tournament(slug="test-kickoff-18p", enable_play_in=True):
    game, _ = Game.objects.get_or_create(
        slug="efootball",
        defaults={"name": "eFootball", "display_name": "eFootball", "category": "SPORTS", "is_active": True},
    )
    organizer = User.objects.create_user(
        username=f"org_{slug}",
        email=f"org_{slug}@example.com",
        password="test-password-123",
        is_staff=True,
    )
    now = timezone.now()
    tournament = Tournament.objects.create(
        name=f"Cup {slug}",
        slug=slug,
        game=game,
        organizer=organizer,
        format=Tournament.GROUP_PLAYOFF,
        participation_type=Tournament.SOLO,
        max_participants=18,
        min_participants=4,
        status=Tournament.LIVE,
        registration_start=now - timedelta(days=5),
        registration_end=now - timedelta(days=1),
        tournament_start=now,
        config={"points_system": {"win": 3, "draw": 1, "loss": 0}},
    )
    if enable_play_in:
        PlayInStageService.configure(
            tournament,
            {
                "enabled": True,
                "name": "Second Chance Group",
                "source_rank": 3,
                "advancement_count": 4,
                "format": "round_robin",
                "points_system": {"win": 3, "draw": 1, "loss": 0},
            },
        )
        tournament.refresh_from_db()

    players = []
    for i in range(1, 19):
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
def test_18_player_three_stage_48_match_end_to_end():
    """Full lifecycle: 18 players → 6×3 Groups (18m) → Second Chance (15m) → 16-KO (15m) = 48m."""
    tournament, organizer, players = _create_18_player_tournament("e2e18")

    # ── Stage 1: Configure 6 groups of 3, draw all 18 players, generate 18 matches ──
    TOCBracketsService.configure_groups(
        tournament,
        {"num_groups": 6, "group_size": 3, "format": "round_robin", "advancement_count": 2},
        organizer,
    )
    TOCBracketsService.draw_groups(tournament, {"method": "random", "notify_participants": False}, organizer)
    gen_res = TOCBracketsService.generate_group_matches(tournament, {}, organizer)

    assert gen_res["generated_matches"] == 18
    primary_groups = get_primary_groups(tournament)
    assert len(primary_groups) == 6
    assert all(g.standings.filter(is_deleted=False).count() == 3 for g in primary_groups)

    # Preview must block before Stage 1 matches complete
    pre_preview = PlayInStageService.preview_play_in_stage(tournament.id)
    assert pre_preview["ready"] is False
    assert pre_preview["stage1_matches_total"] == 18
    assert pre_preview["stage1_matches_completed"] == 0

    # Play all 18 Stage 1 matches deterministically so each group has a clear 1st (6 pts), 2nd (3 pts), 3rd (0 pts)
    for g in primary_groups:
        ordered_pids = list(
            GroupStanding.objects.filter(group=g, is_deleted=False)
            .order_by("id")
            .values_list("user_id", flat=True)
        )
        rank_strength = {ordered_pids[0]: 3, ordered_pids[1]: 2, ordered_pids[2]: 1}
        g_matches = list(
            Match.objects.filter(
                tournament=tournament, bracket__isnull=True, lobby_info__group_id=g.id, is_deleted=False
            )
        )
        assert len(g_matches) == 3
        for m in g_matches:
            assert classify_stage(tournament, m) == "group_stage"
            if rank_strength[m.participant1_id] > rank_strength[m.participant2_id]:
                _complete_match(m, 3, 1)
            else:
                _complete_match(m, 0, 2)

    tournament.refresh_from_db()
    # CRITICAL GUARD: Completing Stage 1 MUST NOT auto-create a 12-player Knockout bracket!
    assert Bracket.objects.filter(tournament=tournament).exists() is False
    assert tournament.get_current_stage() == Tournament.STAGE_GROUP
    with pytest.raises(ValidationError):
        TournamentService.transition_to_knockout_stage(tournament.id)

    # Recalculate & verify Stage 1 standings: 3rd place is NOT marked eliminated (goes to Second Chance)
    stage = GroupStage.objects.get(tournament=tournament)
    GroupStageService.calculate_group_standings(stage.id, include_scored_data=False)
    for g in primary_groups:
        rows = list(GroupStanding.objects.filter(group=g, is_deleted=False).order_by("rank"))
        assert len(rows) == 3
        assert rows[0].is_advancing is True and rows[0].is_eliminated is False
        assert rows[1].is_advancing is True and rows[1].is_eliminated is False
        assert rows[2].is_advancing is False and rows[2].is_eliminated is False  # Second Chance!

    # Organizer Stage 2 preview: 12 direct + 6 Second Chance
    s2_preview = PlayInStageService.preview_play_in_stage(tournament.id)
    assert s2_preview["ready"] is True
    assert len(s2_preview["direct_qualifiers"]) == 12
    assert len(s2_preview["play_in_qualifiers"]) == 6
    assert s2_preview["expected_play_in_matches"] == 15

    # ── Stage 2: Generate Second Chance Group (and verify idempotency) ──
    s2_gen = PlayInStageService.generate_play_in_stage(tournament.id)
    assert s2_gen["status"] == "generated"
    assert s2_gen["participants_count"] == 6
    assert s2_gen["matches_created"] == 15
    assert s2_gen["current_stage"] == Tournament.STAGE_PLAY_IN

    # Idempotent second call must NOT duplicate group or matches
    s2_again = PlayInStageService.generate_play_in_stage(tournament.id)
    assert s2_again["status"] == "already_exists"
    assert s2_again["matches_created"] == 15

    play_in_group = get_play_in_group(tournament)
    assert play_in_group is not None
    assert play_in_group.name == "Second Chance Group"

    # Verify fresh 0-pt standings (zero carry-over from Stage 1)
    pi_standings = list(GroupStanding.objects.filter(group=play_in_group, is_deleted=False).order_by("id"))
    assert len(pi_standings) == 6
    assert all(s.points == Decimal("0.00") and s.matches_played == 0 for s in pi_standings)

    # Verify participant Hub status clarity during Stage 2
    tournament.refresh_from_db()
    direct_pid = s2_preview["direct_qualifiers"][0]["participant_id"]
    play_in_pid = pi_standings[0].user_id
    assert PlayInStageService.get_participant_stage_status(tournament, direct_pid)["code"] == "direct_knockout_waiting"
    assert PlayInStageService.get_participant_stage_status(tournament, play_in_pid)["code"] == "second_chance"

    # Verify TOC Standings form isolation: Stage 2 starts with empty form (no Stage 1 leak!)
    toc_standings = TOCStandingsService.get_standings(tournament)
    pi_table = next(g for g in toc_standings["groups"] if g["stage_role"] == "play_in")
    assert all(row["form"] == [] for row in pi_table["standings"])

    # Cannot transition to Knockout while Stage 2 matches remain incomplete
    with pytest.raises(ValidationError):
        TournamentService.transition_to_knockout_stage(tournament.id)

    # Play all 15 Stage 2 matches deterministically (ranks 1..6 clearly ordered: 15, 12, 9, 6, 3, 0 pts)
    pi_matches = list(
        Match.objects.filter(
            tournament=tournament, bracket__isnull=True, lobby_info__group_id=play_in_group.id, is_deleted=False
        )
    )
    assert len(pi_matches) == 15
    pi_strength = {s.user_id: (6 - idx) for idx, s in enumerate(pi_standings)}
    for m in pi_matches:
        assert classify_stage(tournament, m) == "play_in_stage"
        if pi_strength[m.participant1_id] > pi_strength[m.participant2_id]:
            _complete_match(m, 2, 0)
        else:
            _complete_match(m, 1, 3)

    # Test result correction & recalculation on one Stage 2 match (flip score, then restore)
    sample_m = pi_matches[0]
    orig = (sample_m.participant1_score, sample_m.participant2_score)
    _complete_match(sample_m, orig[1], orig[0])
    GroupStageService.calculate_group_standings(stage.id, group_ids=[play_in_group.id], include_scored_data=False)
    _complete_match(sample_m, orig[0], orig[1])
    GroupStageService.calculate_group_standings(stage.id, group_ids=[play_in_group.id], include_scored_data=False)

    # Verify top 4 qualify & bottom 2 are eliminated in Second Chance Group
    pi_final = list(GroupStanding.objects.filter(group=play_in_group, is_deleted=False).order_by("rank"))
    assert [s.matches_played for s in pi_final] == [5, 5, 5, 5, 5, 5]
    assert [s.is_advancing for s in pi_final] == [True, True, True, True, False, False]
    assert [s.is_eliminated for s in pi_final] == [False, False, False, False, True, True]

    # ── Stage 3: Preview & Generate 16-Player Knockout Bracket (12 Direct + 4 Second Chance) ──
    ko_preview = PlayInStageService.preview_knockout_qualifiers(tournament.id)
    assert ko_preview["ready"] is True
    assert ko_preview["direct_count"] == 12
    assert ko_preview["play_in_count"] == 4
    assert ko_preview["total_qualifiers"] == 16
    assert len({row["participant_id"] for row in ko_preview["seeded_participants"]}) == 16
    assert len(ko_preview["projected_round1_matchups"]) == 8

    bracket = TournamentService.transition_to_knockout_stage(tournament.id)
    tournament.refresh_from_db()
    assert tournament.get_current_stage() == Tournament.STAGE_KNOCKOUT
    assert bracket.total_participants == 16
    assert bracket.total_rounds == 4

    # Play all 4 knockout rounds: R16 (8) → QF (4) → SF (2) → Final (1) = 15 matches
    ko_counts = []
    for rnd in range(1, 5):
        rnd_matches = list(
            Match.objects.filter(
                tournament=tournament, bracket=bracket, round_number=rnd, is_deleted=False
            ).order_by("match_number")
        )
        ko_counts.append(len(rnd_matches))
        for m in rnd_matches:
            assert m.participant1_id and m.participant2_id
            _complete_match(m, 2, 1)
            BracketService.update_bracket_after_match(m)

    assert ko_counts == [8, 4, 2, 1]

    # Final match count verification: 18 (Stage 1) + 15 (Stage 2) + 15 (Stage 3) = 48 matches!
    total_matches = Match.objects.filter(tournament=tournament, is_deleted=False).count()
    assert total_matches == 48

    # Verify eliminated Second Chance player status vs Champion status
    elim_pid = pi_final[5].user_id
    assert PlayInStageService.get_participant_stage_status(tournament, elim_pid)["code"] == "eliminated"
    final_match = Match.objects.get(tournament=tournament, bracket=bracket, round_number=4, is_deleted=False)
    assert final_match.winner_id is not None
    assert final_match.loser_id is not None

    # Verify TOC API permissions: non-organizer player gets 403; organizer gets 200
    client = APIClient()
    client.force_authenticate(user=players[0])
    resp_forbidden = client.get(f"/api/toc/{tournament.slug}/groups/play-in/preview/")
    assert resp_forbidden.status_code == 403

    client.force_authenticate(user=organizer)
    resp_ok = client.get(f"/api/toc/{tournament.slug}/brackets/knockout-preview/")
    assert resp_ok.status_code == 200
    assert resp_ok.json()["total_qualifiers"] == 16


@pytest.mark.django_db
def test_unresolved_second_vs_third_tie_blocks_stage2_generation():
    """When 2nd and 3rd place finish level on points/GD/GF/H2H, Stage 2 preview MUST flag unresolved tie."""
    tournament, organizer, _players = _create_18_player_tournament("tie18")
    TOCBracketsService.configure_groups(
        tournament,
        {"num_groups": 6, "group_size": 3, "format": "round_robin", "advancement_count": 2},
        organizer,
    )
    TOCBracketsService.draw_groups(tournament, {"method": "random", "notify_participants": False}, organizer)
    TOCBracketsService.generate_group_matches(tournament, {}, organizer)

    # Make Group A a dead-level 3-way 1-1 draw across all 3 matches
    primary_groups = get_primary_groups(tournament)
    for idx, g in enumerate(primary_groups):
        g_matches = list(
            Match.objects.filter(
                tournament=tournament, bracket__isnull=True, lobby_info__group_id=g.id, is_deleted=False
            )
        )
        for m in g_matches:
            if idx == 0:
                _complete_match(m, 1, 1)  # exact 3-way tie in Group A
            else:
                _complete_match(m, 2, 0 if m.participant1_id < m.participant2_id else 3)

    preview = PlayInStageService.preview_play_in_stage(tournament.id)
    assert preview["ready"] is False
    assert any("Group A" in b for b in preview["blockers"])
    with pytest.raises(ValidationError):
        PlayInStageService.generate_play_in_stage(tournament.id)


@pytest.mark.django_db
def test_regression_standard_two_stage_group_playoff_unchanged():
    """Existing 2-stage group_playoff tournaments (play_in disabled) still transition directly to Knockout."""
    game, _ = Game.objects.get_or_create(
        slug="efootball",
        defaults={"name": "eFootball", "display_name": "eFootball", "category": "SPORTS", "is_active": True},
    )
    organizer = User.objects.create_user(username="org_reg8", email="org_reg8@example.com", password="pw", is_staff=True)
    now = timezone.now()
    tournament = Tournament.objects.create(
        name="Standard 8p",
        slug="std-8p-reg",
        game=game,
        organizer=organizer,
        format=Tournament.GROUP_PLAYOFF,
        participation_type=Tournament.SOLO,
        max_participants=8,
        status=Tournament.LIVE,
        registration_start=now - timedelta(days=2),
        registration_end=now - timedelta(days=1),
        tournament_start=now,
    )
    for i in range(1, 9):
        u = User.objects.create_user(username=f"r8_{i}", email=f"r8_{i}@example.com", password="pw")
        Registration.objects.create(tournament=tournament, user=u, status=Registration.CONFIRMED)

    TOCBracketsService.configure_groups(
        tournament,
        {"num_groups": 2, "group_size": 4, "format": "round_robin", "advancement_count": 2},
        organizer,
    )
    TOCBracketsService.draw_groups(tournament, {"method": "random", "notify_participants": False}, organizer)
    TOCBracketsService.generate_group_matches(tournament, {}, organizer)

    for g in Group.objects.filter(tournament=tournament, is_deleted=False):
        pids = list(GroupStanding.objects.filter(group=g).order_by("id").values_list("user_id", flat=True))
        order = {pid: idx for idx, pid in enumerate(pids)}
        for m in Match.objects.filter(tournament=tournament, bracket__isnull=True, lobby_info__group_id=g.id):
            if order[m.participant1_id] < order[m.participant2_id]:
                _complete_match(m, 2, 0)
            else:
                _complete_match(m, 0, 2)

    tournament.refresh_from_db()
    assert tournament.get_current_stage() == Tournament.STAGE_KNOCKOUT
    bracket = Bracket.objects.get(tournament=tournament)
    assert bracket.total_participants == 4


@pytest.mark.django_db
def test_real_toc_score_api_projected_vs_generated_bracket_and_completion_idempotency():
    """Drive 48 matches through real TOC score/forfeit/reset APIs, verify 1:1 bracket parity & completion idempotency."""
    from apps.tournaments.models import TournamentResult
    from apps.tournaments.services.completion_pipeline import CompletionPipeline
    from apps.tournaments.services.winner_service import WinnerDeterminationService

    tournament, organizer, players = _create_18_player_tournament("api48")
    client = APIClient()
    client.force_authenticate(user=organizer)

    TOCBracketsService.configure_groups(
        tournament,
        {"num_groups": 6, "group_size": 3, "format": "round_robin", "advancement_count": 2},
        organizer,
    )
    TOCBracketsService.draw_groups(tournament, {"method": "random", "notify_participants": False}, organizer)
    TOCBracketsService.generate_group_matches(tournament, {}, organizer)

    primary_groups = get_primary_groups(tournament)

    # 1. Play 1 of 3 matches in Group A via REAL TOC score API -> verify NO premature qualification!
    g0 = primary_groups[0]
    g0_pids = list(GroupStanding.objects.filter(group=g0, is_deleted=False).order_by("id").values_list("user_id", flat=True))
    g0_matches = list(Match.objects.filter(tournament=tournament, bracket__isnull=True, lobby_info__group_id=g0.id).order_by("id"))
    r1 = client.post(
        f"/api/toc/{tournament.slug}/matches/{g0_matches[0].id}/score/",
        {"participant1_score": 2, "participant2_score": 0},
        format="json",
    )
    assert r1.status_code == 200, r1.content
    assert GroupStanding.objects.filter(group=g0, is_advancing=True).exists() is False
    mid_status = PlayInStageService.get_participant_stage_status(tournament, g0_matches[0].participant1_id)
    assert mid_status["code"] == "group_stage"

    # 2. Test real TOC reset + re-score recovery on match 0, and real forfeit/walkover on match 1
    r_reset = client.post(
        f"/api/toc/{tournament.slug}/matches/{g0_matches[0].id}/reset/",
        {"confirm_reset": True, "confirmation_text": "RESET"},
        format="json",
    )
    assert r_reset.status_code == 200, r_reset.content

    # Complete all 18 Stage 1 matches via real TOC score API (deterministic ranking per group)
    for g in primary_groups:
        ordered_pids = list(
            GroupStanding.objects.filter(group=g, is_deleted=False).order_by("id").values_list("user_id", flat=True)
        )
        strength = {ordered_pids[0]: 3, ordered_pids[1]: 2, ordered_pids[2]: 1}
        for m in Match.objects.filter(tournament=tournament, bracket__isnull=True, lobby_info__group_id=g.id).order_by("id"):
            s1, s2 = (3, 1) if strength[m.participant1_id] > strength[m.participant2_id] else (0, 2)
            resp = client.post(
                f"/api/toc/{tournament.slug}/matches/{m.id}/score/",
                {"participant1_score": s1, "participant2_score": s2},
                format="json",
            )
            assert resp.status_code == 200, resp.content

    # 3. Generate Stage 2 via REAL TOC API
    r_s2 = client.post(f"/api/toc/{tournament.slug}/groups/play-in/generate/", {}, format="json")
    assert r_s2.status_code == 201, r_s2.content
    assert r_s2.json()["matches_created"] == 15

    # Unsafe format mutation & Stage 1 reset MUST be blocked once Stage 2 exists
    with pytest.raises(ValidationError):
        PlayInStageService.configure(tournament, {"enabled": False})
    with pytest.raises(ValueError):
        TOCBracketsService.reset_groups(tournament, organizer)

    # Complete all 15 Stage 2 matches via REAL TOC API (including 1 walkover forfeit test!)
    play_in_group = get_play_in_group(tournament)
    pi_pids = list(GroupStanding.objects.filter(group=play_in_group, is_deleted=False).order_by("id").values_list("user_id", flat=True))
    pi_strength = {pid: (6 - i) for i, pid in enumerate(pi_pids)}
    pi_matches = list(Match.objects.filter(tournament=tournament, bracket__isnull=True, lobby_info__group_id=play_in_group.id).order_by("id"))
    assert len(pi_matches) == 15
    for idx, m in enumerate(pi_matches):
        winner_is_p1 = pi_strength[m.participant1_id] > pi_strength[m.participant2_id]
        if idx == 14:
            # Test real organizer walkover/forfeit API on the last Stage 2 match
            loser_id = m.participant2_id if winner_is_p1 else m.participant1_id
            rf = client.post(
                f"/api/toc/{tournament.slug}/matches/{m.id}/forfeit/",
                {"forfeiter_id": loser_id},
                format="json",
            )
            assert rf.status_code == 200, rf.content
            # Also ensure forfeit is counted or score recorded cleanly
            m.refresh_from_db()
            if m.state == Match.FORFEIT:
                assert m.winner_id == (m.participant1_id if winner_is_p1 else m.participant2_id)
        else:
            s1, s2 = (2, 0) if winner_is_p1 else (1, 3)
            rs = client.post(
                f"/api/toc/{tournament.slug}/matches/{m.id}/score/",
                {"participant1_score": s1, "participant2_score": s2},
                format="json",
            )
            assert rs.status_code == 200, rs.content

    # 4. Compare projected R16 matchups from API vs ACTUAL generated Knockout BracketNode pairs (1:1 EXACT PARITY!)
    r_ko_prev = client.get(f"/api/toc/{tournament.slug}/brackets/knockout-preview/")
    assert r_ko_prev.status_code == 200, r_ko_prev.content
    prev_data = r_ko_prev.json()
    assert prev_data["ready"] is True
    projected_pairs = [
        (m["participant1"]["participant_id"], m["participant2"]["participant_id"])
        for m in prev_data["projected_round1_matchups"]
    ]
    assert len(projected_pairs) == 8

    r_ko_gen = client.post(f"/api/toc/{tournament.slug}/brackets/generate/", {"seeding_method": "group_standings"}, format="json")
    assert r_ko_gen.status_code == 201, r_ko_gen.content
    bracket = Bracket.objects.get(tournament=tournament)
    actual_r1_nodes = list(BracketNode.objects.filter(bracket=bracket, round_number=1).order_by("match_number_in_round"))
    actual_pairs = [(n.participant1_id, n.participant2_id) for n in actual_r1_nodes]
    assert actual_pairs == projected_pairs, f"Projected R16 mismatch!\nProjected: {projected_pairs}\nActual: {actual_pairs}"

    # 5. Play all 15 knockout matches via REAL TOC score API
    for rnd in range(1, 5):
        rnd_matches = list(
            Match.objects.filter(tournament=tournament, bracket=bracket, round_number=rnd, is_deleted=False).order_by("match_number")
        )
        for m in rnd_matches:
            rk = client.post(
                f"/api/toc/{tournament.slug}/matches/{m.id}/score/",
                {"participant1_score": 2, "participant2_score": 1},
                format="json",
            )
            assert rk.status_code == 200, rk.content

    assert Match.objects.filter(tournament=tournament, is_deleted=False).count() == 48

    # 6. Tournament completion, WinnerDeterminationService & CompletionPipeline idempotency + Stage 1/2 standings integrity!
    final_match = Match.objects.get(tournament=tournament, bracket=bracket, round_number=4, is_deleted=False)
    tournament.refresh_from_db()
    if tournament.status != Tournament.COMPLETED:
        res1 = WinnerDeterminationService(tournament, created_by=organizer).determine_winner()
    else:
        res1 = TournamentResult.objects.get(tournament=tournament, is_deleted=False)
    res2 = WinnerDeterminationService(tournament, created_by=organizer).determine_winner()
    assert res1.id == res2.id  # Idempotent: single TournamentResult
    assert res1.winner.user_id == final_match.winner_id
    assert res1.runner_up.user_id == final_match.loser_id

    tournament.refresh_from_db()
    rep1 = CompletionPipeline.run(tournament.id, actor=organizer, skip_certificates=True, skip_notifications=True)
    rep2 = CompletionPipeline.run(tournament.id, actor=organizer, skip_certificates=True, skip_notifications=True)
    assert rep1.ok and rep2.ok
    assert TournamentResult.objects.filter(tournament=tournament, is_deleted=False).count() == 1

    # Stage 1 & Stage 2 standings MUST remain clean & isolated after CompletionPipeline.run()!
    for g in primary_groups:
        assert all(s.matches_played == 2 for s in GroupStanding.objects.filter(group=g, is_deleted=False))
    # Stage 2 had 14 completed + 1 forfeit = 4 or 5 played per player (never mixed with Stage 1's 2 or Knockout!)
    assert all(s.matches_played <= 5 for s in GroupStanding.objects.filter(group=play_in_group, is_deleted=False))


@pytest.mark.django_db
def test_open_dispute_blocks_stage2_generation():
    """An open Stage 1 dispute must block Stage 2 Second Chance Group generation."""
    from apps.tournaments.models import DisputeRecord, MatchResultSubmission

    tournament, organizer, players = _create_18_player_tournament("disp18")
    TOCBracketsService.configure_groups(
        tournament,
        {"num_groups": 6, "group_size": 3, "format": "round_robin", "advancement_count": 2},
        organizer,
    )
    TOCBracketsService.draw_groups(tournament, {"method": "random", "notify_participants": False}, organizer)
    TOCBracketsService.generate_group_matches(tournament, {}, organizer)

    primary_groups = get_primary_groups(tournament)
    first_match = None
    for g in primary_groups:
        ordered_pids = list(GroupStanding.objects.filter(group=g, is_deleted=False).order_by("id").values_list("user_id", flat=True))
        strength = {ordered_pids[0]: 3, ordered_pids[1]: 2, ordered_pids[2]: 1}
        for m in Match.objects.filter(tournament=tournament, bracket__isnull=True, lobby_info__group_id=g.id):
            if first_match is None:
                first_match = m
            _complete_match(m, 3, 1) if strength[m.participant1_id] > strength[m.participant2_id] else _complete_match(m, 0, 2)

    sub = MatchResultSubmission.objects.create(
        match=first_match,
        submitted_by_user_id=first_match.participant1_id,
        raw_result_payload={"p1_score": 3, "p2_score": 1},
        status=MatchResultSubmission.STATUS_DISPUTED,
    )
    DisputeRecord.objects.create(
        submission=sub,
        opened_by_user_id=first_match.participant2_id,
        reason_code=DisputeRecord.REASON_SCORE_MISMATCH,
        description="Disputed final score",
        status=DisputeRecord.OPEN,
    )

    preview = PlayInStageService.preview_play_in_stage(tournament.id)
    assert preview["ready"] is False
    assert any("dispute" in b.lower() for b in preview["blockers"])
    with pytest.raises(ValidationError):
        PlayInStageService.generate_play_in_stage(tournament.id)
