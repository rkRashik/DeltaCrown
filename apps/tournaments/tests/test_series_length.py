"""Matches are made with the event's usual length, and a sign-up closed early stays closed."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.games.models import Game, GameTournamentConfig
from apps.tournaments.api.toc.brackets_service import TOCBracketsService
from apps.tournaments.api.toc.settings_service import TOCSettingsService
from apps.tournaments.models import Match, Registration, Tournament
from apps.tournaments.models.game_config import GameMatchConfig
from apps.tournaments.services.lifecycle_service import TournamentLifecycleService


@pytest.fixture
def event(db, django_user_model):
    game = Game.objects.create(slug='series-game', name='Series', display_name='Series', short_code='SRS', category='FPS')
    GameTournamentConfig.objects.create(game=game, default_match_format='BO3', available_match_formats=['BO1', 'BO3'])
    now = timezone.now()
    users = [django_user_model.objects.create_user(f'series{i}', f'series{i}@example.com', 'x') for i in range(5)]
    event = Tournament.objects.create(
        name='Series', slug='series', game=game, organizer=users[0], format=Tournament.SINGLE_ELIM,
        participation_type=Tournament.SOLO, max_participants=16, min_participants=2, status=Tournament.REGISTRATION_OPEN,
        registration_start=now - timedelta(days=5), registration_end=now + timedelta(days=1), tournament_start=now + timedelta(days=2))
    for user in users[1:]:
        Registration.objects.create(tournament=event, user=user, status=Registration.CONFIRMED)
    return event


def lengths(event):
    return set(Match.objects.filter(tournament=event).values_list('best_of', flat=True))


def test_the_game_decides_until_the_organizer_does(event):
    TOCSettingsService.add_map(event, {'map_name': 'Ascent'})  # makes the settings row; that alone must not change the length
    TOCBracketsService.generate_bracket(event, event.organizer, {})
    assert lengths(event) == {3}


def test_the_organizers_choice_is_used_and_kept(event):
    TOCBracketsService.generate_bracket(event, event.organizer, {'match_format': 'bo5'})
    assert lengths(event) == {5}
    assert GameMatchConfig.objects.get(tournament=event).default_match_format == 'bo5'


def test_sign_up_closed_early_stays_closed(event):
    TournamentLifecycleService.transition(event.id, Tournament.REGISTRATION_CLOSED, actor=event.organizer)
    event.refresh_from_db()
    TournamentLifecycleService.auto_advance(event)
    event.refresh_from_db()
    assert event.status == Tournament.REGISTRATION_CLOSED and event.registration_end <= timezone.now()
