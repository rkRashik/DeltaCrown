"""Supabase quota outage: media degrades to placeholders, no retry storm, honest upload errors.

Synthetic only: no credentials, no network, no database.
"""
from types import SimpleNamespace
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError
from django.test import SimpleTestCase

from apps.common.media import origin, views
from apps.common.media.storage import ProtectedS3Storage
from apps.tournaments.services import screenshot_utils


def _s3_error(code="402", status=None):
    return ClientError({"Error": {"Code": code}, "ResponseMetadata": {"HTTPStatusCode": status or int(code)}}, "GetObject")


class BreakerTests(SimpleTestCase):
    def setUp(self):
        origin._open_until = 0.0
        self.addCleanup(setattr, origin, "_open_until", 0.0)

    def test_trip_opens_then_expires(self):
        self.assertFalse(origin.is_open())
        origin.trip()
        self.assertTrue(origin.is_open())
        origin._open_until = 0.0
        self.assertFalse(origin.is_open())

    def test_kill_switch(self):
        with patch.dict("os.environ", {"MEDIA_ORIGIN_DEGRADED": "1"}):
            self.assertTrue(origin.is_open())

    def test_private_read_failure_trips_but_404_does_not(self):
        storage = Mock(spec=ProtectedS3Storage)
        blob = SimpleNamespace(storage=storage, name="k")
        storage.open_stream_object.side_effect = _s3_error("NoSuchKey", 404)
        with self.assertRaises(Exception):
            views._serve_private_s3(blob)
        self.assertFalse(origin.is_open())
        storage.open_stream_object.side_effect = _s3_error("402")
        self.assertEqual(views._serve_private_s3(blob).status_code, 503)
        self.assertTrue(origin.is_open())

    def test_only_quota_and_outage_errors_count_as_provider_failures(self):
        from boto3.exceptions import S3UploadFailedError
        from botocore.exceptions import EndpointConnectionError
        for status in (402, 403, 429, 500, 503):
            self.assertTrue(origin.is_provider_error(_s3_error(str(status))), status)
        for status in (400, 404, 416):
            self.assertFalse(origin.is_provider_error(_s3_error(str(status))), status)
        self.assertTrue(origin.is_provider_error(EndpointConnectionError(endpoint_url="https://x")))
        self.assertTrue(origin.is_provider_error(S3UploadFailedError("upload failed")))
        self.assertFalse(origin.is_provider_error(ValueError("our bug")))

    def test_bad_request_does_not_trip(self):
        storage = Mock(spec=ProtectedS3Storage)
        storage.open_stream_object.side_effect = _s3_error("400")
        views.serve_derivative(storage, "k-400")
        self.assertFalse(origin.is_open())

    def test_open_breaker_makes_no_origin_call_for_derivatives(self):
        storage = Mock(spec=ProtectedS3Storage)
        origin.trip()
        self.assertEqual(views.serve_derivative(storage, "no-such-key-in-cache").status_code, 503)
        storage.open_stream_object.assert_not_called()

    def test_derivative_provider_error_trips(self):
        storage = Mock(spec=ProtectedS3Storage)
        storage.open_stream_object.side_effect = _s3_error("402")
        self.assertEqual(views.serve_derivative(storage, "k-fail").status_code, 503)
        self.assertTrue(origin.is_open())


class PlaceholderTests(SimpleTestCase):
    def test_initials_svg_is_cached_briefly_and_marked(self):
        user = SimpleNamespace(get_full_name=lambda: "Rashik Redwan", username="x")
        r = views._placeholder(SimpleNamespace(user=user))
        self.assertEqual(r["Content-Type"], "image/svg+xml")
        self.assertIn(">RR<", r.content.decode())
        self.assertEqual(r["Cache-Control"], "private, max-age=60")
        self.assertEqual(r["X-Media-Degraded"], "1")

    def test_bangla_name_and_markup_safety(self):
        bangla = views._placeholder(SimpleNamespace(name="রাশিক রেদওয়ান")).content.decode()
        self.assertIn(">রর<", bangla)
        hostile = views._placeholder(SimpleNamespace(name="<script>x</script> <b>y")).content.decode()
        self.assertNotIn("<script", hostile)
        self.assertIn(">OL<", hostile)

    def test_unknown_owner_falls_back(self):
        self.assertIn(">OL<", views._placeholder(SimpleNamespace()).content.decode())


