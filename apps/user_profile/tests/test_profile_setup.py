"""The first-visit profile setup appears once, only to the owner."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from apps.user_profile.models import UserProfile

pytestmark = pytest.mark.django_db


def test_setup_shows_once_to_owner_only():
    user = get_user_model().objects.create_user(username="ps_new", email="ps@example.org", password="x-Strong-Pass-1")
    UserProfile.objects.get_or_create(user=user)
    other = Client()
    assert 'id="ps-dialog"' not in other.get("/@ps_new/").content.decode()

    me = Client()
    me.force_login(user)
    assert 'id="ps-dialog"' in me.get("/@ps_new/").content.decode()
    assert UserProfile.objects.get(user=user).system_settings.get("profile_setup_seen") is True
    assert 'id="ps-dialog"' not in me.get("/@ps_new/").content.decode()
