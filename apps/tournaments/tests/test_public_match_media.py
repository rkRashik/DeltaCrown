import json

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from django.test import AsyncRequestFactory, Client
from django.urls import reverse
from django.utils import timezone

from apps.tournaments.models import Match
from apps.tournaments.models.clip import ClipSubmission
from apps.tournaments.services import google_drive_clips as gdrive
from apps.tournaments.services.youtube_playback import parse_video_id
from apps.tournaments.tests.test_share_clips import _connect_drive, _make_tournament, _make_user
from apps.tournaments.views.clips import MatchClipStreamView


@pytest.mark.django_db
def test_public_media_shows_all_kinds_and_excludes_private_and_wrong_match():
    organizer = _make_user("public_media_owner")
    tournament = _make_tournament(organizer)
    match = Match.objects.create(tournament=tournament, round_number=1, match_number=1, state=Match.COMPLETED)
    other = Match.objects.create(tournament=tournament, round_number=1, match_number=2, state=Match.COMPLETED)

    def video(title, kind="clip", *, published=True, assigned=match):
        return ClipSubmission.objects.create(
            tournament=tournament, match=assigned, kind=kind, display_title=title,
            original_filename="private-source-name.mp4", drive_filename="internal-drive-name.mp4",
            file_size_bytes=100, status=ClipSubmission.STATUS_COMPLETED,
            drive_file_id="SyntheticDriveFile12345", duration_ms=68_000, expires_at=timezone.now(),
            is_published=published,
        )

    for index in range(8):
        video(f"Short moment {index}")
    video("Closing highlight", "highlight")
    full = video("Complete broadcast", "full_match")
    video("unpublished-marker", published=False)
    elsewhere = video("wrong-match-marker", assigned=other)
    client = Client()
    match_url = reverse("tournaments:match_detail", args=[tournament.slug, match.pk])
    response = client.get(match_url)

    assert response.status_code == 200
    for label in ("Highlights", "Short clips", "Watch full match", "Closing highlight",
                  "Complete broadcast", "Short moment 0", "Short moment 7", "1:08"):
        assert label in response.content.decode()
    for private in ("unpublished-marker", "wrong-match-marker", "private-source-name.mp4", "internal-drive-name.mp4"):
        assert private not in response.content.decode()
    assert b'preload="none"' in response.content and b'autoplay' not in response.content
    assert client.get(reverse("tournaments:match_clip_stream", args=[tournament.slug, match.pk, elsewhere.session_uuid])).status_code == 404

    match.is_deleted = True
    match.save(update_fields=["is_deleted"])
    assert client.get(match_url).status_code == 404
    assert client.get(reverse("tournaments:match_clip_stream", args=[tournament.slug, match.pk, full.session_uuid])).status_code == 404


@pytest.fixture
def playback_record():
    organizer = _make_user("playback_owner")
    tournament = _make_tournament(organizer)
    _connect_drive(organizer)
    match = Match.objects.create(tournament=tournament, round_number=1, match_number=1, state=Match.COMPLETED)
    clip = ClipSubmission.objects.create(
        tournament=tournament, match=match, kind="highlight", display_title="Match highlights", duration_ms=8000,
        original_filename="private-take.mp4", file_size_bytes=8, drive_file_id="SyntheticDriveFile12345",
        status=ClipSubmission.STATUS_COMPLETED, expires_at=timezone.now(), is_published=True,
    )
    return organizer, tournament, match, clip


@pytest.mark.django_db
def test_asgi_stream_yields_chunks_individually_and_closes_upstream(playback_record, monkeypatch):
    _, tournament, match, clip = playback_record
    events = []

    class Upstream:
        status_code = 206
        headers = {"Content-Type": "video/webm", "Content-Range": "bytes 0-7/8", "Content-Length": "8"}

        def iter_content(self, chunk_size):
            assert chunk_size == 256 * 1024
            events.append("first")
            yield b"1234"
            events.append("second")
            yield b"5678"

        def close(self):
            events.append("closed")

    def open_stream(connection, file_id, range_header):
        assert range_header == "bytes=0-"
        return Upstream()

    monkeypatch.setattr(gdrive, "open_media_stream", open_stream)
    request = AsyncRequestFactory().get("/", headers={"Range": "bytes=0-"})

    async def exercise_stream():
        response = await sync_to_async(MatchClipStreamView.as_view())(
            request, slug=tournament.slug, match_id=match.pk, session_uuid=clip.session_uuid,
        )
        assert response.is_async and response.status_code == 206
        assert response["Content-Type"] == "video/webm"
        assert response["Content-Range"] == "bytes 0-7/8" and response["Content-Length"] == "8"
        assert events == []
        stream = aiter(response.streaming_content)
        assert await anext(stream) == b"1234"
        assert events == ["first"]
        await stream.aclose()
        await sync_to_async(response.close)()

    async_to_sync(exercise_stream)()
    assert events == ["first", "closed"]


