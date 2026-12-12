"""Waitlist policy: enrolment is explicit, capped waitlists refuse when full, zero means unlimited waitlist (never unlimited
entries), nothing is taken after the start, promotion respects capacity. No separate on/off field exists yet (see OL-15)."""
from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from apps.games.models import Game
from apps.tournaments.models import Registration, Tournament
from apps.tournaments.services.registration_service import RegistrationService

User = get_user_model()


@pytest.fixture
def organizer(db):
    return User.objects.create_user(username='wl_org', email='wl_org@t.test', password='x')


@pytest.fixture
def game(db):
    return Game.objects.create(slug='wl-game', name='WL Game', is_active=True)


def _user(n):
    return User.objects.create_user(username=f'wl_u{n}', email=f'wl_u{n}@t.test', password='x')


def _full_event(organizer, game, slug, *, waitlist_cap=0, status=Tournament.REGISTRATION_OPEN, closes=5):
    """Capacity 2, both seats taken."""
    now = timezone.now()
    t = Tournament.objects.create(
        name=slug, slug=slug, organizer=organizer, game=game, format=Tournament.SINGLE_ELIMINATION,
        participation_type=Tournament.SOLO, max_participants=2, min_participants=2, status=status,
        max_waitlist_size=waitlist_cap, registration_start=now - timedelta(days=3),
        registration_end=now + timedelta(days=closes), tournament_start=now + timedelta(days=closes + 2))
    for i in range(2):
        Registration.objects.create(tournament=t, user=_user(f'{slug}-seat{i}'), status=Registration.CONFIRMED, registration_data={})
    return t


def _join(t, n, **kw):
    return RegistrationService.register_participant(
        tournament_id=t.id, user=_user(f'{t.slug}-{n}'), registration_data={'game_id': f'{t.slug}-{n}#1'}, **kw)


@pytest.mark.django_db
class TestExplicitEnrolment:
    def test_a_full_event_is_never_waitlisted_unasked(self, organizer, game):
        t = _full_event(organizer, game, 'wl-implicit')
        with pytest.raises(ValidationError) as exc:
            _join(t, 'a')
        assert exc.value.code == 'waitlist_confirmation_required'
        assert not Registration.objects.filter(tournament=t, status=Registration.WAITLISTED).exists()

    def test_explicit_intent_queues_in_order(self, organizer, game):
        t = _full_event(organizer, game, 'wl-explicit')
        first, second = _join(t, 'a', waitlist=True), _join(t, 'b', waitlist=True)
        assert (first.status, first.waitlist_position, second.waitlist_position) == (Registration.WAITLISTED, 1, 2)

    def test_the_same_player_cannot_queue_twice(self, organizer, game):
        t = _full_event(organizer, game, 'wl-dup')
        player = _user('wl-dup-p')
        data = {'game_id': 'dup#1'}
        RegistrationService.register_participant(tournament_id=t.id, user=player, registration_data=data, waitlist=True)
        with pytest.raises(ValidationError):
            RegistrationService.register_participant(tournament_id=t.id, user=player, registration_data=data, waitlist=True)
        assert Registration.objects.filter(tournament=t, user=player).count() == 1


@pytest.mark.django_db
class TestCapacityBoundaries:
    def test_a_positive_cap_is_the_maximum_waiting_list(self, organizer, game):
        t = _full_event(organizer, game, 'wl-cap', waitlist_cap=2)
        _join(t, 'a', waitlist=True)
        _join(t, 'b', waitlist=True)
        with pytest.raises(ValidationError, match='waitlist are both full'):
            _join(t, 'c', waitlist=True)
        assert Registration.objects.filter(tournament=t, status=Registration.WAITLISTED).count() == 2

    def test_zero_is_an_unlimited_waitlist_but_never_unlimited_entries(self, organizer, game):
        t = _full_event(organizer, game, 'wl-unlimited', waitlist_cap=0)
        for n in range(5):
            _join(t, n, waitlist=True)
        seated = Registration.objects.filter(tournament=t, status__in=[Registration.PENDING, Registration.CONFIRMED]).count()
        assert Registration.objects.filter(tournament=t, status=Registration.WAITLISTED).count() == 5
        assert seated == t.max_participants

    @pytest.mark.parametrize('status,closes', [(Tournament.LIVE, -1), (Tournament.REGISTRATION_CLOSED, -1), (Tournament.COMPLETED, -1)])
    def test_no_ordinary_waitlist_entry_once_registration_is_over(self, organizer, game, status, closes):
        t = _full_event(organizer, game, f'wl-over-{status}', status=status, closes=closes)
        with pytest.raises(ValidationError):
            _join(t, 'late', waitlist=True)
        assert not Registration.objects.filter(tournament=t, status=Registration.WAITLISTED).exists()


