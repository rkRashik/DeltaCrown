from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.economy.models import DeltaCrownWallet
from apps.economy.services.daily_reward_service import DailyRewardService
from apps.user_profile.models import UserProfile


class DailyRewardWalletTests(TestCase):
    def test_claim_creates_the_wallet_when_the_player_has_none(self):
        user = get_user_model().objects.create_user(username="walletless", email="walletless@example.com", password="pass123")
        profile, _ = UserProfile.objects.get_or_create(user=user)
        DeltaCrownWallet.objects.filter(profile=profile).delete()

        result = DailyRewardService.claim(user)

        self.assertGreater(result["xp_earned"], 0)
        self.assertTrue(DeltaCrownWallet.objects.filter(profile=profile).exists())
