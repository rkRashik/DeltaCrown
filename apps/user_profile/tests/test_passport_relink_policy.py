"""The re-link cooldown and delete/identity locks hold on every passport entry point."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.games.models import Game, GamePlayerIdentityConfig
from apps.tournaments.services import quick_join_service as qj
from apps.user_profile.models import GamePassportCooldown, GameProfile, UserProfile
from apps.user_profile.services.game_passport_service import GamePassportService

CREATE_ROUTES = ("passport_create", "create_game_passport_api", "game_passports_create_alias")


def _game(slug, name):
    game, _ = Game.objects.get_or_create(
        slug=slug,
        defaults={"name": name, "display_name": name, "short_code": slug[:4].upper(),
                  "category": "FPS", "is_active": True},
    )
    return game


class RelinkPolicyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="relinker", email="relinker@example.test", password="x")
        UserProfile.objects.get_or_create(user=self.user, defaults={"display_name": "relinker"})
        self.game = _game("valorant", "Valorant")
        self.other = _game("cs2", "Counter-Strike 2")
        GamePlayerIdentityConfig.objects.get_or_create(
            game=self.game, field_name="riot_id",
            defaults={"display_name": "Riot ID", "is_required": True, "is_immutable": True},
        )
        self.client.force_login(self.user)

    def _cooldown(self, game=None, **extra):
        return GamePassportCooldown.objects.create(
            user=self.user, game=game or self.game, cooldown_type="POST_DELETE",
            expires_at=extra.pop("expires_at", timezone.now() + timedelta(days=90)), **extra,
        )

    def _create(self, route="create_game_passport_api", game=None):
        return self.client.post(
            reverse(f"user_profile:{route}"),
            {"game_id": (game or self.game).pk, "metadata": {"riot_id": "Again#1234", "region": "AP"}},
            content_type="application/json",
        )

    def _passport(self, **extra):
        return GameProfile.objects.create(
            user=self.user, game=self.game, in_game_name="Keep#0001", identity_key="keep#0001", **extra,
        )

    def test_every_manual_create_route_refuses_during_the_cooldown(self):
        self._cooldown()
        for route in CREATE_ROUTES:
            response = self._create(route)
            self.assertEqual(response.status_code, 403, f"{route}: {response.content[:200]}")
        self.assertFalse(GameProfile.objects.filter(user=self.user).exists())

    def test_expired_overridden_and_unrelated_cooldowns_do_not_block(self):
        self._cooldown(game=self.other)
        cooldown = self._cooldown(expires_at=timezone.now() - timedelta(seconds=1))
        response = self._create()
        self.assertEqual(response.status_code, 200, response.content[:300])
        GameProfile.objects.filter(user=self.user).delete()
        GamePassportCooldown.objects.filter(pk=cooldown.pk).update(
            expires_at=timezone.now() + timedelta(days=1), overridden=True)
        self.assertEqual(self._create().status_code, 200)

    def test_service_create_refuses(self):
        self._cooldown()
        with self.assertRaisesMessage(ValidationError, "added again after"):
            GamePassportService.create_passport(user=self.user, game="valorant", ign="Again", discriminator="1234")

    def test_quick_join_does_not_recreate(self):
        self._cooldown()
        with patch("apps.user_profile.services.passport_validator.validate_passport_payload",
                   return_value=(True, {})):
            with self.assertRaises(qj.QuickJoinError) as caught:
                qj.ensure_passport(self.user, self.game, {"riot_id": "Again#1234"})
        self.assertEqual(caught.exception.code, "passport_cooldown")
        self.assertFalse(GameProfile.objects.filter(user=self.user).exists())

    def test_riot_sign_in_does_not_recreate(self):
        from apps.user_profile.services.oauth_riot_service import RiotOAuthError, upsert_riot_passports

        self._cooldown()
        identity = SimpleNamespace(puuid="puuid-1", game_name="Again", tag_line="1234", riot_id="Again#1234")
        with self.assertRaises(RiotOAuthError) as caught:
            upsert_riot_passports(user=self.user, identity=identity, token_data={})
        self.assertEqual(caught.exception.status_code, 409)
        self.assertFalse(GameProfile.objects.filter(user=self.user).exists())

    def test_steam_sign_in_skips_only_the_game_on_cooldown(self):
        from apps.user_profile.services import oauth_steam_service as steam

        dota = _game("dota2", "Dota 2")
        self._cooldown(game=self.other)
        summary = SimpleNamespace(steam_id="76561198000000001", personaname="p", profile_url="",
                                  avatar="", avatar_medium="", avatar_full="")
        with patch.object(steam, "_fetch_owned_appids", return_value=set(steam.STEAM_GAME_APPIDS.values())):
            steam.upsert_steam_passports(user=self.user, summary=summary)
        self.assertFalse(GameProfile.objects.filter(user=self.user, game=self.other).exists())
        self.assertTrue(GameProfile.objects.filter(user=self.user, game=dota).exists())

    def test_epic_sign_in_does_not_recreate(self):
        from apps.user_profile.services.oauth_epic_service import EpicOAuthError, upsert_epic_connection

        rocket = _game("rocketleague", "Rocket League")
        self._cooldown(game=rocket)
        with self.assertRaises(EpicOAuthError) as caught:
            upsert_epic_connection(user=self.user, token_data={"account_id": "epic-1", "displayName": "p"})
        self.assertEqual(caught.exception.status_code, 409)
        self.assertFalse(GameProfile.objects.filter(user=self.user).exists())

    def test_legacy_routes_cannot_delete_a_passport(self):
        passport = self._passport(locked_until=timezone.now() + timedelta(days=30))
        self.client.post(reverse("user_profile:delete_game_profile", args=[passport.pk]))
        self.client.post(reverse("user_profile:save_game_profiles"), {})
        self.client.post(reverse("user_profile:save_game_profiles_safe"), {"game_cs2_ign": "x"})
        self.assertTrue(GameProfile.objects.filter(pk=passport.pk).exists())

    def test_verified_identity_cannot_be_changed_through_the_service(self):
        self._passport(verification_status="VERIFIED")
        with self.assertRaisesMessage(ValidationError, "verified"):
            GamePassportService.update_passport_identity(
                user=self.user, game="valorant", ign="Other", discriminator="9999")
        self.assertEqual(GameProfile.objects.get(user=self.user).identity_key, "keep#0001")
