"""
Dashboard helper utilities — safe model fetchers, formatters, fallbacks.

Extracted from views.py to reduce God-class size.
"""

from django.apps import apps
from django.utils.timesince import timesince as _timesince

from apps.common.media_urls import normalize_media_url
from apps.siteui.templatetags.dc_avatar import initials_avatar


def _safe_model(label: str):
    """Return model class or None — never raises."""
    try:
        return apps.get_model(*label.split("."))
    except Exception:
        return None


def _safe_qs(fn):
    """Run a queryset lambda, return [] on any error."""
    try:
        return fn()
    except Exception:
        return []


def _safe_int(fn, default=0):
    try:
        return fn()
    except Exception:
        return default


def _build_game_lookup():
    """Build {game_id: game_name} lookup from games.Game."""
    Game = _safe_model("games.Game")
    if not Game:
        return {}
    try:
        return {g.id: g.name for g in Game.objects.all().only("id", "name")}
    except Exception:
        return {}


def _normalize_media_url(raw_url: str, file_name: str = "") -> str:
    """Normalize media URL via shared resolver."""
    return normalize_media_url(raw_url, file_name)


def _ts(dt, now):
    """Format datetime as '2h ago' or empty string."""
    if not dt:
        return ''
    try:
        return _timesince(dt, now) + ' ago'
    except Exception:
        return ''


def _img_url(obj, field="logo"):
    """Safely extract image URL from a model field."""
    try:
        f = getattr(obj, field, None)
        if not f:
            return None
        return _normalize_media_url(getattr(f, "url", ""), getattr(f, "name", "")) or None
    except Exception:
        return None


_avatar_fallback = initials_avatar
