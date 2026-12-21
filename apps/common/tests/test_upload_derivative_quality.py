"""MED-06: derivatives of new uploads are oriented, metadata-free, keep transparency/aspect, never touch the original."""
import io
from io import StringIO
from unittest.mock import patch

import pytest

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from PIL import Image

from apps.common.media import derivatives
from apps.common.tests.test_public_image_derivatives import game, keys, stored  # noqa: F401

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


def _noise_png(side=300):
    buf = io.BytesIO()
    Image.effect_noise((side, side), 60).convert("RGB").save(buf, "PNG")
    return buf.getvalue()


def _run(*args):
    out = StringIO()
    try:
        call_command("generate_image_derivatives", "--apply", "--model", "user_profile.userprofile", *args, stdout=out)
    except CommandError as exc:
        return out.getvalue() + f"ERROR {exc}"
    return out.getvalue()


def _icon(p):
    return p.avatar.storage.exists(keys(p.avatar)["icon"])


def test_budget_is_enforced_before_each_record_and_resume_loses_nothing(db, stored):
    data = _noise_png()
    ps = [_avatar(stored, data, f"av-b{i}") for i in range(3)]
    one = len(data) / 1048576
    with ON:
        out = _run("--limit", "10", "--max-source-mb", str(one * 1.5))
        assert "more remain (stopped on budget" in out and f"--after-pk {ps[0].pk}" in out
        assert [_icon(p) for p in ps] == [True, False, False]  # the second image was never read
        out = _run("--limit", "10", "--max-source-mb", str(one * 1.5), "--after-pk", str(ps[0].pk))
        assert [_icon(p) for p in ps] == [True, True, False] and f"--after-pk {ps[1].pk}" in out
        out = _run("--limit", "10", "--after-pk", str(ps[1].pk))
        assert "complete" in out and all(_icon(p) for p in ps)


def test_a_record_larger_than_the_budget_is_reported_not_skipped(db, stored):
    p = _avatar(stored, _noise_png(), "av-huge")
    with ON:
        out = _run("--max-source-mb", "0.001")
    assert "ERROR" in out and f"Record {p.pk} alone needs" in out and not _icon(p)


def test_every_field_of_a_record_counts_against_the_budget(db, stored, game):
    from apps.games.models.game import Game
    for f in ("icon", "logo"):
        getattr(game, f).save(f"{f}.png", ContentFile(_noise_png()))
        stored.append(("private_media", getattr(game, f).name))
    size = game.icon.size / 1048576
    out = StringIO()
    with ON, pytest.raises(CommandError, match="alone needs"):  # one field fits 1.5x, the record (two fields) does not
        call_command("generate_image_derivatives", "--apply", "--model", "games.game", "--max-source-mb", str(size * 1.5), stdout=out)
    assert Game.objects.filter(pk=game.pk).exists() and not game.icon.storage.exists(keys(game.icon)["icon"])


def test_arguments_are_validated(db):
    for args in (("--max-source-mb", "-1"), ("--max-source-mb", "nan"), ("--sleep", "-1"), ("--sleep", "61"),
                 ("--sleep", "inf"), ("--max-errors", "0"), ("--pk", "1,x"), ("--pk", "1", "--after-pk", "2")):
        with ON:
            assert "ERROR" in _run(*args), args


def test_repeated_provider_failures_abort_without_losing_records(db, stored):
    data = _noise_png(120)
    ps = [_avatar(stored, data, f"av-e{i}") for i in range(5)]
    calls = []

    def flaky(blob, *a, **k):
        calls.append(1)
        return "error"
    with ON, patch.object(derivatives, "generate", flaky):
        out = _run("--limit", "10", "--max-errors", "2")
    assert len(calls) == 2  # stopped after two consecutive failures, did not hammer the provider
    assert "stopped on errors" in out and "ERROR" in out and f"--pk {ps[0].pk},{ps[1].pk}" in out
    assert f"--after-pk 0" in out  # cursor did not move past the first failure
    with ON:
        out = _run("--pk", f"{ps[0].pk},{ps[1].pk}")  # explicit retry list works once storage recovers
    assert _icon(ps[0]) and _icon(ps[1]) and not _icon(ps[2])
    for p in ps:
        assert p.avatar.storage.exists(p.avatar.name)  # originals untouched


def test_deferred_images_are_listed_and_do_not_block_the_cursor(db, stored):
    big, small = _avatar(stored, _noise_png(200), "av-d0"), _avatar(stored, _noise_png(60), "av-d1")
    with ON, override_settings(MEDIA_DERIVATIVE_MAX_PIXELS=10_000):
        out = _run("--limit", "10")
    assert "too_large" in out and f"--pk {big.pk}" in out and "complete" in out and _icon(small)