@pytest.mark.django_db
def test_head_ranges_and_provider_errors_do_not_open_or_leak_video(playback_record, monkeypatch):
    _, tournament, match, clip = playback_record
    url = reverse("tournaments:match_clip_stream", args=[tournament.slug, match.pk, clip.session_uuid])
    calls = []

    def drive_error(*args):
        calls.append(args[-1])
        raise gdrive.GoogleDriveError("private-provider-detail", code="drive_stream_http_403")

    monkeypatch.setattr(gdrive, "open_media_stream", drive_error)
    client = Client()
    head = client.head(url)
    assert head.status_code == 200 and head["Content-Length"] == "8" and not head.content
    invalid = client.get(url, HTTP_RANGE="bytes=0-2,4-5")
    assert invalid.status_code == 416 and invalid["Content-Range"] == "bytes */8"
    assert not calls
    unavailable = client.get(url, HTTP_RANGE="bytes=0-1")
    assert unavailable.status_code == 502 and b"private-provider-detail" not in unavailable.content
    assert calls == ["bytes=0-1"]

    class Upstream:
        def __init__(self, status, headers):
            self.status_code = status
            self.headers = headers
            self.closed = False

        def close(self):
            self.closed = True

    ignored_range = Upstream(200, {"Content-Type": "video/mp4"})
    unsatisfiable = Upstream(416, {"Content-Range": "bytes */9"})
    wrong_mime = Upstream(206, {"Content-Range": "bytes 0-1/8", "Content-Type": "text/html"})
    responses = iter([ignored_range, unsatisfiable, wrong_mime])
    monkeypatch.setattr(gdrive, "open_media_stream", lambda *args: next(responses))
    assert client.get(url, HTTP_RANGE="bytes=0-1").status_code == 502
    past_end = client.get(url, HTTP_RANGE="bytes=12-15")
    assert past_end.status_code == 416 and past_end["Content-Range"] == "bytes */9"
    assert client.get(url, HTTP_RANGE="bytes=0-1").status_code == 502
    assert ignored_range.closed and unsatisfiable.closed and wrong_mime.closed


@pytest.mark.parametrize("url", [
    "https://www.youtube.com/watch?v=aqz-KE-bpKQ",
    "https://youtu.be/aqz-KE-bpKQ?t=2",
    "https://m.youtube.com/shorts/aqz-KE-bpKQ",
    "https://www.youtube-nocookie.com/embed/aqz-KE-bpKQ",
])
def test_youtube_url_canonicalizes_to_a_video_id(url):
    assert parse_video_id(url) == "aqz-KE-bpKQ"


@pytest.mark.parametrize("url", [
    "http://youtu.be/aqz-KE-bpKQ", "https://www.youtube.com.example.org/watch?v=aqz-KE-bpKQ",
    "https://evil@example.org/aqz-KE-bpKQ", "https://www.youtube.com/playlist?list=abc",
    "https://www.youtube.com/watch?v=aqz-KE-bpKQ&v=aqz-KE-bpKQ",
])
def test_youtube_url_rejects_non_video_or_ambiguous_links(url):
    with pytest.raises(ValueError):
        parse_video_id(url)


