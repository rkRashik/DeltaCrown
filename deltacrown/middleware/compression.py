"""Selective gzip for text responses (EGR-07).

Measured locally: HTML/JSON compress 5-8x (Detail 153 KB -> 25 KB). Only text types are compressed; media,
streaming and SSE responses are never touched. Django's GZipMiddleware appends random padding to the gzip header
(BREACH mitigation) and Django masks the CSRF token per response. Responses that already carry a Content-Encoding
(WhiteNoise static, an edge-compressed upstream) are left alone by the parent class.
"""
from django.middleware.gzip import GZipMiddleware

# Media, streams, and every route that carries a credential or one-time token in the path or body (OAuth, JWT,
# password reset, quick-join and clip links): never worth BREACH exposure for a few hundred bytes.
SKIP_PREFIXES = (
    "/files/", "/media/", "/static/", "/notifications/stream", "/api/notifications/stream", "/ws/",
    "/accounts/google/", "/accounts/reset/", "/accounts/password_", "/api/token/", "/api/auth/", "/j/", "/clips/",
    "/accounts/login", "/accounts/logout", "/accounts/oauth", "/o/",
)
TEXT_TYPES = frozenset({
    "text/html", "application/json", "text/plain", "text/css", "application/javascript", "text/javascript",
    "application/xml", "text/xml", "image/svg+xml", "application/manifest+json",
})


class SelectiveGZipMiddleware(GZipMiddleware):
    def process_response(self, request, response):
        if response.streaming or request.path.startswith(SKIP_PREFIXES):
            return response
        if response.get("Content-Type", "").split(";")[0].strip().lower() not in TEXT_TYPES:
            return response
        if "no-transform" in response.get("Cache-Control", ""):
            return response
        return super().process_response(request, response)
