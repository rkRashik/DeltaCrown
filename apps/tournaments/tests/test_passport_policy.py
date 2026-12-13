"""Tournament setting "Require Game Passport": default on, optional for solo events only."""
import pytest
from django.urls import reverse
from django.utils import timezone

from apps.games.models.game import Game
from apps.tournaments.api.toc.settings_service import TOCSettingsService
from apps.tournaments.models import Match, Registration, Tournament
from apps.tournaments.services import passport_policy, quick_join_service as qj
from apps.tournaments.tests.test_quick_join import (
    User, _english_copy, _game, _join, _signed_in, _tournament, _url, world,  # noqa: F401
)
from apps.user_profile.models import GameProfile

pytestmark = pytest.mark.django_db


def _optional(tournament):
    tournament.config = {**(tournament.config or {}), 'require_game_passport': False}
    tournament.save(update_fields=['config'])
    return tournament


def _form(client, tournament, **data):
    url = reverse('tournaments:register', kwargs={'slug': tournament.slug}) + '?via=form'
    return client.post(url, {'terms_agreed': 'on', 'phone': '01700000000', **data})


def _passport(user, game, user_id='WXYZ-111-222-333'):
    Game.objects.filter(pk=game.pk).update(is_passport_supported=True)
    return qj.ensure_passport(user, game, {'user_id': user_id, 'username': 'held', 'platform': 'MOBILE'})


def test_events_without_the_setting_still_require_a_passport(world):
    _, game, tournament, _ = world
    Game.objects.filter(pk=game.pk).update(is_passport_supported=True)
    assert passport_policy.passport_required(tournament)
    player, client = _signed_in()
    resp = _form(client, tournament, game_id='TYPE-000-000-001')  # a hand-made POST must not skip the Passport
    assert resp.status_code == 200
    assert not Registration.objects.filter(tournament=tournament, user=player).exists()


def test_required_passport_present_registers_through_the_form(world):
    _, game, tournament, _ = world
    player, client = _signed_in()
    _passport(player, game)
    assert _form(client, tournament, game_id='WXYZ-111-222-333').status_code == 302
    assert Registration.objects.filter(tournament=tournament, user=player).count() == 1


@pytest.mark.parametrize('route', ['quick_join', 'form'])
def test_optional_passport_registers_without_creating_one(world, route):
    _, game, tournament, link = world
    Game.objects.filter(pk=game.pk).update(is_passport_supported=True)
    _optional(tournament)
    player, client = _signed_in()
    if route == 'quick_join':
        assert _join(client, link, user_id='abcd 123 456 789').status_code == 302
    else:
        resp = _form(client, tournament, user_id='abcd 123 456 789', username='rk10')
        assert resp.status_code == 302, resp.content[:500]
    reg = Registration.objects.get(tournament=tournament, user=player)
    assert reg.registration_data['game_id'] == 'ABCD-123-456-789'
    assert reg.registration_data['ign'] == 'rk10'
    assert reg.registration_data['identity_source'] == 'self_reported'
    assert reg.status == Registration.PENDING  # approval, capacity and consent are unchanged
    assert not GameProfile.objects.filter(user=player).exists()


def test_optional_passport_reuses_one_that_exists(world):
    _, game, tournament, link = world
    _optional(tournament)
    player, client = _signed_in()
    held = _passport(player, game)
    assert _join(client, link, user_id='ZZZZ-999-999-999').status_code == 302
    reg = Registration.objects.get(tournament=tournament, user=player)
    assert reg.registration_data['game_id'] == 'WXYZ-111-222-333'
    assert 'identity_source' not in reg.registration_data
    assert GameProfile.objects.get(user=player).pk == held.pk


def test_optional_passport_never_takes_someone_elses_identity_or_a_used_one(world):
    _, game, tournament, link = world
    _optional(tournament)
    owner, _client = _signed_in('owner@example.com', 'owner')
    _passport(owner, game)
    player, client = _signed_in()
    resp = _join(client, link, user_id='WXYZ-111-222-333')
    assert 'linked to another account' in resp.content.decode()
    assert not Registration.objects.filter(tournament=tournament, user=player).exists()

    second, second_client = _signed_in('second@example.com', 'second')
    assert _join(client, link, user_id='ABCD-123-456-789').status_code == 302
    _join(second_client, link, user_id='ABCD-123-456-789')
    assert not Registration.objects.filter(tournament=tournament, user=second).exists()


def test_optional_passport_still_refuses_a_full_event_without_waitlist_consent(world):
    _, game, tournament, link = world
    _optional(tournament)
    Tournament.objects.filter(pk=tournament.pk).update(max_participants=2)
    for n in (1, 2):
        _join(_signed_in(f'a{n}@example.com', f'a{n}')[1], link, user_id=f'AAAA-000-000-00{n}', ign=f'a{n}')
    assert Registration.objects.filter(tournament=tournament).count() == 2
    player, client = _signed_in()
    _join(client, link)  # no waitlist_ack
    assert not Registration.objects.filter(tournament=tournament, user=player).exists()


def test_team_and_api_verified_events_keep_the_passport_requirement(world):
    _, _, tournament, _ = world
    _optional(tournament)
    tournament.participation_type = Tournament.TEAM
    assert passport_policy.passport_required(tournament)
    tournament.participation_type, tournament.is_api_verified = Tournament.SOLO, True
    assert passport_policy.passport_required(tournament)


def test_organizer_sets_the_policy_only_before_registration_opens(world):
    _, _, tournament, _ = world
    refused = TOCSettingsService.update_settings(tournament, {'require_game_passport': False})
    assert 'require_game_passport' in refused['error']['fields']
    Tournament.objects.filter(pk=tournament.pk).update(status=Tournament.PUBLISHED)
    tournament.refresh_from_db()
    assert 'error' not in TOCSettingsService.update_settings(tournament, {'require_game_passport': False})
    tournament.refresh_from_db()
    assert not passport_policy.passport_required(tournament)
    assert TOCSettingsService.get_settings(tournament)['format']['require_game_passport'] is False


def test_only_organizers_can_change_the_policy(world):
    _, _, tournament, _ = world
    Tournament.objects.filter(pk=tournament.pk).update(status=Tournament.PUBLISHED)
    _player, client = _signed_in()
    resp = client.put(f'/api/toc/{tournament.slug}/settings/', {'require_game_passport': False},
                      content_type='application/json')
    assert resp.status_code in {403, 404}
    tournament.refresh_from_db()
    assert passport_policy.passport_required(tournament)
