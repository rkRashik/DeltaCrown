"""Automatic usernames come from the email local-part, never the whole address or a display name."""
import pytest
from django.contrib.auth import get_user_model

from apps.accounts import views
from apps.accounts.models import PendingSignup

pytestmark = pytest.mark.django_db
User = get_user_model()


@pytest.mark.parametrize("email,expected", [
    ("John.Doe+cup@example.com", "johndoecup"),
    ("..__@example.com", "user"),
    ("a" * 200 + "@example.com", "a" * 64),
])
def test_normalised_from_local_part(email, expected):
    assert views.unique_username_from(email) == expected


def test_numeric_suffix_is_case_insensitive_and_respects_length():
    User.objects.create_user(username="Rahim", email="x@example.com")
    PendingSignup.objects.create(email="y@example.com", username="rahim1", password_hash="!x")
    assert views.create_user_from_email("rahim@example.com").username == "rahim2"
    User.objects.create_user(username="b" * 64, email="b@example.com")
    assert views.unique_username_from("b" * 90 + "@example.org") == "b" * 63 + "1"


def test_own_unfinished_signup_does_not_block_the_name():
    PendingSignup.objects.create(email="karim@example.com", username="karim", password_hash="!x")
    assert views.unique_username_from("karim@example.com") == "karim"


def test_retries_when_another_request_takes_the_name(monkeypatch):
    User.objects.create_user(username="nila", email="first@example.com")
    names = iter(["nila", "nila1"])
    monkeypatch.setattr(views, "unique_username_from", lambda email: next(names))
    assert views.create_user_from_email("nila@example.com").username == "nila1"


def test_google_name_is_the_display_name_not_the_username(rf, monkeypatch):
    user, _identity, created = views._resolve_google_user(
        request=rf.get("/"), sub="sub-1", email="redwan.r@example.com", email_verified=True, name="Gamer Name", hosted_domain="example.com")
    assert created and user.username == "redwanr"
