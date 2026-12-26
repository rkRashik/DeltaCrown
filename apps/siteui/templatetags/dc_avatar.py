# apps/siteui/templatetags/dc_avatar.py
from types import SimpleNamespace
from urllib.parse import quote
from zlib import crc32

from django import template
from django.utils.html import escape

from apps.common.media_urls import field_file_url, normalize_media_url

register = template.Library()

# Muted brand-compatible tones for initials avatars (ivory text stays readable on all of them).
AVATAR_GRADIENTS = [
    ("6B5428", "9A7A3A"),  # bronze
    ("3A4A5C", "586E86"),  # slate
    ("4A3A5C", "6E5A86"),  # plum
    ("2F4F46", "4C7A6B"),  # pine
    ("5C3A3A", "864F4F"),  # clay
    ("3F3F3F", "666666"),  # graphite
]

def _get_user_initials(user):
    """Generate 1-2 character initials from user's name or username."""
    # Try full name first
    full_name = getattr(user, 'get_full_name', lambda: '')()
    if full_name and full_name.strip():
        parts = full_name.strip().split()
        if len(parts) >= 2:
            return f"{parts[0][0]}{parts[1][0]}".upper()
        return parts[0][0].upper()
    
    # Fallback to username
    username = getattr(user, 'username', 'U')
    return username[0].upper() if username else 'U'

def _generate_initials_avatar(user):
    """Generate a modern esports-style SVG avatar with user initials."""
    initials = escape(_get_user_initials(user))
    
    # Pick gradient based on user ID or username hash for consistency
    user_id = getattr(user, 'id', 0) or 0
    gradient_idx = user_id % len(AVATAR_GRADIENTS)
    color1, color2 = AVATAR_GRADIENTS[gradient_idx]
    
    # SVG with gradient background and centered initials
    svg = f"""<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>
        <defs>
            <linearGradient id='grad{user_id}' x1='0%' y1='0%' x2='100%' y2='100%'>
                <stop offset='0%' style='stop-color:#{color1};stop-opacity:1'/>
                <stop offset='100%' style='stop-color:#{color2};stop-opacity:1'/>
            </linearGradient>
        </defs>
        <rect width='100' height='100' fill='url(#grad{user_id})'/>
        <text x='50' y='50' font-family='Arial,sans-serif' font-size='45' font-weight='700' 
              fill='#F6F1E7' text-anchor='middle' dominant-baseline='central'>{initials}</text>
    </svg>"""
    
    return f"data:image/svg+xml;utf8,{quote(svg)}"

def initials_avatar(name):
    """The same picture for a name alone: a team, an event, or a player we only know by name."""
    name = str(name or 'Player')
    return _generate_initials_avatar(SimpleNamespace(username=name, get_full_name=lambda: name, id=crc32(name.encode())))


def _get(obj, name):
    try:
        v = getattr(obj, name)
    except Exception:
        return None
    if callable(v):
        try:
            v = v()
        except Exception:
            return None
    return v


def _append_candidate(candidates, value):
    if not value:
        return

    url = ""
    try:
        # FieldFile / ImageField values
        url = field_file_url(value)
        if url and getattr(value, "instance", None) is not None and hasattr(value, "field"):
            from apps.common.media.derivatives import variant_url
            url = variant_url(value, "thumb")  # resized WebP when derivatives are on, otherwise unchanged
    except Exception:
        url = ""

    if not url:
        try:
            url = normalize_media_url(str(value), "")
        except Exception:
            url = ""

    if url and url not in candidates:
        candidates.append(url)


def _avatar_candidates(user):
    candidates = []

    # Profile avatar is the primary source of truth.
    profile = _get(user, "profile")
    if profile:
        for name in ("avatar", "photo", "image", "picture", "avatar_url"):
            _append_candidate(candidates, _get(profile, name))

    # Fallback to user-level fields for compatibility.
    for name in ("avatar", "photo", "image", "picture", "avatar_url"):
        _append_candidate(candidates, _get(user, name))

    if profile:
        _append_candidate(candidates, _get(profile, "google_avatar_url"))

    return candidates

@register.simple_tag
def user_avatar_url(user, default=None):
    """
    Returns avatar URL for a user, or generates modern esports-style initials avatar.
    Uses an uploaded avatar, a Google photo, or the default initials avatar.
    Never raises; always returns a usable string.
    """
    if not user:
        return default or DEFAULT_AVATAR_DATA_URI

    if getattr(user, "is_authenticated", False):
        for candidate in _avatar_candidates(user):
            if candidate:
                return candidate

    # No usable avatar found - generate modern initials avatar.
    return default or _generate_initials_avatar(user)


@register.simple_tag
def user_default_avatar_url(user):
    """Return the initials avatar for use when a chosen image fails to load."""
    return _generate_initials_avatar(user)


# Legacy constant for backward compatibility
DEFAULT_AVATAR_DATA_URI = _generate_initials_avatar(type('User', (), {'id': 0, 'username': 'U', 'is_authenticated': False})())
