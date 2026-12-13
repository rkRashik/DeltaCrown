"""The legacy game-ID endpoint writes game-ID fields only."""

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.user_profile.models import UserProfile


class UpdateGameIdFieldTests(TestCase):
    def test_other_profile_fields_cannot_be_written(self):
        user = User.objects.create_user(username="gid", email="gid@example.test")
        UserProfile.objects.get_or_create(user=user, defaults={"display_name": "gid"})
        self.client.force_login(user)
        fields = ("user_id", "kyc_status", "reputation_score", "level", "xp", "deltacoin_balance")
        before = UserProfile.objects.filter(user=user).values(*fields).get()

        response = self.client.post(
            reverse("user_profile:update_game_id"),
            {"game": "valorant", "game_ids": {
                "kyc_status": "verified", "reputation_score": "999", "level": "99", "xp": "99999",
                "deltacoin_balance": "99999", "user_id": "1"}},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(UserProfile.objects.filter(user=user).values(*fields).get(), before)
