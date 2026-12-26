"""Coins held for a Dropzone slot: reserve, cancel and settle on the real ledger."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db.models import Sum
from django.utils import timezone

from apps.economy.models import DeltaCrownTransaction, DeltaCrownWallet
from apps.economy.services import credit
from apps.games.models import Game
from apps.royale.models import RoyaleLobby
from apps.royale.services import RoyaleService
from apps.tournaments.models import Tournament

pytestmark = pytest.mark.django_db


@pytest.fixture
def lobby():
    now = timezone.now()
    game = Game.objects.create(name='Dropzone Game', slug='dropzone-game', short_code='DZG', is_active=True)
    host = get_user_model().objects.create_user('dz_host', 'dz_host@example.test', 'x')
    tournament = Tournament.objects.create(
        name='Dropzone', slug='dropzone', game=game, organizer=host, format=Tournament.BATTLE_ROYALE,
        participation_type=Tournament.SOLO, max_participants=10, registration_start=now,
        registration_end=now + timedelta(hours=1), tournament_start=now + timedelta(hours=2))
    return RoyaleLobby.objects.create(
        tournament=tournament, game=game, title='Night drop', slot_capacity=10, entry_fee_dc=100, status='FILLING',
        prize_distribution={'mode': 'PERCENT', 'splits': {'1': 100}}, scheduled_at=now + timedelta(hours=2))


def _player(name):
    user = get_user_model().objects.create_user(name, f'{name}@example.test', 'x')
    credit(user.profile, 500, reason=DeltaCrownTransaction.Reason.MANUAL_ADJUST, idempotency_key=f'test-{name}')
    return user


def _coins(user):
    return DeltaCrownWallet.objects.get(profile=user.profile).cached_balance


def test_a_slot_can_be_reserved_cancelled_and_reserved_again(lobby):
    player = _player('dz_one')
    entry = RoyaleService.reserve_slot(user=player, lobby_id=lobby.pk)
    assert _coins(player) == 400 and entry.escrow_lock_txn.amount == -100
    RoyaleService.cancel_reservation(entry_id=entry.pk, actor=player)
    assert _coins(player) == 500
    RoyaleService.reserve_slot(user=player, lobby_id=lobby.pk)
    assert _coins(player) == 400


def test_settling_with_a_no_show_does_not_create_coins(lobby):
    played, absent = _player('dz_two'), _player('dz_three')
    entry = RoyaleService.reserve_slot(user=played, lobby_id=lobby.pk)
    RoyaleService.reserve_slot(user=absent, lobby_id=lobby.pk)
    RoyaleLobby.objects.filter(pk=lobby.pk).update(status='LIVE')
    before = DeltaCrownWallet.objects.aggregate(total=Sum('cached_balance'))['total']

    RoyaleService.record_scores(lobby_id=lobby.pk, scores=[{'entry_id': entry.pk, 'placement': 1, 'kills': 4}])
    RoyaleService.settle_lobby(lobby_id=lobby.pk)

    after = DeltaCrownWallet.objects.aggregate(total=Sum('cached_balance'))['total']
    assert after - before == 200  # exactly the two entries that were held
    assert _coins(absent) == 400
