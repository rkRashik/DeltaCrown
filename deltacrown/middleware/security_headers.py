"""
Content Security Policy (CSP) middleware.

Generates a per-request nonce for inline ``<script>`` tags, replacing
``'unsafe-inline'`` in the ``script-src`` directive.

Usage in templates::

    <script nonce="{{ request.csp_nonce }}">…</script>
"""

import secrets

from django.conf import settings


class CSPMiddleware:
    """Set Content-Security-Policy header on all responses."""

    # Trusted CDN domains used in base templates
    CDN_SOURCES = (
        "https://cdn.tailwindcss.com",
        "https://cdn.jsdelivr.net",
        "https://cdnjs.cloudflare.com",
        "https://unpkg.com",
        "https://code.jquery.com",
    )
    FONT_SOURCES = (
        "https://fonts.googleapis.com",
        "https://fonts.gstatic.com",
    )
    ANALYTICS_SOURCES = (
        "https://www.googletagmanager.com",
        "https://www.google-analytics.com",
    )
    FRAME_SOURCES = (
        "https://www.youtube.com",
        "https://www.youtube-nocookie.com",
        "https://player.twitch.tv",
        "https://clips.twitch.tv",
        "https://www.facebook.com",
        "https://drive.google.com",
    )

    GOOGLE_UPLOAD_SOURCES = (
        "https://www.googleapis.com",
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Generate a unique nonce per request
        nonce = secrets.token_urlsafe(32)
        request.csp_nonce = nonce

        response = self.get_response(request)
        # Don't override if already set (e.g. by a view)
        if "Content-Security-Policy" not in response:
            # Admin requires 'unsafe-eval' for Unfold's Alpine.js expression evaluator
            is_admin = request.path.startswith("/admin/")
            match = getattr(request, "resolver_match", None)
            picker = bool(
                match and match.view_name == "toc:hub"
                and getattr(settings, "GOOGLE_DRIVE_PICKER_API_KEY", "")
                and getattr(settings, "GOOGLE_DRIVE_PICKER_APP_ID", "")
            )
            response["Content-Security-Policy"] = self._build_policy(
                nonce, unsafe_eval=is_admin, picker=picker
            )
            if picker:
                response["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
        return response

    def _build_policy(self, nonce: str, *, unsafe_eval: bool = False, picker: bool = False) -> str:
        cdn = " ".join(self.CDN_SOURCES)
        fonts = " ".join(self.FONT_SOURCES)
        analytics = " ".join(self.ANALYTICS_SOURCES)
        frames = " ".join(self.FRAME_SOURCES)
        google_uploads = " ".join(self.GOOGLE_UPLOAD_SOURCES)

        picker_scripts = " https://apis.google.com https://accounts.google.com/gsi/client" if picker else ""
        picker_styles = " https://accounts.google.com/gsi/style" if picker else ""
        picker_frames = " https://docs.google.com https://accounts.google.com" if picker else ""
        picker_connections = " https://accounts.google.com/gsi/" if picker else ""
        eval_token = " 'unsafe-eval'" if unsafe_eval else ""
        directives = [
            "default-src 'self'",
            f"script-src 'self' 'nonce-{nonce}' {cdn} {analytics}{eval_token}{picker_scripts}",
            # style-src keeps unsafe-inline — Tailwind CDN injects inline styles
            f"style-src 'self' 'unsafe-inline' {cdn} {fonts}{picker_styles}",
            f"font-src 'self' {fonts} {cdn}",
            f"img-src 'self' data: blob: https:",
            "media-src 'self' data: blob:",
            f"connect-src 'self' {analytics} {cdn} {google_uploads}{picker_connections} ws: wss:",
            f"frame-src 'self' {frames}{picker_frames}",
            "worker-src 'self'",
            "manifest-src 'self'",
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
        ]
        return "; ".join(directives)