class ScreenshotUploadTests(SimpleTestCase):
    def setUp(self):
        origin._open_until = 0.0
        self.addCleanup(setattr, origin, "_open_until", 0.0)
        env = {"SUPABASE_URL": "https://x.supabase.co", "SUPABASE_SERVICE_KEY": "k"}
        patcher = patch.dict("os.environ", env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_402_is_honest_and_trips_then_next_call_skips_network(self):
        with patch("requests.post", return_value=SimpleNamespace(status_code=402, text="quota")) as post:
            with self.assertRaises(screenshot_utils.ScreenshotUploadError) as ctx:
                screenshot_utils.upload_screenshot(b"x", "image/png", storage_path="a/b.png")
            self.assertEqual(ctx.exception.code, "storage_unavailable")
            self.assertIn("Messenger", str(ctx.exception))
            self.assertNotIn("402", str(ctx.exception))
            with self.assertRaises(screenshot_utils.ScreenshotUploadError):
                screenshot_utils.upload_screenshot(b"x", "image/png", storage_path="a/c.png")
            self.assertEqual(post.call_count, 1)


class DisputeEvidenceUploadTests(SimpleTestCase):
    """Organizer evidence upload: a storage outage is a clear 503, never a generic 500; other errors still raise."""

    def setUp(self):
        origin._open_until = 0.0
        self.addCleanup(setattr, origin, "_open_until", 0.0)

    def _post(self, upload=True, error=None):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from rest_framework.request import Request
        from rest_framework.test import APIRequestFactory
        from apps.tournaments.api.toc import disputes
        data = {"evidence_file": SimpleUploadedFile("a.png", b"x")} if upload else {"url": "https://e.x/a.png"}
        req = Request(APIRequestFactory().post("/x", data, format="multipart"), parsers=[p() for p in disputes.DisputeAddEvidenceView.parser_classes])
        req.user = SimpleNamespace(id=1)
        view = disputes.DisputeAddEvidenceView()
        view.tournament = SimpleNamespace(id=1)
        svc = patch.object(disputes.TOCDisputesService, "add_evidence",
                           side_effect=error, return_value={"id": 1})
        with svc as add, patch.object(disputes, "bump_toc_scopes"):
            return view.post(req, "slug", 5), add

    def test_open_breaker_rejects_file_without_calling_service(self):
        origin.trip()
        resp, add = self._post()
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.data["code"], "storage_unavailable")
        add.assert_not_called()

    def test_storage_error_becomes_503_and_trips(self):
        resp, _ = self._post(error=_s3_error("402"))
        self.assertEqual(resp.status_code, 503)
        self.assertTrue(origin.is_open())

    def test_link_only_evidence_still_works_during_outage(self):
        origin.trip()
        resp, add = self._post(upload=False)
        self.assertEqual(resp.status_code, 201)
        add.assert_called_once()

    def test_unrelated_errors_are_not_masked(self):
        with self.assertRaises(ValueError):
            self._post(error=ValueError("bug"))


class PlayerResultSubmissionTests(SimpleTestCase):
    """The score is saved even when the evidence image cannot be stored."""

    def setUp(self):
        origin._open_until = 0.0
        self.addCleanup(setattr, origin, "_open_until", 0.0)
        from apps.tournaments.views.match_room import _save_tolerating_storage_outage
        self.save = _save_tolerating_storage_outage

    def _submission(self, error=None, pending=True):
        sub = SimpleNamespace(proof_screenshot=SimpleNamespace(_committed=not pending), saves=0)
        def save():
            sub.saves += 1
            if error and sub.proof_screenshot is not None:
                raise error
        sub.save = save
        return sub

    def test_provider_failure_saves_score_without_image(self):
        sub = self._submission(error=_s3_error("402"))
        self.assertTrue(self.save(sub))
        self.assertIsNone(sub.proof_screenshot)
        self.assertEqual(sub.saves, 2)
        self.assertTrue(origin.is_open())

    def test_open_breaker_skips_the_doomed_upload(self):
        origin.trip()
        sub = self._submission(error=_s3_error("402"))
        self.assertTrue(self.save(sub))
        self.assertEqual(sub.saves, 1)  # never tried the storage

    def test_no_image_or_healthy_storage_is_untouched(self):
        sub = self._submission(pending=False)
        self.assertFalse(self.save(sub))
        self.assertEqual(sub.saves, 1)

    def test_non_provider_errors_still_raise(self):
        with self.assertRaises(ValueError):
            self.save(self._submission(error=ValueError("db bug")))
        with self.assertRaises(ClientError):
            self.save(self._submission(error=_s3_error("400")))


class EvidenceHoldTests(SimpleTestCase):
    """Required evidence cannot be bypassed by matching scores when the image was dropped."""

    def setUp(self):
        from apps.tournaments.views.match_room import _evidence_missing
        self.missing = _evidence_missing

    def test_required_and_missing_holds(self):
        with_file = SimpleNamespace(proof_screenshot="a.png", proof_screenshot_url="")
        without = SimpleNamespace(proof_screenshot=None, proof_screenshot_url="")
        self.assertTrue(self.missing(True, with_file, without))
        self.assertTrue(self.missing(True, with_file, None))

    def test_not_required_or_complete_does_not_hold(self):
        with_file = SimpleNamespace(proof_screenshot="a.png", proof_screenshot_url="")
        link_only = SimpleNamespace(proof_screenshot=None, proof_screenshot_url="https://x/y.png")
        without = SimpleNamespace(proof_screenshot=None, proof_screenshot_url="")
        self.assertFalse(self.missing(False, with_file, without))
        self.assertFalse(self.missing(True, with_file, link_only))
