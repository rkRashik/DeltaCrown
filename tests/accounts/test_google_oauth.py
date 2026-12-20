import pytest
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.db import connection

from apps.accounts.models import GoogleIdentity
from apps.siteui.templatetags.dc_avatar import user_avatar_url as navigation_avatar_url
from apps.siteui.templatetags.dc_avatar import user_default_avatar_url
from apps.user_profile.services.profile_context import build_public_profile_context_cached
from apps.user_profile.templatetags.user_avatar_tags import user_avatar_url

User = get_user_model()
GOOGLE_PHOTO = "https://lh3.googleusercontent.com/a/qa-photo=s96-c"

@pytest.mark.django_db
@pytest.mark.parametrize(("locale", "expected_language"), [("bn-BD", "bn"), ("fr-CA", "en")])
def test_google_oauth_creates_user_and_logs_in(client, settings, monkeypatch, locale, expected_language):
    # Fake settings
    settings.SITE_URL = "http://testserver"
    settings.GOOGLE_OAUTH_CLIENT_ID = "id"
    settings.GOOGLE_OAUTH_CLIENT_SECRET = "secret"

    client.get(reverse("account:google_login"))
    state = client.session["google_oauth_state"]

    # Monkeypatch exchange to avoid network
    from apps.accounts import oauth
    def fake_exchange(**kwargs):
        return {
            "sub": "sub123", "email": "guser@example.com", "email_verified": True, "hd": "example.com",
            "name": "G User", "picture": GOOGLE_PHOTO, "locale": locale,
        }
    monkeypatch.setattr(oauth, "exchange_code_for_userinfo", fake_exchange)

    # Call callback with state + code
    resp = client.get(reverse("account:google_callback"), {"state": state, "code": "dummy"})
    assert resp.status_code in (302, 301)
    assert resp.url == reverse("siteui:homepage")
    created = User.objects.get(email="guser@example.com")
    assert client.session["_auth_user_id"] == str(created.pk)
    assert created.profile.display_name == "G User"
    assert created.profile.preferred_language == expected_language
    assert user_avatar_url(created) == GOOGLE_PHOTO
    assert navigation_avatar_url(created) == GOOGLE_PHOTO


@pytest.mark.django_db
@pytest.mark.parametrize("has_upload", [False, True])
def test_google_oauth_syncs_existing_profiles_without_overwriting_user_choices(
    client, settings, monkeypatch, django_capture_on_commit_callbacks, has_upload,
):
    from apps.accounts import oauth

    settings.SITE_URL = "http://testserver"
    settings.GOOGLE_OAUTH_CLIENT_ID = "id"
    settings.GOOGLE_OAUTH_CLIENT_SECRET = "secret"
    user = User.objects.create_user(username=f"existing-{has_upload}", email="existing@example.com")
    GoogleIdentity.objects.create(user=user, google_sub="existing-sub", email=user.email)
    profile = user.profile
    profile.display_name = "OwnLobby Name" if has_upload else ""
    profile.preferred_language = "en" if has_upload else ""
    if has_upload:
        profile.avatar = "avatars/existing.png"
    profile.save()

    def callback(picture):
        client.get(reverse("account:google_login"))
        state = client.session["google_oauth_state"]
        monkeypatch.setattr(oauth, "exchange_code_for_userinfo", lambda **kwargs: {
            "sub": "existing-sub", "email": user.email, "email_verified": True,
            "name": "Google Name", "locale": "bn-BD", "picture": picture,
        })
        with django_capture_on_commit_callbacks(execute=True):
            return client.get(reverse("account:google_callback"), {"state": state, "code": "dummy"})

    def public_avatar_url():
        return build_public_profile_context_cached(None, user.username, "public", ["basic"])["profile"]["avatar_url"]

    previous_avatar_url = public_avatar_url()
    previous_navigation_url = navigation_avatar_url(user)
    if not has_upload:
        assert previous_avatar_url is None
        assert previous_navigation_url == user_default_avatar_url(user)
        assert user_avatar_url(user) == previous_navigation_url
    assert callback(GOOGLE_PHOTO).status_code == 302
    profile.refresh_from_db()
    assert profile.google_avatar_url == GOOGLE_PHOTO
    assert profile.display_name == ("OwnLobby Name" if has_upload else "Google Name")
    assert profile.preferred_language == ("en" if has_upload else "bn")
    expected_avatar_url = previous_avatar_url if has_upload else GOOGLE_PHOTO
    assert user_avatar_url(user) == expected_avatar_url
    assert navigation_avatar_url(user) == (previous_navigation_url if has_upload else GOOGLE_PHOTO)
    assert public_avatar_url() == expected_avatar_url

    assert callback("https://lh3.googleusercontent.com.evil.invalid/photo").status_code == 302
    profile.refresh_from_db()
    assert profile.google_avatar_url == GOOGLE_PHOTO


@pytest.mark.parametrize("value", [None, {}, "http://lh3.googleusercontent.com/a/photo", "https://lh3.googleusercontent.com@other.invalid/a/photo"])
def test_google_profile_rejects_invalid_photo_urls(value):
    from apps.accounts.oauth import profile_picture_url

    assert profile_picture_url(value) == ""


@pytest.mark.django_db
def test_google_avatar_database_default_is_available_to_older_code():
    user = User.objects.create_user(username="email-signup", email="email-signup@example.com")
    profile = user.profile
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE user_profile_userprofile SET google_avatar_url = DEFAULT WHERE id = %s RETURNING google_avatar_url",
            [profile.pk],
        )
        assert cursor.fetchone() == ("",)
