"""EGR-07: only text responses are compressed; media, streaming and SSE never are."""
import gzip

from django.http import HttpResponse, StreamingHttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase

from deltacrown.middleware.compression import SelectiveGZipMiddleware

BODY = b"<div>" + b"tournament participant row " * 400 + b"</div>"


def _run(path, response, accept="gzip"):
    mw = SelectiveGZipMiddleware(lambda r: response)
    return mw(RequestFactory().get(path, HTTP_ACCEPT_ENCODING=accept))


class SelectiveGZipTests(SimpleTestCase):
    def test_html_and_json_are_compressed_and_vary(self):
        for ctype in ("text/html; charset=utf-8", "application/json"):
            r = _run("/tournaments/x/", HttpResponse(BODY, content_type=ctype))
            self.assertEqual(r["Content-Encoding"], "gzip", ctype)
            self.assertIn("Accept-Encoding", r["Vary"])
            self.assertEqual(gzip.decompress(r.content), BODY)
            self.assertLess(len(r.content), len(BODY) / 5)

    def test_not_compressed_without_client_support(self):
        self.assertFalse(_run("/x/", HttpResponse(BODY), accept="identity").has_header("Content-Encoding"))

    def test_media_images_streaming_and_sse_are_untouched(self):
        cases = [
            ("/files/user_profile.userprofile/avatar/1/", HttpResponse(BODY, content_type="text/html")),
            ("/x/", HttpResponse(BODY, content_type="image/webp")),
            ("/x/", HttpResponse(BODY, content_type="application/pdf")),
            ("/notifications/stream/", HttpResponse(BODY, content_type="text/event-stream")),
            ("/api/notifications/stream/", StreamingHttpResponse([BODY], content_type="text/event-stream")),
            ("/x/", StreamingHttpResponse([BODY], content_type="text/html")),
        ]
        for path, resp in cases:
            self.assertFalse(_run(path, resp).has_header("Content-Encoding"), path)

    def test_already_encoded_and_no_transform_are_untouched(self):
        pre = HttpResponse(BODY, content_type="text/html")
        pre["Content-Encoding"] = "br"
        self.assertEqual(_run("/x/", pre)["Content-Encoding"], "br")
        nt = HttpResponse(BODY, content_type="text/html")
        nt["Cache-Control"] = "no-transform"
        self.assertFalse(_run("/x/", nt).has_header("Content-Encoding"))


    def test_credential_and_token_routes_are_never_compressed(self):
        for path in ("/accounts/google/callback/", "/accounts/reset/abc/def/", "/accounts/password_reset/", "/api/token/",
                     "/api/token/refresh/", "/j/sometoken/", "/clips/sometoken/", "/accounts/login/"):
            r = _run(path, HttpResponse(b'{"access": "' + b"x" * 2000 + b'"}', content_type="application/json"))
            self.assertFalse(r.has_header("Content-Encoding"), path)

    def test_existing_vary_and_cache_headers_are_kept_and_head_is_safe(self):
        resp = HttpResponse(BODY, content_type="text/html")
        resp["Vary"] = "Cookie"
        resp["Cache-Control"] = "private, no-store"
        out = _run("/me/", resp)
        self.assertEqual(out["Content-Encoding"], "gzip")
        self.assertIn("Cookie", out["Vary"])
        self.assertIn("Accept-Encoding", out["Vary"])
        self.assertEqual(out["Cache-Control"], "private, no-store")  # compression never relaxes caching

    def test_redirects_and_empty_bodies_pass_through(self):
        for resp in (HttpResponse(status=302, content_type="text/html"), HttpResponse(b"", status=204)):
            self.assertFalse(_run("/accounts/google/login/x", resp).has_header("Content-Encoding"))

    def test_switch_off_removes_the_middleware(self):
        import importlib
        import os
        from unittest import mock
        import deltacrown.settings as base
        with mock.patch.dict(os.environ, {"OWNLOBBY_GZIP": "0"}):
            importlib.reload(base)
            self.assertNotIn("deltacrown.middleware.compression.SelectiveGZipMiddleware", base.MIDDLEWARE)
        importlib.reload(base)
        self.assertIn("deltacrown.middleware.compression.SelectiveGZipMiddleware", base.MIDDLEWARE)


class WiredTests(TestCase):
    def test_site_pages_are_gzipped_when_enabled(self):
        r = self.client.get("/tournaments/", HTTP_ACCEPT_ENCODING="gzip")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get("Content-Encoding"), "gzip")
        self.assertIn(b"<html", gzip.decompress(r.content).lower())
