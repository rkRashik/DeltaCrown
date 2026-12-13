"""Group stage → playoffs: ties, open disputes and late result corrections."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.tournaments.api.toc.brackets_service import FixtureResetBlockedError, TOCBracketsService
from apps.tournaments.models import (
    DisputeRecord, Game, Group, GroupStanding, Match, MatchResultSubmission, Tournament,
)
from apps.tournaments.services.group_stage_service import GroupStageService
from apps.tournaments.services.match_service import MatchService
from apps.tournaments.services.tournament_service import TournamentService

User = get_user_model()
pytestmark = pytest.mark.django_db


@pytest.fixture
def setup():
    """Two solo groups of four, top two advance, fixtures generated."""
    game = Game.objects.create(name="Tie Game", slug="tie-game", is_active=True)
    organizer = User.objects.create_user(username="tie_org", email="org@tie.test", password="x")
    players = [
        User.objects.create_user(username=f"tie{i}", email=f"tie{i}@tie.test", password="x")
        for i in range(8)
    ]
    now = timezone.now()
    tournament = Tournament.objects.create(
        name="Tie Cup", slug="tie-cup", game=game, organizer=organizer,
        format=Tournament.GROUP_PLAYOFF, participation_type=Tournament.SOLO,
        max_participants=8, status=Tournament.LIVE,
        registration_start=now - timedelta(days=3), registration_end=now - timedelta(days=2),
        tournament_start=now - timedelta(days=1), tournament_end=now + timedelta(days=1),
    )
    stage = GroupStageService.create_groups(
        tournament_id=tournament.id, num_groups=2, group_size=4, advancement_count_per_group=2,
    )
    GroupStageService.auto_balance_groups(
        stage_id=stage.id, participant_ids=[p.id for p in players], is_team=False,
    )
    GroupStageService.generate_group_matches(stage.id)
    groups = list(Group.objects.filter(tournament=tournament).order_by("display_order"))
    members = [
        list(GroupStanding.objects.filter(group=g).order_by("user_id").values_list("user_id", flat=True))
        for g in groups
    ]
    return tournament, stage, groups, members, organizer


# (home index, away index): (home score, away score)
CLEAR = {(0, 1): (2, 0), (0, 2): (2, 0), (0, 3): (2, 0), (1, 2): (1, 0), (1, 3): (1, 0), (2, 3): (1, 0)}
# 0, 1 and 2 beat each other in a circle and all beat 3 by the same score.
CYCLE = {(0, 1): (1, 0), (1, 2): (1, 0), (0, 2): (0, 1), (0, 3): (1, 0), (1, 3): (1, 0), (2, 3): (1, 0)}
# 0 and 1 finish level on points, difference and goals; 0 won their meeting.
TWO_WAY = {(0, 1): (1, 0), (0, 2): (0, 1), (0, 3): (2, 1), (1, 2): (2, 1), (1, 3): (1, 0), (2, 3): (0, 1)}


def play(tournament, group, ids, results, *, save=False):
    for match in Match.objects.filter(tournament=tournament, lobby_info__group_id=group.id):
        a, b = ids.index(match.participant1_id), ids.index(match.participant2_id)
        first, second = results[(a, b)] if (a, b) in results else results[(b, a)][::-1]
        winner = match.participant1_id if first > second else match.participant2_id if second > first else None
        Match.objects.filter(pk=match.pk).update(
            participant1_score=first, participant2_score=second, winner_id=winner,
            loser_id=None if winner is None else match.participant1_id + match.participant2_id - winner,
            state=Match.COMPLETED,
        )


def table(stage, group):
    return [row["participant_id"] for row in GroupStageService.calculate_group_standings(stage.id)[group.id]]


def a_match(tournament, group):
    return Match.objects.filter(tournament=tournament, lobby_info__group_id=group.id).order_by("id").first()


def playoff_matches(tournament):
    return Match.objects.filter(tournament=tournament, bracket__isnull=False, is_deleted=False)


def test_head_to_head_splits_a_level_pair(setup):
    tournament, stage, groups, members, _ = setup
    play(tournament, groups[0], members[0], TWO_WAY)
    play(tournament, groups[1], members[1], CLEAR)

    assert table(stage, groups[0]) == [members[0][i] for i in (0, 1, 3, 2)]
    groups[0].refresh_from_db()
    assert groups[0].config.get("unresolved_ties", []) == []


def test_circular_tie_blocks_playoffs_until_the_organizer_records_a_decision(setup):
    tournament, stage, groups, members, organizer = setup
    play(tournament, groups[0], members[0], CYCLE)
    play(tournament, groups[1], members[1], CLEAR)

    with pytest.raises(ValidationError, match="tie"):
        TournamentService.transition_to_knockout_stage(tournament.id)
    assert not playoff_matches(tournament).exists()
    # Three level for two places: nobody is marked qualified or eliminated yet.
    level = GroupStanding.objects.filter(group=groups[0], user_id__in=members[0][:3])
    assert not level.filter(is_advancing=True).exists() and not level.filter(is_eliminated=True).exists()

    order = [members[0][i] for i in (2, 0, 1)]
    with pytest.raises(ValueError):
        TOCBracketsService.resolve_group_tie(tournament, organizer, group_id=groups[0].id, order=order, reason="")
    TOCBracketsService.resolve_group_tie(
        tournament, organizer, group_id=groups[0].id, order=order, reason="Deciding matches: 2 then 0 then 1",
    )
    assert table(stage, groups[0])[:3] == order
    groups[0].refresh_from_db()
    assert groups[0].config["tie_resolutions"][-1]["decided_by"] == "tie_org"

    TournamentService.transition_to_knockout_stage(tournament.id)
    seeded = {pid for m in playoff_matches(tournament) for pid in (m.participant1_id, m.participant2_id)}
    assert set(order[:2]) <= seeded and order[2] not in seeded


def test_playoffs_show_the_same_names_as_the_group_stage(setup):
    from apps.user_profile.models import UserProfile
    tournament, _, groups, members, _ = setup
    UserProfile.objects.filter(user_id__in=members[0] + members[1]).update(display_name="Old Account Name")
    play(tournament, groups[0], members[0], CLEAR)
    play(tournament, groups[1], members[1], CLEAR)
    TournamentService.transition_to_knockout_stage(tournament.id)
    names = {n for m in playoff_matches(tournament) for n in (m.participant1_name, m.participant2_name) if n}
    assert names and all(n.startswith("tie") for n in names)


def test_open_dispute_blocks_playoffs(setup):
    tournament, _, groups, members, organizer = setup
    play(tournament, groups[0], members[0], CLEAR)
    play(tournament, groups[1], members[1], CLEAR)
    match = a_match(tournament, groups[0])
    submission = MatchResultSubmission.objects.create(
        match=match, submitted_by_user=organizer, raw_result_payload={},
    )
    DisputeRecord.objects.create(
        submission=submission, opened_by_user=organizer, reason_code=DisputeRecord.REASON_SCORE_MISMATCH,
    )

    with pytest.raises(ValidationError, match="dispute"):
        TournamentService.transition_to_knockout_stage(tournament.id)
    assert not playoff_matches(tournament).exists()


def test_correction_needs_a_playoff_reset_and_the_reset_is_not_undone_automatically(setup):
    tournament, _, groups, members, organizer = setup
    play(tournament, groups[0], members[0], CLEAR)
    play(tournament, groups[1], members[1], CLEAR)
    TournamentService.transition_to_knockout_stage(tournament.id)
    match = a_match(tournament, groups[0])

    with pytest.raises(ValidationError, match="playoffs were drawn"):
        MatchService.organizer_override_score(match, 0, 5, "wrong way round", "tie_org")
    with pytest.raises(ValidationError, match="playoffs were drawn"):
        MatchService.organizer_forfeit_match(match, 1, "late forfeit", "tie_org")

    tournament.refresh_from_db()
    TOCBracketsService.reset_bracket(tournament, organizer)
    assert not playoff_matches(tournament).exists()

    match.refresh_from_db()
    MatchService.organizer_override_score(match, 0, 5, "wrong way round", "tie_org")
    # Saving the corrected result must not redraw the playoffs behind the organizer's back.
    assert not playoff_matches(tournament).exists()

    TournamentService.transition_to_knockout_stage(tournament.id)
    tournament.refresh_from_db()
    assert playoff_matches(tournament).exists() and "playoffs_held" not in tournament.config


def test_nothing_is_rewritten_once_a_playoff_match_has_started(setup):
    tournament, _, groups, members, organizer = setup
    play(tournament, groups[0], members[0], CLEAR)
    play(tournament, groups[1], members[1], CLEAR)
    TournamentService.transition_to_knockout_stage(tournament.id)
    Match.objects.filter(pk=playoff_matches(tournament).first().pk).update(state=Match.LIVE)

    tournament.refresh_from_db()
    with pytest.raises(FixtureResetBlockedError):
        TOCBracketsService.reset_bracket(tournament, organizer)
    with pytest.raises(ValidationError, match="playoffs were drawn"):
        MatchService.organizer_override_score(a_match(tournament, groups[0]), 0, 5, "too late", "tie_org")


def test_recorded_decision_lapses_when_a_result_changes(setup):
    tournament, stage, groups, members, organizer = setup
    play(tournament, groups[0], members[0], CYCLE)
    table(stage, groups[0])
    order = [members[0][i] for i in (2, 0, 1)]
    TOCBracketsService.resolve_group_tie(
        tournament, organizer, group_id=groups[0].id, order=order, reason="Deciding matches played",
    )
    play(tournament, groups[0], members[0], {**CYCLE, (0, 3): (3, 0), (1, 3): (2, 0)})

    assert table(stage, groups[0])[:3] == [members[0][i] for i in (0, 1, 2)]


def test_reschedule_request_accepts_the_console_time_and_refuses_junk(setup):
    from apps.tournaments.api.toc.matches_service import TOCMatchesService
    tournament, _, groups, _, organizer = setup
    match = a_match(tournament, groups[0])
    data = TOCMatchesService.request_reschedule(
        match.id, tournament, new_time='2030-01-01T10:00:00.000Z', user_id=organizer.id)
    assert data['new_time'].startswith('2030-01-01T10:00')
    with pytest.raises(ValueError, match='valid'):
        TOCMatchesService.request_reschedule(match.id, tournament, new_time='soon', user_id=organizer.id)


def test_the_playoff_notification_keeps_the_stage_it_was_sent_for(setup):
    tournament, _, groups, members, organizer = setup
    play(tournament, groups[0], members[0], CLEAR)
    play(tournament, groups[1], members[1], CLEAR)
    stale = Tournament.objects.get(pk=tournament.pk)
    TOCBracketsService.generate_bracket(stale, organizer)
    tournament.refresh_from_db()
    assert tournament.config['current_stage'] == 'knockout_stage'
    assert [s['name'] for s in tournament.config['stages']] == ['group_stage', 'knockout_stage']
