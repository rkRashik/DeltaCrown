"""Prizes after the event: the event's coins, sending them, and money or items the organizer sends (TCR-40)."""
import json

import pytest
from django.test import Client
from rest_framework.test import APIClient

from apps.economy.models import DeltaCrownTransaction, DeltaCrownWallet
from apps.economy.services import get_master_treasury, wallet_for
from apps.organizations.models import TeamMembership
from apps.tournaments.models import PrizeClaim, PrizeTransaction, Tournament, TournamentResult
from apps.tournaments.services import prize_delivery as delivery
from apps.tournaments.services.prize_config_service import PrizeConfigService
from apps.tournaments.services.rewards_read_model import TournamentRewardsReadModel
from apps.tournaments.tests.test_rewards_read_model import _game, _registration, _team, _team_registration, _tournament, _user

pytestmark = pytest.mark.django_db


def _event(*, places, awards=(), team=False):
    """A finished, published event: (tournament, organizer, winner entry, runner-up entry)."""
    organizer, game = _user('prize_org'), _game()
    tournament = _tournament(organizer, game, participation_type=Tournament.TEAM if team else Tournament.SOLO)
    if team:
        first, second = (_team_registration(tournament, _team(name, _user(name), game)) for name in ('alpha', 'bravo'))
    else:
        first, second = _registration(tournament, _user('alpha')), _registration(tournament, _user('bravo'))
    awards = [{**award, 'recipient_id': second.pk} for award in awards]
    PrizeConfigService.save_config(tournament, {'currency': 'BDT', 'placements': places, 'special_awards': awards})
    TournamentResult.objects.create(tournament=tournament, winner=first, runner_up=second, determination_method='normal',
                                    rules_applied={'rule': 'test'}, final_standings=[
        {'placement': rank, 'registration_id': entry.pk, 'team_name': 'x', 'source': 'test'} for rank, entry in ((1, first), (2, second))])
    TournamentRewardsReadModel.toc_payload(tournament, user=organizer)
    return tournament, organizer, first, second


def _give(user, amount):
    wallet = wallet_for(user.profile)
    DeltaCrownTransaction.objects.create(wallet=wallet, amount=amount, reason=DeltaCrownTransaction.Reason.MANUAL_ADJUST, idempotency_key=f'test_{user.pk}_{amount}')


def _coins(user):
    return DeltaCrownWallet.objects.get(profile__user=user).cached_balance


def _post(user, tournament, path, data=None):
    client = APIClient()
    client.force_authenticate(user)
    client.force_login(user)
    return client.post(f'/api/toc/{tournament.slug}/prizes/{path}', data or {}, format='json')


COINS = [{'rank': 1, 'coins': 600}, {'rank': 2, 'coins': 300}]


def test_organizer_adds_coins_sends_every_prize_once_and_gets_the_rest_back():
    tournament, organizer, first, second = _event(places=COINS, awards=[{'id': 'boot', 'title': 'Golden boot', 'coins': 100}])
    _give(organizer, 1500)

    short = _post(organizer, tournament, 'send/')
    assert short.status_code == 400 and '1,000' in short.json()['error']
    assert _post(organizer, tournament, 'fund/', {'amount': 2000}).status_code == 400  # more than they have
    assert _post(organizer, tournament, 'fund/', {'amount': 1200, 'from_platform': True}).status_code == 400  # not a super admin

    fund = _post(organizer, tournament, 'fund/', {'amount': 1200}).json()['operations']['fund']
    assert (fund['left'], fund['need'], fund['missing'], _coins(organizer)) == (1200, 1000, 0, 300)

    assert _post(organizer, tournament, 'send/').status_code == 200
    assert (_coins(first.user), _coins(second.user)) == (600, 400)
    assert _post(organizer, tournament, 'send/').status_code == 400
    assert (_coins(first.user), _coins(second.user)) == (600, 400)

    assert _post(organizer, tournament, 'fund/return/').status_code == 200
    assert (_coins(organizer), delivery.coins_left(tournament)) == (500, 0)


def test_super_admin_uses_the_platform_coins_and_unused_ones_go_back_there():
    tournament, organizer, *_ = _event(places=COINS)
    boss = _user('boss')
    boss.is_superuser = boss.is_staff = True
    boss.save()
    before = get_master_treasury().cached_balance
    assert _post(boss, tournament, 'fund/', {'amount': 1000, 'from_platform': True}).status_code == 200
    assert get_master_treasury().cached_balance == before - 1000
    delivery.return_coins(tournament, boss, 900)
    assert (get_master_treasury().cached_balance, delivery.coins_left(tournament)) == (before - 900, 900)
    with pytest.raises(delivery.PrizeError):
        delivery.return_coins(tournament, boss, 900)


