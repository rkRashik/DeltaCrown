"""Registration entry is decided by the server for every route: wizard only when entry is actually allowed."""
from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from apps.games.models import Game
from apps.tournaments.models import Registration, Tournament

User = get_user_model()
WIZARD = 'tournaments/registration/smart_register.html'
BLOCKED = 'tournaments/registration/smart_ineligible.html'


@pytest.fixture
def organizer(db):
    return User.objects.create_user(username='re_org', email='re_org@t.test', password='x')


@pytest.fixture
def player(db):
    return User.objects.create_user(username='re_player', email='re_player@t.test', password='x')


@pytest.fixture
def game(db):
    return Game.objects.create(slug='re-game', name='RE Game', is_active=True)


def _event(organizer, game, slug, *, status=Tournament.REGISTRATION_OPEN, opens=-2, closes=5, cap=16, **extra):
    now = timezone.now()
    return Tournament.objects.create(
        name=f'RE {slug}', slug=slug, organizer=organizer, game=game, format=Tournament.SINGLE_ELIMINATION,
        participation_type=Tournament.SOLO, max_participants=cap, min_participants=2, status=status,
        registration_start=now + timedelta(days=opens), registration_end=now + timedelta(days=closes),
        tournament_start=now + timedelta(days=closes + 2), **extra)


def _templates(response):
    return {t.name for t in response.templates if t.name}


@pytest.mark.django_db
@pytest.mark.parametrize('label,kwargs,expect', [
    ('open', {}, WIZARD),
    ('not-open-yet', {'status': Tournament.PUBLISHED, 'opens': 3, 'closes': 9}, BLOCKED),
    ('closed', {'status': Tournament.REGISTRATION_CLOSED, 'closes': -1}, BLOCKED),
    ('window-over-but-status-open', {'opens': -5, 'closes': -1}, BLOCKED),
    ('live', {'status': Tournament.LIVE, 'opens': -9, 'closes': -3}, BLOCKED),
    ('completed', {'status': Tournament.COMPLETED, 'opens': -9, 'closes': -3}, BLOCKED),
    ('cancelled', {'status': Tournament.CANCELLED}, BLOCKED),
])
def test_register_url_shows_the_wizard_only_when_entry_is_allowed(client, organizer, player, game, label, kwargs, expect):
    t = _event(organizer, game, f're-{label}', **kwargs)
    client.force_login(player)
    response = client.get(reverse('tournaments:register', kwargs={'slug': t.slug}))
    assert response.status_code == 200
    assert expect in _templates(response), label


@pytest.mark.django_db
def test_a_draft_registration_url_does_not_exist_for_players_and_anonymous_visitors(client, organizer, player, game):
    t = _event(organizer, game, 're-draft', status=Tournament.DRAFT)
    url = reverse('tournaments:register', kwargs={'slug': t.slug})
    assert client.get(url).status_code in (302, 404)             # anonymous: login wall or hidden
    client.force_login(player)
    assert client.get(url).status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize('status,opens,closes', [
    (Tournament.REGISTRATION_CLOSED, -5, -1), (Tournament.COMPLETED, -9, -3), (Tournament.CANCELLED, -2, 5), (Tournament.LIVE, -9, -3)])
def test_posting_to_an_unavailable_tournament_creates_nothing(client, organizer, player, game, status, opens, closes):
    t = _event(organizer, game, f're-post-{status}', status=status, opens=opens, closes=closes)
    client.force_login(player)
    response = client.post(reverse('tournaments:register', kwargs={'slug': t.slug}), {'waitlist_ack': '1'})
    assert response.status_code == 302
    assert not Registration.objects.filter(tournament=t).exists()


@pytest.mark.django_db
class TestFullEventWaitlist:
    def _full(self, organizer, game, slug, **extra):
        t = _event(organizer, game, slug, cap=2, **extra)  # the smallest legal field
        for i in range(2):
            holder = User.objects.create_user(username=f'{slug}-holder{i}', email=f'{slug}h{i}@t.test', password='x')
            Registration.objects.create(tournament=t, user=holder, status=Registration.CONFIRMED, registration_data={})
        return t

    def test_full_event_offers_an_explicit_waitlist_not_a_plain_registration(self, client, organizer, player, game):
        t = self._full(organizer, game, 're-full')
        client.force_login(player)
        response = client.get(reverse('tournaments:register', kwargs={'slug': t.slug}))
        assert WIZARD in _templates(response)
        assert 'name="waitlist_ack"' in response.content.decode()
        assert 'Join Waitlist' in response.content.decode()

    def test_an_event_that_fills_mid_flow_never_waitlists_without_the_acknowledgement(self, client, organizer, player, game):
        t = self._full(organizer, game, 're-fills')
        client.force_login(player)
        response = client.post(reverse('tournaments:register', kwargs={'slug': t.slug}), {})  # form rendered earlier as "Register"
        assert response.status_code == 200 and WIZARD in _templates(response)
        assert 'just filled up' in response.content.decode()
        assert not Registration.objects.filter(tournament=t, user=player).exists()

    def test_a_capped_waitlist_that_is_full_closes_entry_cleanly(self, client, organizer, player, game):
        t = self._full(organizer, game, 're-capped', max_waitlist_size=1)
        waiting = User.objects.create_user(username='re-waiting', email='rew@t.test', password='x')
        Registration.objects.create(tournament=t, user=waiting, status=Registration.WAITLISTED, waitlist_position=1, registration_data={})
        client.force_login(player)
        response = client.get(reverse('tournaments:register', kwargs={'slug': t.slug}))
        assert BLOCKED in _templates(response) and 'waitlist is full' in response.content.decode()


@pytest.mark.django_db
class TestQuickJoinAvailability:
    def test_quick_join_is_closed_once_the_registration_window_is_over(self, organizer, game):
        from apps.tournaments.services.quick_join_service import quick_mode
        over = _event(organizer, game, 're-qj-over', opens=-5, closes=-1)  # status still says open
        assert quick_mode(over) == 'closed'
