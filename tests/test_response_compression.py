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


class WiredTests(TestCase):
    def test_site_pages_are_gzipped_when_enabled(self):
        r = self.client.get("/tournaments/", HTTP_ACCEPT_ENCODING="gzip")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get("Content-Encoding"), "gzip")
        self.assertIn(b"<html", gzip.decompress(r.content).lower())
