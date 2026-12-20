"""MED-06: derivatives of new uploads are oriented, metadata-free, keep transparency/aspect, never touch the original."""
import io
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import override_settings
from PIL import Image

from apps.common.media import derivatives
from apps.common.tests.test_public_image_derivatives import keys, stored  # noqa: F401

User = get_user_model()
ON = override_settings(OWNLOBBY_PUBLIC_DERIVATIVES=True)


def _avatar(stored, data, name="u", ext="png"):
    user = User.objects.create_user(username=name, email=f"{name}@example.test")
    profile = user.profile
    profile.avatar.save(f"{name}.{ext}", ContentFile(data))
    stored.append(("x", profile.avatar.name))
    profile.refresh_from_db()
    return profile


def _open(profile, variant):
    with profile.avatar.storage.open(keys(profile.avatar)[variant], "rb") as fh:
        raw = fh.read()
    return raw, Image.open(io.BytesIO(raw))


def test_exif_rotation_is_applied_and_metadata_dropped_original_unchanged(db, stored):
    img = Image.new("RGB", (600, 300), (200, 30, 30))  # landscape on disk, EXIF says rotate 90: portrait when shown
    exif = Image.Exif()
    exif[0x0112] = 6
    exif[0x010F] = "PRIVATE-CAMERA-MAKER"
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif)
    original = buf.getvalue()
    profile = _avatar(stored, original, "av-exif", "jpg")
    with ON:
        assert derivatives.generate(profile.avatar) == "generated"
    raw, thumb = _open(profile, "thumb")
    assert thumb.width < thumb.height  # rotated; aspect ratio preserved (300 x 600 -> 160 x 320)
    assert abs(thumb.width / thumb.height - 0.5) < 0.02
    assert b"PRIVATE-CAMERA-MAKER" not in raw and not thumb.getexif()
    with profile.avatar.storage.open(profile.avatar.name, "rb") as fh:
        assert fh.read() == original  # the original is byte-identical


def test_transparency_survives_and_nothing_is_upscaled(db, stored):
    img = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    img.paste((255, 0, 0, 255), (25, 25, 75, 75))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    profile = _avatar(stored, buf.getvalue(), "av-alpha")
    with ON:
        derivatives.generate(profile.avatar)
    _, thumb = _open(profile, "thumb")
    assert thumb.size == (100, 100) and "A" in thumb.convert("RGBA").getbands()
    assert thumb.convert("RGBA").getpixel((2, 2))[3] == 0  # still transparent at the corner


def test_oversized_sources_are_skipped_not_decoded(db, stored):
    with override_settings(MEDIA_DERIVATIVE_MAX_PIXELS=1000, OWNLOBBY_PUBLIC_DERIVATIVES=True):
        buf = io.BytesIO()
        Image.new("RGB", (200, 200), "blue").save(buf, "PNG")
        big = _avatar(stored, buf.getvalue(), "av-big")
        assert derivatives.generate(big.avatar) == "too_large"


def test_backfill_read_budget_stops_the_run_and_reports_bytes(db, stored):
    buf = io.BytesIO()
    Image.effect_noise((400, 400), 60).convert("RGB").save(buf, "PNG")
    profiles = [_avatar(stored, buf.getvalue(), f"av-bud{i}") for i in range(3)]
    out = StringIO()
    with ON:
        call_command("generate_image_derivatives", "--apply", "--model", "user_profile.userprofile",
                     "--limit", "10", "--max-source-mb", "0.0001", stdout=out)
    text = out.getvalue()
    assert "more remain" in text and "read budget" in text  # stopped on the byte budget, resumable
    done = sum(profiles[0].avatar.storage.exists(keys(p.avatar)["icon"]) for p in profiles)
    assert 1 <= done < 3