def test_coins_wait_until_the_results_are_published():
    tournament, organizer, *_ = _event(places=COINS)
    TournamentResult.objects.filter(tournament=tournament).update(final_standings=[])
    _give(organizer, 900)
    delivery.add_coins(tournament, organizer, 900)
    with pytest.raises(delivery.PrizeError, match='Publish'):
        delivery.send_coins(tournament, organizer)


def test_a_corrected_result_moves_an_open_prize_but_never_pays_a_place_twice():
    tournament, organizer, first, second = _event(places=COINS)
    swapped = [{'placement': 1, 'registration_id': second.pk}, {'placement': 2, 'registration_id': first.pk}]
    config = PrizeConfigService.get_config(tournament)

    delivery.sync(tournament, config, swapped)
    assert set(PrizeTransaction.objects.values_list('placement', 'participant')) == {('1st', second.pk), ('2nd', first.pk)}

    _give(organizer, 2000)
    delivery.add_coins(tournament, organizer, 1800)
    delivery.send_coins(tournament, organizer)
    delivery.sync(tournament, config, [{'placement': 1, 'registration_id': first.pk}, {'placement': 2, 'registration_id': second.pk}])
    assert set(PrizeTransaction.objects.values_list('placement', 'participant')) == {('1st', second.pk), ('2nd', first.pk)}
    with pytest.raises(delivery.PrizeError):
        delivery.send_coins(tournament, organizer)


def test_winner_says_where_the_money_goes_and_confirms_it_arrived():
    tournament, organizer, first, second = _event(places=[{'rank': 1, 'fiat': 5000, 'coins': 100}, {'rank': 2, 'coins': 50}])
    prize = PrizeTransaction.objects.get(participant=first)
    assert (prize.amount, prize.fiat_amount) == (100, 5000)
    winner, other = Client(), Client()
    winner.force_login(first.user)
    other.force_login(second.user)
    url = f'/tournaments/{tournament.slug}/hub/api/prize-claim/'

    def say(client, **data):
        return client.post(url, json.dumps({'prize_id': prize.pk, **data}), content_type='application/json')

    assert say(winner, method='bkash').status_code == 400  # no number
    assert say(other, method='bkash', number='01700000000').status_code == 400  # not theirs
    assert say(winner, method='bkash', number='01700000000').json()['your_prizes'][0]['hand_state'] == 'ready'
    assert PrizeClaim.objects.get().payout_destination == 'bKash ending 0000'

    assert _post(organizer, tournament, f'{prize.pk}/', {'action': 'ask_again', 'reason': 'Wrong number'}).status_code == 200
    mine = winner.get(url).json()['your_prizes'][0]
    assert (mine['hand_state'], mine['reason'], mine['can_fill_in']) == ('asked_again', 'Wrong number', True)
    assert say(winner, method='nagad', number='01800000000').status_code == 200

    assert _post(organizer, tournament, f'{prize.pk}/', {'action': 'sent', 'reference': 'TX9'}).status_code == 200
    assert _post(organizer, tournament, f'{prize.pk}/', {'action': 'sent'}).status_code == 400
    prize.refresh_from_db()
    assert prize.status == 'pending'  # the coins are still open
    _give(organizer, 150)
    delivery.add_coins(tournament, organizer, 150)
    delivery.send_coins(tournament, organizer)
    prize.refresh_from_db()
    assert prize.status == 'completed'

    done = say(winner, action='received').json()['your_prizes'][0]
    assert done['reference'] == 'TX9' and done['received_at'] and not done['can_confirm']


def test_a_team_prize_goes_to_the_owner_and_only_leaders_give_details():
    tournament, organizer, first, _ = _event(places=[{'rank': 1, 'fiat': 5000, 'coins': 100}], team=True)
    owner, player = _user('team_owner'), _user('team_player')
    for user, role in ((owner, 'OWNER'), (player, 'PLAYER')):
        TeamMembership.objects.create(team_id=first.team_id, user=user, role=role, status='ACTIVE', game_id=tournament.game_id)
    prize = PrizeTransaction.objects.get()
    details = {'method': 'bkash', 'number': '01700000000'}
    with pytest.raises(delivery.PrizeError):
        delivery.give_details(tournament, player, first, prize.pk, details)
    delivery.give_details(tournament, owner, first, prize.pk, details)
    _give(organizer, 100)
    delivery.add_coins(tournament, organizer, 100)
    delivery.send_coins(tournament, organizer)
    assert _coins(owner) == 100


def test_an_unsaved_default_split_promises_nobody_a_prize():
    organizer = _user('prize_org')
    tournament = _tournament(organizer, _game())
    entry = _registration(tournament, _user('alpha'))
    delivery.sync(tournament, PrizeConfigService.get_config(tournament), [{'placement': 1, 'registration_id': entry.pk}])
    assert not PrizeTransaction.objects.exists()
