"""Roster room check: off by default, counts players and substitutes only, and never blocks staff."""
import pytest
from django.test import override_settings

from apps.games.models.roster_config import GameRosterConfig
from apps.organizations.choices import MembershipRole
from apps.organizations.services.roster_capacity import (
    player_count, roster_full_message, roster_overflow_report,
)
from apps.organizations.tests.factories import GameFactory, TeamFactory, TeamMembershipFactory

pytestmark = pytest.mark.django_db


def _team(limit):
    game = GameFactory()
    team = TeamFactory(game_id=game.id)
    GameRosterConfig.objects.update_or_create(game=game, defaults={"max_roster_size": limit})
    return team


def _full_team(limit=2):
    team = _team(limit)
    for _ in range(limit):
        TeamMembershipFactory(team=team, role=MembershipRole.PLAYER)
    TeamMembershipFactory(team=team, role=MembershipRole.COACH)
    return team


def test_flag_off_never_blocks():
    assert roster_full_message(_full_team()) is None


@override_settings(TEAM_ROSTER_CAP_ENFORCED=True)
def test_flag_on_blocks_a_player_but_not_staff_and_staff_do_not_count():
    team = _full_team(2)
    assert player_count(team) == 2
    assert "full" in roster_full_message(team, MembershipRole.PLAYER)
    assert roster_full_message(team, MembershipRole.SUBSTITUTE)
    assert roster_full_message(team, MembershipRole.COACH) is None


@override_settings(TEAM_ROSTER_CAP_ENFORCED=True)
def test_room_left_allows_a_player():
    team = _team(3)
    TeamMembershipFactory(team=team, role=MembershipRole.PLAYER)
    assert roster_full_message(team) is None


def test_overflow_report_lists_only_teams_over_the_limit():
    over = _full_team(2)
    GameRosterConfig.objects.filter(game_id=over.game_id).update(max_roster_size=1)
    assert [r[0].id for r in roster_overflow_report()] == [over.id]
