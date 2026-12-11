"""Discovery spotlight, working sort, and no frozen countdown after start."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

from apps.tournaments.models import Game, Tournament


@pytest.fixture
def make_tournament(db):
    cache.clear()
    game = Game.objects.create(name='Refine Game', slug='refine-game', default_team_size=1,
                               profile_id_field='riot_id', default_result_type='map_score')
    organizer = get_user_model().objects.create_user(username='refine-org', email='refine-org@example.test', password=None)

    def make(slug, status, start_in_days, **extra):
        now = timezone.now()
        return Tournament.objects.create(
            name=slug, slug=slug, organizer=organizer, game=game, format=Tournament.SINGLE_ELIM,
            participation_type=Tournament.SOLO, max_participants=8, min_participants=2,
            registration_start=now - timedelta(days=10), registration_end=now + timedelta(days=start_in_days - 1),
            tournament_start=now + timedelta(days=start_in_days), status=status, published_at=now, **extra)
    yield make
    cache.clear()


def test_hero_spotlights_active_event_when_nothing_is_featured(client, make_tournament):
    make_tournament('stale-closed', Tournament.REGISTRATION_CLOSED, start_in_days=-5)
    upcoming = make_tournament('open-soon', Tournament.REGISTRATION_OPEN, start_in_days=3)

    featured = client.get(reverse('tournaments:list')).context['featured_tournaments']

    assert [t.slug for t in featured] == [upcoming.slug]


def test_hand_picked_featured_events_win_over_spotlight(client, make_tournament):
    make_tournament('open-soon', Tournament.REGISTRATION_OPEN, start_in_days=3)
    picked = make_tournament('picked', Tournament.PUBLISHED, start_in_days=9, is_featured=True)

    featured = client.get(reverse('tournaments:list')).context['featured_tournaments']

    assert [t.slug for t in featured] == [picked.slug]


def test_sort_by_prize_is_applied(client, make_tournament):
    make_tournament('small-prize', Tournament.REGISTRATION_OPEN, start_in_days=3, prize_pool=Decimal('100'))
    make_tournament('big-prize', Tournament.REGISTRATION_OPEN, start_in_days=4, prize_pool=Decimal('500'))

    listed = client.get(reverse('tournaments:list'), {'sort': 'prize'}).context['tournament_list']

    assert [t.slug for t in listed][:2] == ['big-prize', 'small-prize']


def test_detail_has_no_countdown_once_start_has_passed(client, make_tournament):
    started = make_tournament('started-not-live', Tournament.REGISTRATION_CLOSED, start_in_days=-1)

    response = client.get(reverse('tournaments:detail', args=[started.slug]))

    assert response.status_code == 200
    assert response.context['countdown_target'] is None
    assert '00:00:00' not in response.content.decode()
