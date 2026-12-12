"""Provider sign-in: the linked account always works; a different account can't replace a locked one."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.games.models import Game
from apps.user_profile.models import GamePassportCooldown, GameProfile, ProviderAccount
from apps.user_profile.services import oauth_epic_service as epic
from apps.user_profile.services import oauth_riot_service as riot
from apps.user_profile.services import oauth_steam_service as steam

pytestmark = pytest.mark.django_db


@pytest.fixture
def user(monkeypatch):
    monkeypatch.setattr(steam, "_fetch_owned_appids", lambda _id: {730})
    for slug in ("valorant", "cs2", "rocketleague"):
        Game.objects.get_or_create(slug=slug, defaults={
            "name": slug, "display_name": slug, "short_code": slug[:4].upper(), "category": "FPS", "is_active": True})
    return get_user_model().objects.create_user(username="relink", email="relink@example.test")


def link_riot(user, puuid, name):
    return riot.upsert_riot_passports(user=user, identity=riot.RiotIdentity(puuid=puuid, game_name=name, tag_line="0001"),
                                      token_data={})


def link_steam(user, steam_id, name):
    return steam.upsert_steam_passports(user=user, summary=steam.SteamProfileSummary(
        steam_id=steam_id, personaname=name, profile_url="", avatar="", avatar_medium="", avatar_full=""))


def link_epic(user, account_id, name):
    return epic.upsert_epic_connection(user=user, token_data={"account_id": account_id, "displayName": name})


PROVIDERS = [
    (link_riot, riot.RiotOAuthError, "valorant"),
    (link_steam, steam.SteamOpenIDError, "cs2"),
    (link_epic, epic.EpicOAuthError, "rocketleague"),
]


@pytest.mark.parametrize("link,error,slug", PROVIDERS)
def test_linked_account_signs_in_during_cooldown_and_a_different_one_cannot_replace_it(user, link, error, slug):
    link(user, "account-a", "Original")
    game = Game.objects.get(slug=slug)
    GamePassportCooldown.objects.create(user=user, game=game, cooldown_type="POST_DELETE",
                                        expires_at=timezone.now() + timedelta(days=30))

    link(user, "account-a", "Renamed")
    passport = GameProfile.objects.get(user=user, game=game)
    assert passport.ign == "Renamed"

    with pytest.raises(error) as raised:
        link(user, "account-b", "Intruder")
    assert "IDENTITY_LOCKED" in raised.value.error_code
    assert not ProviderAccount.objects.filter(provider_account_id="account-b").exists()
    after = GameProfile.objects.get(pk=passport.pk)
    assert (after.identity_key, after.ign, after.provider_data) == (passport.identity_key, passport.ign, passport.provider_data)


@pytest.mark.parametrize("link,error,slug", PROVIDERS)
def test_unverified_unlocked_manual_entry_can_be_claimed_but_a_locked_one_cannot(user, link, error, slug):
    passport = GameProfile.objects.create(user=user, game=Game.objects.get(slug=slug), in_game_name="Typed",
                                          identity_key="typed")
    GameProfile.objects.filter(pk=passport.pk).update(locked_until=timezone.now() + timedelta(days=5))
    with pytest.raises(error):
        link(user, "account-a", "Other")
    GameProfile.objects.filter(pk=passport.pk).update(locked_until=None)
    link(user, "account-a", "Other")
    assert GameProfile.objects.get(pk=passport.pk).verification_status == "VERIFIED"


@pytest.mark.parametrize("link,error,slug", PROVIDERS)
def test_older_link_without_provider_data_still_signs_in(user, link, error, slug):
    link(user, "account-a", "Original")
    passport = GameProfile.objects.get(user=user, game=Game.objects.get(slug=slug))
    GameProfile.objects.filter(pk=passport.pk).update(provider_data={}, identity_key="older-format")
    link(user, "account-a", "Renamed")
    assert GameProfile.objects.get(pk=passport.pk).ign == "Renamed"
