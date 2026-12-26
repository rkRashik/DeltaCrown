"""Game IDs a tournament depends on: real ID lengths, games without rules, and editing."""
import json

import pytest
from django.contrib.auth import get_user_model

from apps.games.models import Game, GamePlayerIdentityConfig
from apps.user_profile.models import GameProfile

pytestmark = pytest.mark.django_db
CREATE, UPDATE = '/profile/api/game-passports/create/', '/profile/api/game-passports/update/'


def _game(slug, **rule):
    game = Game.objects.create(
        name=slug, display_name=slug, slug=slug, short_code=slug[:4].upper(), category='FPS', game_type='TEAM_VS_TEAM',
        is_active=True, is_passport_supported=True)
    if rule:
        GamePlayerIdentityConfig.objects.create(
            game=game, field_name='codm_uid', display_name='UID', is_required=True, is_immutable=True, **rule)
    return game


@pytest.fixture
def player(client):
    user = get_user_model().objects.create_user('gid', 'gid@example.com')
    client.force_login(user)
    client.user = user
    return client


def _post(client, url, body):
    return client.post(url, json.dumps(body), content_type='application/json')


def test_long_codm_uid_is_accepted_and_a_short_one_is_not(player):
    game = _game('gidcodm', min_length=10, max_length=20, validation_regex=r'^\d{10,20}$')
    assert _post(player, CREATE, {'game_id': game.id, 'metadata': {'codm_uid': '12345'}}).status_code == 400
    done = _post(player, CREATE, {'game_id': game.id, 'metadata': {'codm_uid': '6742939807861145601'}})
    assert done.status_code in (200, 201), done.content


def test_game_without_id_rules_saves_and_can_be_edited_without_a_region(player):
    game = _game('gidplain')
    done = _post(player, CREATE, {'game_id': game.id, 'metadata': {'ign': 'First'}})
    assert done.status_code in (200, 201), done.content
    passport = GameProfile.objects.get(user=player.user, game=game)
    done = _post(player, UPDATE, {'id': passport.id, 'metadata': {'ign': 'Second'}})
    assert done.status_code == 200, done.content
    passport.refresh_from_db()
    assert (passport.ign, passport.in_game_name, passport.identity_key) == ('Second', 'Second', 'second')


def test_renaming_to_a_name_someone_else_uses_is_refused_with_a_message(player):
    game = _game('gidplain')
    other = get_user_model().objects.create_user('gid2', 'gid2@example.com')
    GameProfile.objects.create(user=other, game=game, ign='Taken', in_game_name='Taken', identity_key='taken')
    _post(player, CREATE, {'game_id': game.id, 'metadata': {'ign': 'Mine'}})
    passport = GameProfile.objects.get(user=player.user, game=game)
    done = _post(player, UPDATE, {'id': passport.id, 'metadata': {'ign': 'Taken'}})
    assert done.status_code == 409, done.content
    passport.refresh_from_db()
    assert passport.ign == 'Mine'


def test_efootball_shows_the_username_and_never_the_konami_id(player):
    game = _game('gidefoot')
    GamePlayerIdentityConfig.objects.create(
        game=game, field_name='user_id', display_name='Owner ID', is_required=True, is_immutable=True)
    values = {'user_id': 'ABCD-123-456-789', 'konami_id': 'private-login', 'username': 'Rashik FC'}
    done = _post(player, CREATE, {'game_id': game.id, 'metadata': values})
    assert done.status_code in (200, 201), done.content
    passport = GameProfile.objects.get(user=player.user, game=game)
    assert (passport.ign, passport.in_game_name) == ('Rashik FC', 'Rashik FC')
    done = _post(player, UPDATE, {'id': passport.id, 'metadata': {'username': 'Rashik United'}})
    assert done.status_code == 200, done.content
    passport.refresh_from_db()
    assert passport.in_game_name == 'Rashik United' and passport.identity_key == 'abcd-123-456-789'


def test_organizers_get_the_real_id_not_the_name():
    saved = lambda **kw: GameProfile(**kw).player_id
    assert saved(ign='Rashik', metadata={'ign': 'Rashik', 'game_id': '1234567', 'server_id': '2045'}, discriminator='2045') == '1234567 (2045)'
    assert saved(ign='Rashik', metadata={'ign': 'Rashik', 'player_id': '51234567'}) == '51234567'
    assert saved(ign='Rashik', discriminator='BD72', metadata={'riot_id': 'Rashik#BD72'}) == 'Rashik#BD72'
    assert saved(ign='Rashik FC', metadata={'konami_id': 'private-login', 'username': 'Rashik FC'}) == 'Rashik FC'


def test_visitors_see_public_games_only_and_no_sign_in_id(player, client):
    from importlib import import_module
    from django.apps import apps
    from django.core.cache import cache
    from django.test import Client
    for slug, visibility in (('gidopen', 'PUBLIC'), ('gidfriends', 'PROTECTED'), ('gidhidden', 'PRIVATE')):
        GameProfile.objects.create(
            user=player.user, game=_game(slug), ign=f'login-{slug}', in_game_name=f'login-{slug}', visibility=visibility,
            identity_key=slug, metadata={'konami_id': f'login-{slug}', 'username': f'Name-{slug}'})
    import_module('apps.user_profile.migrations.0050_efootball_public_name').apply(apps, None)
    member = Client()
    member.force_login(get_user_model().objects.create_user('gidmember', 'gidmember@example.com'))
    seen = {}
    for who, viewer in (('visitor', Client()), ('member', member), ('owner', player)):
        cache.clear()
        page = viewer.get('/@gid/').content.decode()
        assert 'login-gid' not in page
        seen[who] = [slug for slug in ('gidopen', 'gidfriends', 'gidhidden') if f'Name-{slug}' in page]
    assert seen == {'visitor': ['gidopen'], 'member': ['gidopen', 'gidfriends'], 'owner': ['gidopen', 'gidfriends', 'gidhidden']}


def test_an_efootball_id_typed_without_dashes_is_saved_the_way_the_game_shows_it(player):
    game = _game('giddash')
    GamePlayerIdentityConfig.objects.create(
        game=game, field_name='user_id', display_name='User ID', is_required=True, validation_regex=r'^[A-Z]{4}-\d{3}-\d{3}-\d{3}$')
    done = _post(player, CREATE, {'game_id': game.id, 'metadata': {'user_id': 'abcd 123456789'}})
    assert done.status_code in (200, 201), done.content
    assert GameProfile.objects.get(user=player.user, game=game).player_id == 'ABCD-123-456-789'
