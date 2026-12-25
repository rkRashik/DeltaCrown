import pytest
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.test import Client

from apps.user_profile.models import UserProfile

pytestmark = pytest.mark.django_db
PW = "x-Strong-Pass-1"


def _login(username):
    c = Client()
    assert c.login(username=username, password=PW)
    return c


def test_sessions_are_counted_and_logged_out_per_user():
    User = get_user_model()
    me = User.objects.create_user(username="sr_me", email="sr_me@example.org", password=PW)
    other = User.objects.create_user(username="sr_other", email="sr_other@example.org", password=PW)
    a, b = _login("sr_me"), _login("sr_me")
    _login("sr_other")

    keys = UserProfile.objects.get(user=me).system_settings["session_keys"]
    assert len(keys) == 2

    info = a.get("/me/settings/security/sessions/info/").json()
    assert info["total_active_sessions"] == 2

    out = a.post("/me/settings/security/sessions/logout-others/").json()
    assert out["sessions_deleted"] == 1
    assert b.get("/me/settings/security/sessions/info/").status_code in (302, 401, 403)
    assert a.get("/me/settings/security/sessions/info/").json()["total_active_sessions"] == 1
    # the other user's session is untouched
    assert Session.objects.count() == 2
    assert other.pk


def test_first_lookup_seeds_sessions_started_before_tracking():
    User = get_user_model()
    me = User.objects.create_user(username="sr_old", email="sr_old@example.org", password=PW)
    c = _login("sr_old")
    _login("sr_old")
    p = UserProfile.objects.get(user=me)
    p.system_settings = {}
    p.save(update_fields=["system_settings"])
    assert c.get("/me/settings/security/sessions/info/").json()["total_active_sessions"] == 2
    assert len(UserProfile.objects.get(user=me).system_settings["session_keys"]) == 2
