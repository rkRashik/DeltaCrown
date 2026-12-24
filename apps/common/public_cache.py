"""Best-effort caching for PUBLIC, reproducible listing data only.

Do NOT use for auth, sessions, throttling, payment, private user data or writes.
The builder must be safe to run on a cache miss or outage.
"""
from apps.siteui.cache_safe import safe_cache_get, safe_cache_set

_MISS = object()


def public_cache_get_or_set(key, builder, timeout):
    """A cache outage must not turn a public listing into a server error."""
    value = safe_cache_get(key, _MISS)
    if value is not _MISS:
        return value
    result = builder()  # Preserve real DB/application errors; never mask them.
    safe_cache_set(key, result, timeout)
    return result


# --- Ready-made pages for logged-out visitors -----------------------------------------------------
# On Render's free CPU a heavy public page costs seconds to build. Visitors without a session cookie
# all see the same HTML apart from two per-request values (the CSP nonce and the CSRF token), so the
# page is stored with placeholders and those two values are filled in fresh for every visitor.
import hashlib
import os
import re
from functools import wraps

from django.conf import settings
from django.http import HttpResponse
from django.middleware.csrf import _unmask_cipher_token, get_token

_NONCE_SLOT = b"__OL_PAGE_NONCE__"
_CSRF_SLOT = b"__OL_PAGE_CSRF__"
_TOKEN_RE = re.compile(rb"[A-Za-z0-9]{64}")
_SKIP_HEADERS = {"content-length", "set-cookie", "content-security-policy"}


def _cacheable_request(request):
    return (
        request.method == "GET"
        and settings.SESSION_COOKIE_NAME not in request.COOKIES
        and not getattr(getattr(request, "user", None), "is_authenticated", False)
        and getattr(request, "csp_nonce", None)
        and os.getenv("OWNLOBBY_ANON_PAGE_CACHE", "1") == "1"  # rollback switch, no deploy of code needed
    )


def _template_from(request, response):
    """The response body with this request's nonce and CSRF tokens swapped for placeholders, or None."""
    session = getattr(request, "session", None)
    messages = getattr(request, "_messages", None)
    if (
        response.status_code != 200
        or getattr(response, "streaming", False)
        or not response.get("Content-Type", "").startswith("text/html")
        or set(response.cookies) - {settings.CSRF_COOKIE_NAME}  # the CSRF cookie is re-issued per visitor
        or (session is not None and (session.modified or session.session_key))
        or (messages is not None and getattr(messages, "_queued_messages", None))
    ):
        return None
    body = response.content.replace(request.csp_nonce.encode(), _NONCE_SLOT)
    secret = request.META.get("CSRF_COOKIE")
    if secret:
        body = _TOKEN_RE.sub(
            lambda m: _CSRF_SLOT if _unmask_cipher_token(m.group().decode()) == secret else m.group(), body)
    headers = [(k, v) for k, v in response.items() if k.lower() not in _SKIP_HEADERS]
    return body, headers


def anon_page_cache(timeout):
    """Serve logged-out visitors a copy built at most `timeout` seconds ago; everyone else gets a fresh page."""
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not _cacheable_request(request):
                return view(request, *args, **kwargs)
            key = "anonpage:v1:" + hashlib.md5(request.get_full_path().encode()).hexdigest()
            hit = safe_cache_get(key, None)
            if hit is None:
                response = view(request, *args, **kwargs)
                if hasattr(response, "render") and callable(response.render) and not getattr(response, "is_rendered", True):
                    response = response.render()
                stored = _template_from(request, response)
                if stored:
                    safe_cache_set(key, stored, timeout)
                return response
            body, headers = hit
            body = body.replace(_NONCE_SLOT, request.csp_nonce.encode())
            body = body.replace(_CSRF_SLOT, get_token(request).encode())  # get_token also sets this visitor's cookie
            fresh = HttpResponse(body)
            for k, v in headers:
                fresh[k] = v
            return fresh
        return wrapped
    return decorator
