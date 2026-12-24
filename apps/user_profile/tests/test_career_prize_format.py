"""Career prizes are shown in taka, the platform currency, and no prize is a dash rather than "$0"."""
from apps.user_profile.services.career_tab_service import CareerTabService


def test_prize_amounts_use_taka():
    f = CareerTabService.format_prize_amount
    assert f(0) == "\u2014" and f(None) == "\u2014"
    assert f(500) == "\u09f3500"
    assert f(12000) == "\u09f312k"
    assert f(1_500_000) == "\u09f31.5M"