@pytest.mark.django_db
class TestPromotion:
    def test_promotion_needs_a_free_seat_and_fills_exactly_one(self, organizer, game):
        t = _full_event(organizer, game, 'wl-promote')
        first, second = _join(t, 'a', waitlist=True), _join(t, 'b', waitlist=True)
        assert RegistrationService.auto_promote_waitlist(t.id) is None            # event still full
        seat = Registration.objects.filter(tournament=t, status=Registration.CONFIRMED).first()
        seat.status = Registration.CANCELLED
        seat.save(update_fields=['status'])
        promoted = RegistrationService.auto_promote_waitlist(t.id)
        assert promoted.id == first.id and promoted.status != Registration.WAITLISTED
        assert RegistrationService.auto_promote_waitlist(t.id) is None            # the freed seat is used up
        second.refresh_from_db()
        assert second.status == Registration.WAITLISTED and second.waitlist_position == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_entries_cannot_exceed_a_capped_waitlist(organizer, game):
    t = _full_event(organizer, game, 'wl-race', waitlist_cap=1)
    users = [_user(f'wl-race-{i}') for i in range(4)]
    results = []

    def attempt(user):
        try:
            RegistrationService.register_participant(tournament_id=t.id, user=user, registration_data={'game_id': f'race-{user.id}#1'}, waitlist=True)
            results.append('in')
        except ValidationError:
            results.append('refused')
        finally:
            connection.close()

    threads = [threading.Thread(target=attempt, args=(u,)) for u in users]
    [th.start() for th in threads]
    [th.join() for th in threads]
    assert results.count('in') == 1 and results.count('refused') == 3
    assert Registration.objects.filter(tournament=t, status=Registration.WAITLISTED).count() == 1


@pytest.mark.django_db
class TestSurfaces:
    def _api(self, user):
        from rest_framework.test import APIClient
        c = APIClient()
        c.force_authenticate(user)
        return c

    def _mobile_ready(self, organizer, game, slug, cap):
        from apps.user_profile.models import GameProfile, UserProfile
        t = _full_event(organizer, game, slug, waitlist_cap=cap)
        user = _user(f'{slug}-mobile')
        UserProfile.objects.get_or_create(user=user)
        GameProfile.objects.create(user=user, game=game, game_display_name='WL', ign='wlign', in_game_name='wlign', identity_key=f'wl-{slug}')
        return t, user

    def test_mobile_asks_for_confirmation_before_waitlisting(self, organizer, game):
        t, user = self._mobile_ready(organizer, game, 'wl-mobile', cap=3)
        url = reverse('mobile_api_v1:tournaments:tournament_join', args=[t.slug])
        r = self._api(user).post(url, {}, format='json')
        assert r.status_code == 409 and r.json()['data']['eligibility']['status'] == 'waitlist_available'
        assert not Registration.objects.filter(tournament=t, user=user).exists()
        r = self._api(user).post(url, {'join_waitlist': True}, format='json')
        assert r.status_code == 201
        assert Registration.objects.get(tournament=t, user=user).status == Registration.WAITLISTED

    def test_mobile_reads_zero_like_the_web_and_refuses_a_full_waitlist(self, organizer, game):
        t0, u0 = self._mobile_ready(organizer, game, 'wl-mobile-zero', cap=0)
        url = reverse('mobile_api_v1:tournaments:tournament_join', args=[t0.slug])
        r = self._api(u0).post(url, {}, format='json')  # an older app that knows nothing about join_waitlist
        assert r.status_code == 409 and r.json()['data']['eligibility']['status'] == 'waitlist_available'
        assert not Registration.objects.filter(tournament=t0, user=u0).exists()
        assert self._api(u0).post(url, {'join_waitlist': True}, format='json').status_code == 201
        assert Registration.objects.get(tournament=t0, user=u0).status == Registration.WAITLISTED
        t1, u1 = self._mobile_ready(organizer, game, 'wl-mobile-capped', cap=1)
        _join(t1, 'queued', waitlist=True)
        r = self._api(u1).post(reverse('mobile_api_v1:tournaments:tournament_join', args=[t1.slug]), {'join_waitlist': True}, format='json')
        assert r.status_code == 400 and 'both full' in r.json()['data']['eligibility']['message']

    @pytest.mark.parametrize('fee', [0, 200])
    def test_mobile_never_asks_a_waitlisted_player_to_pay_until_promoted(self, organizer, game, fee):
        from apps.tournaments.models import Payment
        t, user = self._mobile_ready(organizer, game, f'wl-fee{fee}', cap=3)
        Tournament.objects.filter(pk=t.pk).update(has_entry_fee=bool(fee), entry_fee_amount=fee)
        url = reverse('mobile_api_v1:tournaments:tournament_join', args=[t.slug])
        data = self._api(user).post(url, {'join_waitlist': True}, format='json').json()['data']
        state = data['eligibility']
        assert (state['status'], state['next_action']) == ('waitlisted', 'waitlist')
        assert 'position 1' in state['message'] and data['registration']['waitlist_position'] == 1
        assert 'Payment is required' not in state['message']
        again = self._api(user).post(url, {}, format='json').json()['data']['eligibility']
        assert again['status'] == 'waitlisted'
        assert not Payment.objects.filter(registration__tournament=t).exists()

        seat = Registration.objects.filter(tournament=t, status=Registration.CONFIRMED).first()
        Registration.objects.filter(pk=seat.pk).update(status=Registration.CANCELLED)
        RegistrationService.promote_from_waitlist(tournament_id=t.pk)
        state = self._api(user).post(url, {}, format='json').json()['data']['eligibility']
        expected = ('payment_required', 'web_payment_required') if fee else ('already_joined', 'view_registration')
        assert (state['status'], state['next_action']) == expected
        assert not Payment.objects.filter(registration__tournament=t).exists()  # promotion asks; it does not charge

    def test_quick_join_closes_when_the_event_and_its_waitlist_are_full(self, organizer, game):
        from apps.tournaments.services.quick_join_service import quick_mode
        t = _full_event(organizer, game, 'wl-qj', waitlist_cap=1)
        assert quick_mode(t) != 'closed'                      # waitlist still has room: Quick Join says so and queues
        _join(t, 'queued', waitlist=True)
        assert quick_mode(t) == 'closed'