@pytest.mark.django_db
def test_youtube_requires_review_and_separate_publication(playback_record):
    organizer, tournament, match, clip = playback_record
    admin, viewer = Client(), Client()
    admin.force_login(organizer)
    url = reverse("toc_api:clips-submission-assign", args=[tournament.slug, clip.session_uuid])
    page = reverse("tournaments:match_detail", args=[tournament.slug, match.pk])
    stream = reverse("tournaments:match_clip_stream", args=[tournament.slug, match.pk, clip.session_uuid])
    youtube = {"youtube_url": "https://youtu.be/aqz-KE-bpKQ?t=35"}

    def edit(payload, client=admin):
        return client.post(url, data=json.dumps(payload), content_type="application/json")

    assert edit(youtube, viewer).status_code in (401, 403)
    assert edit(youtube).status_code == 409
    assert edit({"published": False}).status_code == 200
    assert edit(youtube).status_code == 400
    assert edit({"confirm_review": True, "published": True, **youtube}).status_code == 400
    saved = edit({"confirm_review": True, **youtube})
    assert saved.status_code == 200
    assert saved.json()["submission"]["youtube_url"] == "https://www.youtube.com/watch?v=aqz-KE-bpKQ"
    assert b"aqz-KE-bpKQ" not in viewer.get(page).content
    assert edit({"published": True}).status_code == 200
    html = viewer.get(page).content
    assert b'data-media-youtube="aqz-KE-bpKQ"' in html
    assert b"data-media-select" not in html and b"youtube-nocookie.com" not in html and b"private-take.mp4" not in html
    assert b"0:08" not in html
    assert viewer.get(stream).status_code == 404
    assert edit({"published": False}).status_code == 200
    assert b"aqz-KE-bpKQ" not in viewer.get(page).content
    assert edit({"youtube_url": ""}).status_code == 200
    clip.refresh_from_db()
    assert clip.reviewed_by == organizer and clip.match == match
    assert clip.youtube_video_id is None and clip.drive_file_id == "SyntheticDriveFile12345"


@pytest.mark.django_db
def test_trim_window_is_checked_queued_and_played(playback_record):
    organizer, tournament, match, clip = playback_record
    admin = Client()
    admin.force_login(organizer)
    url = reverse("toc_api:clips-submission-assign", args=[tournament.slug, clip.session_uuid])
    dashboard = reverse("toc_api:clips", args=[tournament.slug])
    page = reverse("tournaments:match_detail", args=[tournament.slug, match.pk])

    def edit(payload):
        return admin.post(url, data=json.dumps(payload), content_type="application/json")

    assert edit({"published": False}).status_code == 200
    for bad in ({"trim_start_s": 20, "trim_end_s": 10}, {"trim_start_s": "5"}, {"trim_start_s": True},
                {"trim_end_s": clip.duration_ms // 1000 + 5}, {"trim_start_s": -1}):
        assert edit(bad).status_code == 400, bad
    # trim travels with the review, never with publication
    assert edit({"published": True, "trim_start_s": 2}).status_code == 400
    saved = edit({"confirm_review": True, "trim_start_s": 2, "trim_end_s": 6})
    assert saved.status_code == 200
    assert saved.json()["submission"]["trim_start_s"] == 2 and saved.json()["submission"]["reviewed_by"] == organizer.username
    stats = admin.get(dashboard + "?queue=ready").json()
    assert stats["stats"]["ready"] == 1 and [s["session_uuid"] for s in stats["submissions"]] == [str(clip.session_uuid)]
    assert edit({"published": True}).status_code == 200
    html = Client().get(page).content
    assert b'data-media-start="2" data-media-end="6"' in html and b"0:04" in html
    assert admin.get(dashboard + "?queue=ready").json()["stats"]["ready"] == 0
    assert edit({"published": False}).status_code == 200
    assert edit({"trim_start_s": None, "trim_end_s": None}).status_code == 200
    clip.refresh_from_db()
    assert clip.trim_start_s is None and clip.trim_end_s is None


@pytest.mark.django_db
def test_media_editor_reviews_videos_but_not_drive_rules(playback_record):
    from apps.tournaments.api.toc.rbac_service import TOCRBACService
    from apps.tournaments.models import StaffRole, TournamentStaffAssignment

    _, tournament, match, clip = playback_record
    editor = _make_user("media_editor_staff")
    role, _ = StaffRole.objects.get_or_create(  # migration 0076 creates it; a transactional test may have wiped it
        code="media_editor", defaults={"name": "Media editor", "capabilities": {"manage_media": True, "view_all": True}})
    TournamentStaffAssignment.objects.create(tournament=tournament, user=editor, role=role)
    client = Client()
    client.force_login(editor)
    assign = reverse("toc_api:clips-submission-assign", args=[tournament.slug, clip.session_uuid])
    rules = reverse("toc_api:clips-settings", args=[tournament.slug])

    assert client.post(assign, data=json.dumps({"published": False}), content_type="application/json").status_code == 200
    assert client.post(rules, data=json.dumps({"enabled": False}), content_type="application/json").status_code == 403
    assert "clips" in TOCRBACService(tournament).get_user_permissions(editor)["tabs"]
