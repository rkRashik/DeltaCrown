"""Career tab data is authorized per viewer, on cold and warm cache alike."""

from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.games.models import Game
from apps.user_profile.models import Follow, GameProfile, PrivacySettings, UserProfile
from apps.user_profile.models.achievement_preference import UserAchievementPreference
from apps.user_profile.services.career_tab_service import CareerTabService

SERVICE = "apps.user_profile.services.career_tab_service.CareerTabService."


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                                      "LOCATION": "career-privacy"}})
class CareerPrivacyTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = self._user("career_owner")
        self.stranger = self._user("career_stranger")
        self.follower = self._user("career_follower")
        # Staff is derived from role by a signal, so use a real superuser.
        self.staff = User.objects.create_superuser("career_staff", "career_staff@example.test", "x")
        UserProfile.objects.get_or_create(user=self.staff, defaults={"display_name": "career_staff"})
        Follow.objects.create(follower=self.follower, following=self.owner)
        self.profile = UserProfile.objects.get(user=self.owner)
        self.privacy, _ = PrivacySettings.objects.get_or_create(user_profile=self.profile)
        self.game, _ = Game.objects.get_or_create(
            slug="valorant",
            defaults={"name": "Valorant", "display_name": "Valorant", "short_code": "VAL",
                      "category": "FPS", "is_active": True},
        )
        self.passport = GameProfile.objects.create(
            user=self.owner, game=self.game, in_game_name="SecretName#1234",
            visibility=GameProfile.VISIBILITY_PUBLIC,
        )
        for name, value in {
            "get_matches_played": 7,
            "get_team_affiliation_history": [{"team_name": "Secret Squad"}],
            "get_achievements": [{"registration_id": 1, "tournament_name": "Secret Cup", "prize_amount": 0}],
            "get_stat_tiles_data": [{"label": "Matches", "value": "7"}],
        }.items():
            patcher = patch(SERVICE + name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _user(self, username):
        user = User.objects.create_user(username=username, email=f"{username}@example.test", password="x")
        UserProfile.objects.get_or_create(user=user, defaults={"display_name": username})
        return user

    def _get(self, viewer=None):
        self.client.logout()
        if viewer:
            self.client.force_login(viewer)
        url = reverse("user_profile:career_tab_data_api", args=[self.owner.username])
        return self.client.get(url, {"game": "valorant"})

    def _set(self, **fields):
        PrivacySettings.objects.filter(pk=self.privacy.pk).update(**fields)

    def _sections(self, viewer=None):
        response = self._get(viewer)
        self.assertEqual(response.status_code, 200, f"{viewer}: {response.content[:80]}")
        data = response.json()
        return {
            "identity": "SecretName#1234" in response.content.decode(),
            "teams": bool(data["affiliation_history"]),
            "stats": bool(data["stats_engine"]["tiles"]) or data["matches_played"] == 7,
            "achievements": bool(data["match_history"]),
        }

    ALL = {"identity": True, "teams": True, "stats": True, "achievements": True}

    def test_public_profile_shows_every_section(self):
        for viewer in (None, self.stranger, self.follower, self.owner, self.staff):
            self.assertEqual(self._sections(viewer), self.ALL, viewer)

    def test_private_passport_denied_on_cold_and_warm_cache(self):
        GameProfile.objects.filter(pk=self.passport.pk).update(visibility="PRIVATE")
        for viewer in (None, self.stranger, self.follower):
            self.assertEqual(self._get(viewer).status_code, 403)
        self.assertEqual(self._sections(self.owner), self.ALL)  # warms the cache
        for viewer in (None, self.stranger, self.follower):
            self.assertEqual(self._get(viewer).status_code, 403)
        self.assertEqual(self._sections(self.staff), self.ALL)

    def test_protected_passport_needs_a_signed_in_viewer(self):
        GameProfile.objects.filter(pk=self.passport.pk).update(visibility="PROTECTED")
        self.assertEqual(self._sections(self.owner), self.ALL)
        self.assertEqual(self._get().status_code, 403)
        self.assertEqual(self._sections(self.stranger), self.ALL)

    def test_private_account_allows_only_owner_follower_and_staff(self):
        self.assertEqual(self._sections(self.stranger), self.ALL)  # warm while public
        self._set(is_private_account=True)
        for viewer in (None, self.stranger):
            self.assertEqual(self._get(viewer).status_code, 403)
        for viewer in (self.follower, self.owner, self.staff):
            self.assertEqual(self._sections(viewer), self.ALL, viewer)

    def test_private_preset_is_owner_only(self):
        self._sections(self.owner)
        self._set(visibility_preset="PRIVATE")
        for viewer in (None, self.stranger, self.follower, self.staff):
            self.assertEqual(self._get(viewer).status_code, 403)
        self.assertEqual(self._sections(self.owner), self.ALL)

    def test_each_toggle_hides_its_own_section_with_a_warm_cache(self):
        self._sections(self.owner)
        for field, hidden in [
            ("show_game_ids", {"identity"}),
            ("show_teams", {"teams"}),
            ("show_match_history", {"stats"}),
            ("show_achievements", {"achievements"}),
        ]:
            self._set(**{field: False})
            visible = self._sections(self.stranger)
            expected = {key: key not in hidden for key in self.ALL}
            self.assertEqual(visible, expected, field)
            self.assertEqual(self._sections(self.owner), self.ALL, field)
            self._set(**{field: True})

    def test_hidden_achievement_is_not_served_to_others(self):
        UserAchievementPreference.objects.create(user_profile=self.profile, registration_id=1, is_hidden=True)
        self.assertTrue(self._sections(self.owner)["achievements"])
        self.assertFalse(self._sections(self.stranger)["achievements"])

    def test_profile_page_applies_the_same_rules(self):
        url = f"/@{self.owner.username}/"
        self._set(show_game_ids=False, show_teams=False, show_achievements=False)
        cache.clear()
        self.client.force_login(self.stranger)
        response = self.client.get(url)
        payload = response.context["career_payload_initial"]
        self.assertNotEqual(payload["identity_slots"]["A"]["value"], "SecretName#1234")
        self.assertNotIn("SecretName#1234", str(payload))
        self.assertEqual(payload["affiliation_history"], [])
        self.assertEqual(payload["match_history"], [])
        self.assertEqual(response.context["achievements_data"], [])
        self.assertEqual(response.context["sidebar_achievements_data"], [])

        self.client.force_login(self.owner)
        owner_payload = self.client.get(url).context["career_payload_initial"]
        self.assertIn("SecretName#1234", str(owner_payload))
        self.assertTrue(owner_payload["affiliation_history"])
