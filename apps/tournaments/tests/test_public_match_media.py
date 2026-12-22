import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.tournaments.models import Match
from apps.tournaments.models.clip import ClipSubmission
from apps.tournaments.tests.test_share_clips import _make_tournament, _make_user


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
