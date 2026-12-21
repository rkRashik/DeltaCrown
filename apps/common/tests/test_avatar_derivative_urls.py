"""MED-04/05: avatar URLs use the governed derivatives; originals and private evidence are untouched. Synthetic data."""
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import Client, override_settings

from apps.common.media import derivatives
from apps.common.tests.test_public_image_derivatives import _close, keys, png, stored  # noqa: F401

User = get_user_model()
ON = override_settings(OWNLOBBY_PUBLIC_DERIVATIVES=True)


def _profile(db, stored, name="av-user"):
    user = User.objects.create_user(username=name, email=f"{name}@example.test")
    profile = user.profile
    profile.avatar.save("me.png", ContentFile(png(1200, 1200)))
    stored.append(("x", profile.avatar.name))
    profile.refresh_from_db()
    return user, profile


def test_avatar_url_is_original_when_off_and_derivative_when_on(db, stored):
    _, profile = _profile(db, stored)
    with override_settings(OWNLOBBY_PUBLIC_DERIVATIVES=False):
        assert profile.get_avatar_url("icon") == profile.avatar.url
    with ON:
        assert "/files/derived/user_profile.userprofile/avatar/" in profile.get_avatar_url("icon")
        assert profile.get_avatar_url("icon").split("/")[-2] == "icon"
        assert profile.get_avatar_url().split("/")[-2] == "thumb"  # default for lists
        assert profile.get_avatar_url(None) == profile.avatar.url  # explicit original
        # a variant the field does not keep falls back to the original instead of a dead URL
        assert derivatives.variant_url(profile.avatar, "hero") == profile.avatar.url


def test_no_avatar_falls_back_to_google_or_none(db):
    user = User.objects.create_user(username="av-none", email="av-none@example.test")
    with ON:
        assert user.profile.get_avatar_url("icon") is None
        user.profile.google_avatar_url = "https://lh3.example.test/a"
        assert user.profile.get_avatar_url("icon") == "https://lh3.example.test/a"


def test_avatars_keep_only_icon_thumb_card(db, stored):
    _, profile = _profile(db, stored)
    with ON:
        assert derivatives.generate(profile.avatar) == "generated"
    present = sorted(v for v, k in keys(profile.avatar).items() if profile.avatar.storage.exists(k))
    assert present == ["card", "icon", "thumb"]


def test_missing_derivative_redirects_to_the_authorized_original(db, stored):
    _, profile = _profile(db, stored)
    with ON:
        response = Client().get(profile.get_avatar_url("icon"))  # nothing generated yet
    assert response.status_code == 302 and response["Location"].startswith("/files/user_profile.userprofile/avatar/")


def test_public_profile_gets_a_bounded_window_private_never_and_304_is_authorized(db, stored):
    owner, profile = _profile(db, stored)
    with ON:
        derivatives.generate(profile.avatar)
        url = profile.get_avatar_url("icon")
        stranger = Client()
        response = stranger.get(url)
        assert response.status_code == 200 and response["Cache-Control"] == "private, max-age=120, must-revalidate"
        etag = response["ETag"]
        _close(response)
        assert stranger.get(url, HTTP_IF_NONE_MATCH=etag).status_code == 304
        from apps.user_profile.models_main import PrivacySettings
        PrivacySettings.objects.update_or_create(user_profile=profile, defaults={"is_private_account": True})
        assert stranger.get(url, HTTP_IF_NONE_MATCH=etag).status_code == 404  # validator never bypasses authorization
        mine = Client()
        mine.force_login(owner)
        again = mine.get(url, HTTP_IF_NONE_MATCH=etag)
        assert again.status_code == 304 and again["Cache-Control"] == "private, no-cache"


def test_private_evidence_payment_and_kyc_never_get_derivatives_or_a_freshness_window():
    from types import SimpleNamespace
    from apps.common.media.policy import KNOWN_FIELDS, PUBLIC_FIELDS
    private = KNOWN_FIELDS - PUBLIC_FIELDS
    assert any(label.endswith(("kyc", "kycsubmission", "payment", "formresponse", "disputeevidence")) or "kyc" in label for label, _ in private)
    for label, field in private:
        assert (label, field) not in derivatives.ALLOWED
        assert derivatives.response_cache_control(SimpleNamespace(), label, field) == "private, no-cache"
        assert derivatives.variants_for(label, field) == tuple(derivatives.VARIANTS)  # irrelevant: never generated


def test_flag_off_urls_are_exactly_the_original_urls(db, stored):
    _, profile = _profile(db, stored, "av-off")
    with override_settings(OWNLOBBY_PUBLIC_DERIVATIVES=False):
        for variant in ("icon", "thumb", "card", None, "bogus"):
            assert profile.get_avatar_url(variant) == profile.avatar.url


def test_stale_version_after_reupload_serves_nothing_from_the_old_derivative(db, stored):
    _, profile = _profile(db, stored, "av-stale")
    with ON:
        derivatives.generate(profile.avatar)
        old = profile.get_avatar_url("icon")
        profile.avatar.save("new.png", ContentFile(png(800, 800)))
        stored.append(("x", profile.avatar.name))
        profile.refresh_from_db()
        response = Client().get(old)
        assert response.status_code == 302 and response["Location"].startswith("/files/user_profile.userprofile/avatar/")
        assert old != profile.get_avatar_url("icon")  # new upload, new version in the URL


def test_derivative_requests_for_a_private_account_stay_404_for_strangers_with_and_without_a_validator(db, stored):
    from apps.user_profile.models_main import PrivacySettings
    _, profile = _profile(db, stored, "av-priv")
    with ON:
        derivatives.generate(profile.avatar)
        url = profile.get_avatar_url("thumb")
        PrivacySettings.objects.update_or_create(user_profile=profile, defaults={"is_private_account": True})
        stranger = Client()
        assert stranger.get(url).status_code == 404
        assert stranger.get(url, HTTP_IF_NONE_MATCH='"anything"').status_code == 404
