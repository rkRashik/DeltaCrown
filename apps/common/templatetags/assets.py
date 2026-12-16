from __future__ import annotations

from django import template
from django.conf import settings
from django.templatetags.static import static

register = template.Library()


def _map_build(path: str, use_build: bool) -> str:
    """
    If use_build is True and the path is under src/, map to build/.
    e.g., src/js/helpers.js -> build/js/helpers.js
    """
    if use_build and path.startswith("src/"):
        return "build/" + path[len("src/") :]
    return path


@register.simple_tag(takes_context=True)
def asset(context, path: str | None = None) -> str:
    """
    Usage: {% asset 'src/js/helpers.js' %}
    Produces: /static/src/js/helpers.js?v=<STATIC_VERSION>

    If settings.USE_BUILD_ASSETS is True, maps to /static/build/... instead.

    Defensive:
      - If called without a path (e.g. inside an HTML comment), return "".
    """
    if not path:
        return ""
    use_build = getattr(settings, "USE_BUILD_ASSETS", False)
    version = getattr(settings, "STATIC_VERSION", "1")
    resolved = _map_build(path, use_build)
    url = static(resolved)
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}v={version}"


# ---------------------------------------------------------------------------
# Content-addressed static URLs
# ---------------------------------------------------------------------------
# With ManifestStaticFilesStorage (production) ``static()`` already returns a hashed file name. Anywhere else (local
# runs, rehearsals, a file missing from the manifest) the URL is stable while the bytes change, so a phone keeps the
# cached copy and mixes old and new generations of one screen. This tag appends a short content digest so a changed
# file is always a new URL, independent of cache headers or STATIC_VERSION.
import hashlib
import re
from pathlib import Path

from django.contrib.staticfiles import finders

_HASHED_NAME = re.compile(r"\.[0-9a-f]{12}\.[A-Za-z0-9]+$")
_DIGESTS: dict[str, tuple[float, str]] = {}


def _digest(path: str) -> str:
    located = finders.find(path)
    if not located:
        root = getattr(settings, "STATIC_ROOT", None)
        located = str(Path(root) / path) if root and (Path(root) / path).is_file() else None
    if not located:
        return ""
    stat = Path(located).stat()
    cached = _DIGESTS.get(path)
    if cached and cached[0] == stat.st_mtime:
        return cached[1]
    value = hashlib.sha1(Path(located).read_bytes()).hexdigest()[:10]
    _DIGESTS[path] = (stat.st_mtime, value)
    return value


@register.simple_tag
def static_hashed(path: str) -> str:
    """Usage: {% static_hashed 'tournaments/draw/broadcast/broadcast.css' %}"""
    url = static(path)
    if _HASHED_NAME.search(url.split("?", 1)[0]):
        return url
    digest = _digest(path)
    if not digest:
        return url
    return f"{url}{'&' if '?' in url else '?'}h={digest}"
