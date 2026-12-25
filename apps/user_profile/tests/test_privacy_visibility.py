"""Each Privacy & Visibility switch must hide its detail from other people's view of the profile."""
import datetime

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from apps.user_profile.models import PrivacySettings, SocialLink, UserProfile

pytestmark = pytest.mark.django_db

# flag -> (profile fields to fill, text that must vanish when the flag is off,
#          extra switches the detail also needs, whether the profile shows it at all)
CASES = {
    "show_real_name": ({"real_full_name": "Zephyrine Quolltail"}, "Zephyrine Quolltail", {}, False),
    "show_nationality": ({"nationality": "Quollandian"}, "Quollandian", {}, False),
    "show_country": ({"country": "NZ"}, "New Zealand", {}, True),
    "show_gender": ({"gender": "female"}, None, {}, False),
    "show_phone": ({"phone": "+8801999123456", "preferred_contact_method": "phone"}, "1999123456",
                   {"show_preferred_contact": True}, True),
    "show_email": ({"secondary_email": "zq-public@example.org", "secondary_email_verified": True,
                    "preferred_contact_method": "email"}, "zq-public@example.org", {}, True),
    "show_play_style": ({"play_style": "aggressive"}, None, {}, True),
    # a real choice with a distinctive label: "pc" matched random nonce text
    "show_device_platform": ({"device_platform": "CONSOLE_XBOX"}, None, {}, True),
    "show_active_hours": ({"active_hours": "21:00-23:30 BDT"}, "9:00 PM", {}, True),
    "show_roles": ({"main_role": "Quollmancer"}, "Quollmancer", {}, True),
}


def _owner():
    user = get_user_model().objects.create_user(username="zq_owner", email="zq@example.org", password="x-Strong-Pass-1")
    profile = UserProfile.objects.get_or_create(user=user)[0]
    return user, profile


def _label(profile, field):
    return getattr(profile, f"get_{field}_display")()


@pytest.mark.parametrize("flag", sorted(CASES))
def test_flag_hides_detail_from_visitors(flag):
    user, profile = _owner()
    fields, needle, extra, displayed = CASES[flag]
    for k, v in fields.items():
        setattr(profile, k, v)
    profile.save()
    if needle is None:
        needle = _label(profile, next(iter(fields)))
    privacy = PrivacySettings.objects.get_or_create(user_profile=profile)[0]
    privacy.is_private_account = False
    for k, v in extra.items():
        setattr(privacy, k, v)

    setattr(privacy, flag, True)
    privacy.save()
    shown = Client().get(f"/@{user.username}/").content.decode()

    setattr(privacy, flag, False)
    privacy.save()
    hidden = Client().get(f"/@{user.username}/").content.decode()

    if displayed:
        assert needle in shown, f"{flag}: '{needle}' never shown even when on"
    assert needle not in hidden, f"{flag}: '{needle}' still shown when off"


def test_social_links_hidden_when_off():
    user, profile = _owner()
    SocialLink.objects.create(user=user, platform="twitch", url="https://www.twitch.tv/zqquolltail")
    privacy = PrivacySettings.objects.get_or_create(user_profile=profile)[0]
    privacy.is_private_account = False
    privacy.show_social_links = True
    privacy.save()
    assert "zqquolltail" in Client().get(f"/@{user.username}/").content.decode()
    privacy.show_social_links = False
    privacy.save()
    assert "zqquolltail" not in Client().get(f"/@{user.username}/").content.decode()


def test_age_hidden_when_off():
    user, profile = _owner()
    profile.date_of_birth = datetime.date(1990, 6, 1)
    profile.save()
    privacy = PrivacySettings.objects.get_or_create(user_profile=profile)[0]
    privacy.is_private_account = False
    privacy.show_age = False
    privacy.save()
    body = Client().get(f"/@{user.username}/").content.decode()
    assert "1990" not in body
    age = (datetime.date.today() - datetime.date(1990, 6, 1)).days // 365
    assert f"{age} years" not in body and f">{age}<" not in body


def test_private_account_hides_story_from_visitors():
    user, profile = _owner()
    profile.profile_story = "Quolltail secret journey text"
    profile.save()
    privacy = PrivacySettings.objects.get_or_create(user_profile=profile)[0]
    privacy.is_private_account = True
    privacy.save()
    assert "Quolltail secret journey text" not in Client().get(f"/@{user.username}/").content.decode()


def test_teams_hidden_when_off():
    from apps.organizations.choices import MembershipRole, MembershipStatus
    from apps.organizations.tests.factories import TeamFactory, TeamMembershipFactory

    user, profile = _owner()
    team = TeamFactory.create_independent(created_by=user, name="Quolltail Raiders")
    TeamMembershipFactory(team=team, user=user, role=MembershipRole.OWNER, status=MembershipStatus.ACTIVE)
    profile.primary_team = team
    profile.save()
    privacy = PrivacySettings.objects.get_or_create(user_profile=profile)[0]
    privacy.is_private_account = False
    privacy.show_teams = True
    privacy.save()
    assert "Quolltail Raiders" in Client().get(f"/@{user.username}/").content.decode()
    privacy.show_teams = False
    privacy.save()
    assert "Quolltail Raiders" not in Client().get(f"/@{user.username}/").content.decode()
