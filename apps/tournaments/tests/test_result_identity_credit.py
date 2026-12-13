"""Who a finished match is credited to: never an unrelated account that happens to share a number."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.tournaments.models import Game, Match, Registration, Tournament
from apps.tournaments.services.result_identity import AmbiguousParticipant, resolve_registration
from apps.user_profile.models.activity import EventType, UserActivity

User = get_user_model()
pytestmark = pytest.mark.django_db


def user(name):
    return User.objects.create_user(username=name, email=f'{name}@example.test', password=None)


@pytest.fixture
def event():
    now = timezone.now()
    organizer = user('ric-org')
    game = Game.objects.create(name='Credit Game', slug='credit-game', is_active=True)

    def build(participation_type=Tournament.SOLO, fmt=Tournament.SINGLE_ELIM):
        return Tournament.objects.create(
            name='Credit Cup', slug='credit-cup', organizer=organizer, game=game, format=fmt,
            participation_type=participation_type, max_participants=8, min_participants=2,
            registration_start=now - timedelta(days=3), registration_end=now - timedelta(days=2),
            tournament_start=now - timedelta(days=1), status=Tournament.LIVE)
    return build


def enter(tournament, player, **extra):
    return Registration.objects.create(
        tournament=tournament, user=player, status=Registration.CONFIRMED, registration_data={}, **extra)


def finish(tournament, winner_id, loser_id, winner_name='', loser_name=''):
    return Match.objects.create(
        tournament=tournament, round_number=1, match_number=1, state=Match.COMPLETED,
        participant1_id=winner_id, participant1_name=winner_name, participant2_id=loser_id, participant2_name=loser_name,
        participant1_score=2, participant2_score=1, winner_id=winner_id, loser_id=loser_id, completed_at=timezone.now())


def credited(event_type=EventType.MATCH_WON):
    return list(UserActivity.objects.filter(event_type=event_type).values_list('user_id', flat=True))


@pytest.mark.parametrize('participation, fmt', [
    (Tournament.TEAM, Tournament.SINGLE_ELIM),
    (Tournament.TEAM, Tournament.BATTLE_ROYALE),
    (Tournament.SOLO, Tournament.BATTLE_ROYALE),
])
def test_team_and_lobby_results_are_not_credited_as_player_wins_or_losses(event, participation, fmt):
    first, second = user('ric-a'), user('ric-b')
    tournament = event(participation, fmt)

    finish(tournament, first.id, second.id)  # stored numbers collide with two real accounts

    assert credited() == [] and credited(EventType.MATCH_LOST) == []


@pytest.mark.parametrize('stored', ['user', 'registration'])
def test_a_solo_result_is_credited_to_the_entrants_whichever_id_the_match_stores(event, stored):
    winner, loser, bystander = user('ric-winner'), user('ric-loser'), user('ric-bystander')
    tournament = event()
    a, b = enter(tournament, winner), enter(tournament, loser)
    if stored == 'registration':
        # make the registration id collide with an account that did not play
        Registration.objects.filter(pk=a.pk).update(id=bystander.id)
        a = Registration.objects.get(pk=bystander.id)
        finish(tournament, a.id, b.id, winner.username, loser.username)
    else:
        finish(tournament, winner.id, loser.id, winner.username, loser.username)

    assert credited() == [winner.id]
    assert credited(EventType.MATCH_LOST) == [loser.id]


def test_a_removed_entrants_id_is_not_read_as_another_registration(event):
    gone, other = user('ric-gone'), user('ric-other')
    tournament = event()
    removed = enter(tournament, gone)
    bystander = enter(tournament, other)
    Registration.objects.filter(pk=bystander.pk).update(id=gone.id)  # another entry whose number equals gone's id
    removed.soft_delete()

    assert resolve_registration(tournament, gone.id, gone.username) is None
    with pytest.raises(AmbiguousParticipant):
        resolve_registration(tournament, gone.id, gone.username, strict=True)
