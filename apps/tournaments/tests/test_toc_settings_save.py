"""Settings saves: companion values, social URL validation and image upload checks."""
from types import SimpleNamespace

from django.core.files.uploadedfile import SimpleUploadedFile

from apps.tournaments.api.toc.settings_service import TOCSettingsService

validate = TOCSettingsService._validate_settings_payload


def test_toggle_is_judged_against_the_stored_companion_value():
    stored = {"entry_fee_amount": 100, "no_show_timeout_minutes": 5}
    errors, _ = validate({"has_entry_fee": True, "enable_no_show_timer": True}, existing=stored)
    assert errors == {}


def test_toggle_without_any_companion_value_is_still_rejected():
    errors, _ = validate({"enable_no_show_timer": True}, existing={"no_show_timeout_minutes": 0})
    assert "no_show_timeout_minutes" in errors


def test_invalid_twitter_url_is_reported_on_its_field():
    errors, _ = validate({"social_twitter": "@ownlobby"})
    assert "social_twitter" in errors


def test_non_image_upload_is_refused_before_anything_is_saved():
    tournament = SimpleNamespace(banner_image=None)  # no save() available: reaching it would fail
    result = TOCSettingsService.upload_file(
        tournament, "banner_image", SimpleUploadedFile("banner.png", b"not an image", content_type="image/png"),
    )
    assert result == {"error": "Use a JPG, PNG, GIF or WebP image."}
