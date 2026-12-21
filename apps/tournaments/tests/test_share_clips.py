"""Tests for OwnLobby Share Clips (Google Drive OAuth, uploads, quotas, security, TOC, Hub, Match Room)."""

from __future__ import annotations

import json
import secrets
from datetime import timedelta
from unittest.mock import Mock, patch

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.games.models.game import Game
from apps.tournaments.models import Match, Registration, Tournament
from apps.tournaments.models.group import Group
from apps.tournaments.models.clip import (
    ClipSubmission,
    GoogleDriveConnection,
    TournamentClipSettings,
)
from apps.tournaments.services import clip_submission_service as clip_svc
from apps.tournaments.services import google_drive_clips as gdrive

User = get_user_model()
TEST_SECRET_TOKEN = secrets.token_urlsafe(16)
TEST_FOLDER_ID = "TestFolderId0123456789abc"
MESSENGER_UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 [FB_IAB/MESSENGER;FBAV/450.0;]"


@pytest.fixture(autouse=True)
def _clean_cache_and_oauth(settings):
    cache.clear()
    settings.GOOGLE_OAUTH_CLIENT_ID = "test-google-client-id"
    settings.GOOGLE_OAUTH_CLIENT_SECRET = "test-google-client-secret"
    settings.GOOGLE_DRIVE_CLIPS_DEFAULT_FOLDER_ID = TEST_FOLDER_ID
    # Never reach Google from tests: Drive free space is unknown, and session probes report "still uploading".
    with patch("apps.tournaments.services.google_drive_clips.get_storage_remaining", return_value=None), patch(
        "apps.tournaments.services.google_drive_clips.probe_resumable_upload_status",
        return_value={"state": "incomplete", "bytes_uploaded": 0},
    ):
        yield
    cache.clear()


def _make_user(username: str, *, is_superuser: bool = False):
    return User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password=TEST_SECRET_TOKEN,
        is_superuser=is_superuser,
    )


def _make_tournament(organizer, *, slug: str = "clips-cup"):
    game, _ = Game.objects.get_or_create(
        slug="efootball-clips",
        defaults={
            "name": "eFootball Clips",
            "display_name": "eFootball",
            "short_code": "EFCLIPS",
            "category": "SPORTS",
            "game_type": "SOLO",
        },
    )
    now = timezone.now()
    return Tournament.objects.create(
        name="OwnLobby Clips Cup",
        slug=slug,
        organizer=organizer,
        game=game,
        format=Tournament.SINGLE_ELIM,
        participation_type=Tournament.SOLO,
        max_participants=16,
        registration_start=now - timedelta(days=2),
        registration_end=now - timedelta(days=1),
        tournament_start=now - timedelta(hours=3),
        status=Tournament.LIVE,
    )


def _connect_drive(organizer, *, folder_id: str = TEST_FOLDER_ID, enabled: bool = True):
    conn = GoogleDriveConnection.objects.create(
        user=organizer,
        google_email="organizer@example.com",
        google_sub="sub-12345",
        access_token="access-secret-value",
        refresh_token="refresh-secret-value",
        scopes="https://www.googleapis.com/auth/drive.file openid email",
        expires_at=timezone.now() + timedelta(hours=1),
        is_active=True,
    )
    return conn


@pytest.mark.django_db
def test_no_default_folder_and_encrypted_tokens(settings):
    settings.GOOGLE_DRIVE_CLIPS_DEFAULT_FOLDER_ID = ""
    org = _make_user("org_enc")
    tournament = _make_tournament(org, slug="enc-cup")
    clip_settings = clip_svc.get_or_create_clip_settings(tournament)
    assert clip_settings.drive_folder_id == ""  # no shared default: organizer must create/verify a private folder

    conn = _connect_drive(org)
    # Raw database column must store Fernet ciphertext, not plaintext token
    from django.db import connection

    with connection.cursor() as cur:
        cur.execute(
            "SELECT access_token, refresh_token FROM tournaments_google_drive_connection WHERE id = %s",
            [conn.id],
        )
        raw_access, raw_refresh = cur.fetchone()
    assert raw_access != "access-secret-value"
    assert raw_refresh != "refresh-secret-value"
    assert conn.access_token == "access-secret-value"


@pytest.mark.django_db
def test_folder_id_parser_accepts_raw_and_urls():
    assert gdrive.parse_drive_folder_id(TEST_FOLDER_ID) == TEST_FOLDER_ID
    assert (
        gdrive.parse_drive_folder_id("https://drive.google.com/drive/folders/TestFolderId0123456789abc?usp=sharing")
        == TEST_FOLDER_ID
    )
    with pytest.raises(gdrive.GoogleDriveError):
        gdrive.parse_drive_folder_id("https://evil.example.com/folders/bad")


@pytest.mark.django_db
def test_organizer_only_google_oauth_flow():
    org = _make_user("org_oauth")
    player = _make_user("player_oauth")
    tournament = _make_tournament(org, slug="oauth-cup")

    # Non-organizer cannot initiate Drive OAuth
    c_player = Client()
    c_player.force_login(player)
    resp = c_player.get(reverse("toc:clips_oauth_start", kwargs={"slug": tournament.slug}))
    assert resp.status_code == 404

    # Organizer initiates OAuth -> minimum drive.file scope + state bound to session
    c_org = Client()
    c_org.force_login(org)
    start_resp = c_org.get(reverse("toc:clips_oauth_start", kwargs={"slug": tournament.slug}))
    assert start_resp.status_code == 302
    assert "accounts.google.com/o/oauth2/v2/auth" in start_resp["Location"]
    assert "drive.file" in start_resp["Location"]

    # Extract state from redirect URL
    from urllib.parse import parse_qs, urlparse

    state = parse_qs(urlparse(start_resp["Location"]).query)["state"][0]

    with patch(
        "apps.tournaments.services.google_drive_clips.exchange_code_for_tokens",
        return_value={
            "access_token": "fresh-access-tok",
            "refresh_token": "fresh-refresh-tok",
            "token_type": "Bearer",
            "scopes": "https://www.googleapis.com/auth/drive.file openid email",
            "expires_at": timezone.now() + timedelta(hours=1),
            "google_email": "org-drive@example.com",
            "google_sub": "sub-org",
        },
    ):
        cb_resp = c_org.get(
            reverse("tournaments:clip_drive_oauth_callback"),
            {"code": "auth-code-123", "state": state},
        )
    assert cb_resp.status_code == 302
    assert cb_resp["Location"].endswith("#clips")

    conn = GoogleDriveConnection.objects.get(user=org)
    assert conn.google_email == "org-drive@example.com"
    assert conn.refresh_token == "fresh-refresh-tok"
    assert clip_svc.get_or_create_clip_settings(tournament).drive_connection_id == conn.id


@pytest.mark.django_db
def test_token_refresh_updates_expired_access_token():
    org = _make_user("org_refresh")
    conn = _connect_drive(org)
    conn.expires_at = timezone.now() - timedelta(minutes=10)
    conn.save(update_fields=["expires_at"])

    class FakeResp:
        status_code = 200

        @staticmethod
        def json():
            return {"access_token": "refreshed-tok-999", "expires_in": 3600}

    with patch("apps.tournaments.services.google_drive_clips.requests.post", return_value=FakeResp()):
        token = gdrive.ensure_valid_access_token(conn)
    assert token == "refreshed-tok-999"
    conn.refresh_from_db()
    assert conn.access_token == "refreshed-tok-999"


@pytest.mark.django_db
def test_guest_messenger_link_lifecycle_and_csp():
    org = _make_user("org_guest")
    tournament = _make_tournament(org, slug="guest-cup")
    conn = _connect_drive(org)
    clip_settings = clip_svc.get_or_create_clip_settings(tournament)
    clip_settings.drive_connection = conn
    clip_settings.enabled = True
    token = clip_settings.generate_guest_token()
    clip_settings.save()

    guest = Client()
    url = reverse("share_clips_guest", kwargs={"token": token})
    resp = guest.get(url, HTTP_USER_AGENT=MESSENGER_UA)
    assert resp.status_code == 200
    body = resp.content.decode("utf-8")
    assert "Choose videos" in body
    assert "highlights" in body.lower()
    # CSP must permit browser direct uploads to Google Drive
    assert "https://www.googleapis.com" in resp["Content-Security-Policy"]

    # Revoking token disables guest page
    clip_settings.revoke_guest_token()
    clip_settings.save()
    revoked_resp = guest.get(url)
    assert revoked_resp.status_code == 404


@pytest.mark.django_db
def test_guest_and_authenticated_session_init_associations_and_idempotency():
    org = _make_user("org_assoc")
    p1 = _make_user("p1_assoc")
    p2 = _make_user("p2_assoc")
    outsider = _make_user("outsider_assoc")
    tournament = _make_tournament(org, slug="assoc-cup")
    conn = _connect_drive(org)
    clip_settings = clip_svc.get_or_create_clip_settings(tournament)
    clip_settings.drive_connection = conn
    clip_settings.enabled = True
    guest_token = clip_settings.generate_guest_token()
    clip_settings.save()

    reg1 = Registration.objects.create(tournament=tournament, user=p1, status=Registration.CONFIRMED)
    Registration.objects.create(tournament=tournament, user=p2, status=Registration.CONFIRMED)
    match = Match.objects.create(
        tournament=tournament,
        round_number=1,
        match_number=1,
        participant1_id=p1.id,
        participant1_name=p1.username,
        participant2_id=p2.id,
        participant2_name=p2.username,
        state=Match.COMPLETED,
        winner_id=p1.id,
        loser_id=p2.id,
    )

    init_url = reverse("tournaments:clip_session_init")
    drive_uri = "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&upload_id=abc123"

    with patch("apps.tournaments.services.google_drive_clips.initiate_resumable_upload", return_value=drive_uri) as mock_init:
        # 1. Anonymous guest upload -> unassigned, no credentials leaked
        guest_client = Client()
        r_guest = guest_client.post(
            init_url,
            data=json.dumps({
                "guest_token": guest_token,
                "guest_name": "Rafi",
                "filename": "goal_clip.mp4",
                "mime_type": "video/mp4",
                "file_size_bytes": 1024 * 1024,
                "idempotency_key": "guest-idem-1",
            }),
            content_type="application/json",
        )
        assert r_guest.status_code == 201
        g_data = r_guest.json()
        assert g_data["session_token"]
        assert "access-secret-value" not in r_guest.content.decode("utf-8")
        assert "refresh-secret-value" not in r_guest.content.decode("utf-8")

        sub_guest = ClipSubmission.objects.get(session_uuid=g_data["session_uuid"])
        assert sub_guest.submitted_by_user is None
        assert sub_guest.match is None
        assert sub_guest.assignment_status == ClipSubmission.ASSIGNMENT_UNASSIGNED
        assert "_Rafi_" in sub_guest.sanitized_filename and sub_guest.client_note == "Rafi"

        # A guest must say who they are
        r_anon = guest_client.post(
            init_url,
            data=json.dumps({"guest_token": guest_token, "filename": "x.mp4", "mime_type": "video/mp4", "file_size_bytes": 1024, "idempotency_key": "guest-noname"}),
            content_type="application/json",
        )
        assert r_anon.status_code == 400 and r_anon.json()["code"] == "name_required"

        # Duplicate request with same idempotency_key reuses session instead of creating a new Drive file
        r_dup = guest_client.post(
            init_url,
            data=json.dumps({
                "guest_token": guest_token,
                "guest_name": "Rafi",
                "filename": "goal_clip.mp4",
                "mime_type": "video/mp4",
                "file_size_bytes": 1024 * 1024,
                "idempotency_key": "guest-idem-1",
            }),
            content_type="application/json",
        )
        assert r_dup.status_code == 200
        assert r_dup.json()["reused"] is True
        assert r_dup.json()["session_uuid"] == g_data["session_uuid"]
        assert mock_init.call_count == 1

        # 2. Authenticated participant from Match Room -> auto-associated with player & match
        p1_client = Client()
        p1_client.force_login(p1)
        r_p1 = p1_client.post(
            init_url,
            data=json.dumps({
                "tournament_slug": tournament.slug,
                "source": "match_room",
                "match_id": match.id,
                "filename": "winner_goal.mov",
                "mime_type": "video/quicktime",
                "file_size_bytes": 2 * 1024 * 1024,
            }),
            content_type="application/json",
        )
        assert r_p1.status_code == 201
        sub_p1 = ClipSubmission.objects.get(session_uuid=r_p1.json()["session_uuid"])
        assert sub_p1.submitted_by_user_id == p1.id
        assert sub_p1.registration_id == reg1.id
        assert sub_p1.match_id == match.id
        assert sub_p1.assignment_status == ClipSubmission.ASSIGNMENT_ASSIGNED

        # 3. Outsider cannot upload to Hub/Match Room
        outsider_client = Client()
        outsider_client.force_login(outsider)
        r_out = outsider_client.post(
            init_url,
            data=json.dumps({
                "tournament_slug": tournament.slug,
                "source": "hub",
                "filename": "hack.mp4",
                "mime_type": "video/mp4",
                "file_size_bytes": 1024,
            }),
            content_type="application/json",
        )
        assert r_out.status_code == 403


@pytest.mark.django_db
def test_validation_quotas_rate_limits_and_session_authorization():
    org = _make_user("org_sec")
    tournament = _make_tournament(org, slug="sec-cup")
    conn = _connect_drive(org)
    clip_settings = clip_svc.get_or_create_clip_settings(tournament)
    clip_settings.drive_connection = conn
    clip_settings.enabled = True
    clip_settings.max_file_size_mb = 10
    clip_settings.tournament_quota_gb = 1
    clip_settings.max_submissions_per_hour = 2
    guest_token = clip_settings.generate_guest_token()
    clip_settings.save()

    client = Client()
    init_url = reverse("tournaments:clip_session_init")

    # Bad extension rejected
    r_ext = client.post(
        init_url,
        data=json.dumps({
            "guest_token": guest_token,
            "guest_name": "Rafi",
            "filename": "payload.exe",
            "mime_type": "application/x-msdownload",
            "file_size_bytes": 1024,
        }),
        content_type="application/json",
    )
    assert r_ext.status_code == 400

    # Oversized file rejected (413)
    r_big = client.post(
        init_url,
        data=json.dumps({
            "guest_token": guest_token,
            "guest_name": "Rafi",
            "filename": "huge.mp4",
            "mime_type": "video/mp4",
            "file_size_bytes": 11 * 1024 * 1024,
        }),
        content_type="application/json",
    )
    assert r_big.status_code == 413

    # Rate limit enforced after 2 sessions
    with patch(
        "apps.tournaments.services.google_drive_clips.initiate_resumable_upload",
        return_value="https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&upload_id=rl",
    ):
        for i in range(2):
            r_ok = client.post(
                init_url,
                data=json.dumps({
                    "guest_token": guest_token,
                    "guest_name": "Rafi",
                    "filename": f"clip_{i}.mp4",
                    "mime_type": "video/mp4",
                    "file_size_bytes": 512 * 1024,
                }),
                content_type="application/json",
            )
            assert r_ok.status_code == 201
            session_uuid = r_ok.json()["session_uuid"]

        r_rl = client.post(
            init_url,
            data=json.dumps({
                "guest_token": guest_token,
                "guest_name": "Rafi",
                "filename": "clip_3.mp4",
                "mime_type": "video/mp4",
                "file_size_bytes": 512 * 1024,
            }),
            content_type="application/json",
        )
        assert r_rl.status_code == 429

    # Session authorization check: missing/invalid X-Clip-Session-Token rejected
    status_url = reverse("tournaments:clip_session_status", kwargs={"session_uuid": session_uuid})
    assert client.get(status_url).status_code == 403
    assert client.get(status_url, HTTP_X_CLIP_SESSION_TOKEN="tampered").status_code == 403


@pytest.mark.django_db
def test_proxy_streaming_fallback_resume_and_server_verification():
    org = _make_user("org_proxy")
    tournament = _make_tournament(org, slug="proxy-cup")
    conn = _connect_drive(org)
    clip_settings = clip_svc.get_or_create_clip_settings(tournament)
    clip_settings.drive_connection = conn
    clip_settings.enabled = True
    guest_token = clip_settings.generate_guest_token()
    clip_settings.save()

    client = Client()
    total_size = 300 * 1024  # 300 KiB: chunk 0 = 256 KiB, chunk 1 = 44 KiB
    chunk_0 = b"\x00\x00\x00\x18ftypmp42" + b"A" * (256 * 1024 - 12)
    chunk_1 = b"B" * (total_size - 256 * 1024)

    with patch(
        "apps.tournaments.services.google_drive_clips.initiate_resumable_upload",
        return_value="https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&upload_id=px1",
    ):
        r_init = client.post(
            reverse("tournaments:clip_session_init"),
            data=json.dumps({
                "guest_token": guest_token,
                "guest_name": "Rafi",
                "filename": "fallback_clip.mp4",
                "mime_type": "video/mp4",
                "file_size_bytes": total_size,
                "preferred_mode": "proxy",
            }),
            content_type="application/json",
        )
    assert r_init.status_code == 201
    sess = r_init.json()
    assert sess["upload_mode"] == "proxy"
    assert sess["direct_upload_url"] == ""
    tok = sess["session_token"]

    # Executable header on chunk 0 is rejected
    r_bad = client.put(
        sess["proxy_chunk_url"],
        data=b"MZ" + b"X" * (256 * 1024 - 2),
        content_type="application/octet-stream",
        HTTP_CONTENT_RANGE=f"bytes 0-{256 * 1024 - 1}/{total_size}",
        HTTP_X_CLIP_SESSION_TOKEN=tok,
    )
    assert r_bad.status_code == 400

    # Chunk 0 succeeds with 308 -> bytes_uploaded updated
    with patch(
        "apps.tournaments.services.google_drive_clips.upload_chunk_to_drive",
        return_value={"completed": False, "bytes_uploaded": 256 * 1024},
    ):
        r_c0 = client.put(
            sess["proxy_chunk_url"],
            data=chunk_0,
            content_type="application/octet-stream",
            HTTP_CONTENT_RANGE=f"bytes 0-{256 * 1024 - 1}/{total_size}",
            HTTP_X_CLIP_SESSION_TOKEN=tok,
        )
    assert r_c0.status_code == 200
    assert r_c0.json()["bytes_uploaded"] == 256 * 1024

    # Interrupted resume check via status endpoint
    with patch(
        "apps.tournaments.services.google_drive_clips.probe_resumable_upload_status",
        return_value={"state": "incomplete", "bytes_uploaded": 256 * 1024},
    ):
        r_st = client.get(sess["status_url"], HTTP_X_CLIP_SESSION_TOKEN=tok)
    assert r_st.status_code == 200
    assert r_st.json()["bytes_uploaded"] == 256 * 1024

    # Final chunk completes transfer
    with patch(
        "apps.tournaments.services.google_drive_clips.upload_chunk_to_drive",
        return_value={"completed": True, "drive_file_id": "drive-file-xyz"},
    ):
        r_c1 = client.put(
            sess["proxy_chunk_url"],
            data=chunk_1,
            content_type="application/octet-stream",
            HTTP_CONTENT_RANGE=f"bytes {256 * 1024}-{total_size - 1}/{total_size}",
            HTTP_X_CLIP_SESSION_TOKEN=tok,
        )
    assert r_c1.status_code == 200
    assert r_c1.json()["completed"] is True

    # Server-side verification rejects mismatched size
    with patch(
        "apps.tournaments.services.google_drive_clips.verify_uploaded_file",
        side_effect=gdrive.GoogleDriveError("Uploaded size mismatch", code="size_mismatch", status_code=400),
    ):
        r_bad_comp = client.post(
            sess["complete_url"],
            data=json.dumps({"drive_file_id": "drive-file-xyz"}),
            content_type="application/json",
            HTTP_X_CLIP_SESSION_TOKEN=tok,
        )
    assert r_bad_comp.status_code == 400

    # Server-side verification succeeds with exact byte match & wipes drive_session_uri
    with patch(
        "apps.tournaments.services.google_drive_clips.verify_uploaded_file",
        return_value={
            "id": "drive-file-xyz",
            "name": "fallback_clip.mp4",
            "size": total_size,
            "mime_type": "video/mp4",
            "web_view_link": "https://drive.google.com/file/d/drive-file-xyz/view",
        },
    ):
        r_comp = client.post(
            sess["complete_url"],
            data=json.dumps({"drive_file_id": "drive-file-xyz"}),
            content_type="application/json",
            HTTP_X_CLIP_SESSION_TOKEN=tok,
        )
    assert r_comp.status_code == 200
    assert r_comp.json()["status"] == "completed"

    sub = ClipSubmission.objects.get(session_uuid=sess["session_uuid"])
    assert sub.status == ClipSubmission.STATUS_COMPLETED
    assert sub.drive_file_id == "drive-file-xyz"
    assert sub.drive_session_uri == ""


@pytest.mark.django_db
def test_expired_and_cancelled_sessions_release_quota():
    org = _make_user("org_exp")
    tournament = _make_tournament(org, slug="exp-cup")
    conn = _connect_drive(org)
    clip_settings = clip_svc.get_or_create_clip_settings(tournament)
    clip_settings.drive_connection = conn
    clip_settings.enabled = True
    clip_settings.tournament_quota_gb = 1
    clip_settings.max_file_size_mb = 600
    guest_token = clip_settings.generate_guest_token()
    clip_settings.save()

    client = Client()
    with patch(
        "apps.tournaments.services.google_drive_clips.initiate_resumable_upload",
        return_value="https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&upload_id=exp1",
    ):
        r_1 = client.post(
            reverse("tournaments:clip_session_init"),
            data=json.dumps({
                "guest_token": guest_token,
                "guest_name": "Rafi",
                "filename": "clip1.mp4",
                "mime_type": "video/mp4",
                "file_size_bytes": 600 * 1024 * 1024,
            }),
            content_type="application/json",
        )
    assert r_1.status_code == 201
    s1 = r_1.json()

    # Second 600MB upload exceeds 1GB quota -> 507
    r_2 = client.post(
        reverse("tournaments:clip_session_init"),
        data=json.dumps({
            "guest_token": guest_token,
            "guest_name": "Rafi",
            "filename": "clip2.mp4",
            "mime_type": "video/mp4",
            "file_size_bytes": 600 * 1024 * 1024,
        }),
        content_type="application/json",
    )
    assert r_2.status_code == 507

    # Cancel s1 -> releases quota and aborts Drive URI
    with patch("apps.tournaments.services.google_drive_clips.abort_resumable_upload") as mock_abort:
        r_cancel = client.post(s1["cancel_url"], HTTP_X_CLIP_SESSION_TOKEN=s1["session_token"])
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == "cancelled"
    mock_abort.assert_called_once()

    # Now second 600MB upload succeeds; force-expire it and verify completion fails (410)
    with patch(
        "apps.tournaments.services.google_drive_clips.initiate_resumable_upload",
        return_value="https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&upload_id=exp2",
    ):
        r_3 = client.post(
            reverse("tournaments:clip_session_init"),
            data=json.dumps({
                "guest_token": guest_token,
                "guest_name": "Rafi",
                "filename": "clip2.mp4",
                "mime_type": "video/mp4",
                "file_size_bytes": 600 * 1024 * 1024,
            }),
            content_type="application/json",
        )
    assert r_3.status_code == 201
    s3 = r_3.json()
    ClipSubmission.objects.filter(session_uuid=s3["session_uuid"]).update(
        expires_at=timezone.now() - timedelta(minutes=1)
    )
    r_comp = client.post(s3["complete_url"], HTTP_X_CLIP_SESSION_TOKEN=s3["session_token"])
    assert r_comp.status_code == 410


@pytest.mark.django_db
def test_toc_organizer_controls_and_hub_match_room_integration():
    org = _make_user("org_toc")
    p1 = _make_user("p1_toc")
    p2 = _make_user("p2_toc")
    tournament = _make_tournament(org, slug="toc-clips-cup")
    conn = _connect_drive(org)

    Registration.objects.create(tournament=tournament, user=p1, status=Registration.CONFIRMED)
    Registration.objects.create(tournament=tournament, user=p2, status=Registration.CONFIRMED)
    match = Match.objects.create(
        tournament=tournament,
        round_number=1,
        match_number=1,
        participant1_id=p1.id,
        participant1_name=p1.username,
        participant2_id=p2.id,
        participant2_name=p2.username,
        state=Match.COMPLETED,
        winner_id=p1.id,
        loser_id=p2.id,
    )

    c_org = Client()
    c_org.force_login(org)

    # TOC API: update settings & generate guest link
    r_save = c_org.post(
        reverse("toc_api:clips-settings", kwargs={"slug": tournament.slug}),
        data=json.dumps({
            "enabled": True,
            "drive_folder_id": "https://drive.google.com/drive/folders/TestFolderId0123456789abc",
            "max_file_size_mb": 250,
            "tournament_quota_gb": 25,
        }),
        content_type="application/json",
    )
    assert r_save.status_code == 200
    assert r_save.json()["settings"]["enabled"] is True
    assert r_save.json()["settings"]["drive_folder_id"] == TEST_FOLDER_ID

    r_link = c_org.post(reverse("toc_api:clips-guest-link", kwargs={"slug": tournament.slug}))
    assert r_link.status_code == 200
    assert r_link.json()["guest_link"]["active"] is True

    # Assign an unassigned guest clip to match
    guest_sub = ClipSubmission.objects.create(
        tournament=tournament,
        source=ClipSubmission.SOURCE_GUEST_LINK,
        assignment_status=ClipSubmission.ASSIGNMENT_UNASSIGNED,
        original_filename="guest.mp4",
        sanitized_filename="guest.mp4",
        file_size_bytes=1024,
        status=ClipSubmission.STATUS_COMPLETED,
        drive_folder_id=TEST_FOLDER_ID,
        expires_at=timezone.now() + timedelta(hours=1),
    )
    r_assign = c_org.post(
        reverse(
            "toc_api:clips-submission-assign",
            kwargs={"slug": tournament.slug, "session_uuid": guest_sub.session_uuid},
        ),
        data=json.dumps({"match_id": match.id}),
        content_type="application/json",
    )
    assert r_assign.status_code == 200
    guest_sub.refresh_from_db()
    assert guest_sub.match_id == match.id
    assert guest_sub.assignment_status == ClipSubmission.ASSIGNMENT_ASSIGNED

    # Tournament Hub renders Share Clips tab for registered participant
    c_p1 = Client()
    c_p1.force_login(p1)
    r_hub = c_p1.get(reverse("tournaments:tournament_hub", kwargs={"slug": tournament.slug}))
    assert r_hub.status_code == 200
    hub_html = r_hub.content.decode("utf-8")
    assert "hub-tab-clips" in hub_html
    assert "Share clips" in hub_html

    # Match Room payload exposes Share Clips config for completed match
    from apps.tournaments.views.match_room import _build_room_clips_payload

    room_clips = _build_room_clips_payload(match)
    assert room_clips["enabled"] is True
    assert room_clips["source"] == "match_room"
    assert room_clips["matchId"] == match.id

    # TOC shell renders Media Submissions tab
    r_toc = c_org.get(reverse("toc:hub", kwargs={"slug": tournament.slug}))
    assert r_toc.status_code == 200
    assert "view-clips" in r_toc.content.decode("utf-8")


@pytest.mark.django_db
def test_toc_media_library_kind_filters_and_suggestions():
    org = _make_user("org_lib")
    p1 = _make_user("p1_lib")
    p2 = _make_user("p2_lib")
    tournament = _make_tournament(org, slug="lib-cup")
    _connect_drive(org)
    m1 = Match.objects.create(tournament=tournament, round_number=1, match_number=1, participant1_id=p1.id,
                              participant1_name="p1", participant2_id=p2.id, participant2_name="p2", state=Match.COMPLETED)
    Match.objects.create(tournament=tournament, round_number=1, match_number=2, participant1_id=999,
                         participant1_name="x", participant2_id=998, participant2_name="y", state=Match.COMPLETED)

    def mk(name, user=None, **kw):
        return ClipSubmission.objects.create(
            tournament=tournament, source=ClipSubmission.SOURCE_HUB, submitted_by_user=user,
            original_filename=name, sanitized_filename=name, file_size_bytes=1024,
            status=ClipSubmission.STATUS_COMPLETED, drive_folder_id=TEST_FOLDER_ID,
            expires_at=timezone.now() + timedelta(hours=1), **kw)

    mine = mk("mine.mp4", p1)
    mk("guest.mp4", kind=ClipSubmission.KIND_HIGHLIGHT)
    c = Client()
    c.force_login(org)
    url = reverse("toc_api:clips", kwargs={"slug": tournament.slug})
    data = c.get(url).json()
    by_name = {s["original_filename"]: s for s in data["submissions"]}
    assert by_name["mine.mp4"]["suggested_match_ids"] == [m1.id]  # smart: matches the submitter plays in
    assert by_name["guest.mp4"]["suggested_match_ids"] == []
    assert data["stats"]["kinds"]["highlight"] == 1 and data["stats"]["kinds"]["clip"] == 1
    assert [s["original_filename"] for s in c.get(url + "?kind=highlight").json()["submissions"]] == ["guest.mp4"]

    assign = reverse("toc_api:clips-submission-assign", kwargs={"slug": tournament.slug, "session_uuid": mine.session_uuid})
    assert c.post(assign, data=json.dumps({"kind": "full_match"}), content_type="application/json").status_code == 200
    mine.refresh_from_db()
    assert mine.kind == "full_match" and mine.assignment_status == ClipSubmission.ASSIGNMENT_UNASSIGNED  # kind alone keeps review state
    c.post(assign, data=json.dumps({"match_id": m1.id}), content_type="application/json")
    assert [s["original_filename"] for s in c.get(url + f"?match={m1.id}").json()["submissions"]] == ["mine.mp4"]
    assert [s["original_filename"] for s in c.get(url + "?match=none").json()["submissions"]] == ["guest.mp4"]
    mine.refresh_from_db()
    assert mine.reviewed_at is None
    assert c.post(assign, {"match_id": None}, content_type="application/json").status_code == 409
    assert c.post(assign, {"display_title": "Final goal", "confirm_review": True},
                  content_type="application/json").status_code == 200
    mine.refresh_from_db()
    assert mine.reviewed_at and mine.reviewed_by_id == org.id
    assert mine.original_filename == "mine.mp4" and mine.match_id == m1.id and not mine.is_published
    assert [row["display_title"] for row in c.get(url, {"queue": "reviewed", "q": "Final"}).json()["submissions"]] == ["Final goal"]
    other_match = Match.objects.get(tournament=tournament, match_number=2)
    assert c.post(assign, {"match_id": other_match.id, "confirmed_previous_match": m1.id},
                  content_type="application/json").status_code == 200
    mine.refresh_from_db()
    assert mine.match_id == other_match.id and mine.reviewed_by_id == org.id and not mine.is_published


@pytest.mark.django_db
def test_publish_clip_streams_through_ownlobby_without_drive_urls(monkeypatch):
    from apps.tournaments.services import google_drive_clips as gdrive

    org = _make_user("org_pub")
    tournament = _make_tournament(org, slug="pub-cup")
    _connect_drive(org)
    match = Match.objects.create(tournament=tournament, round_number=1, match_number=1, participant1_id=1,
                                 participant1_name="Alpha", participant2_id=2, participant2_name="Bravo", state=Match.COMPLETED)
    sub = ClipSubmission.objects.create(
        tournament=tournament, source=ClipSubmission.SOURCE_HUB, match=match, original_filename="w.mp4",
        sanitized_filename="w.mp4", file_size_bytes=1024, status=ClipSubmission.STATUS_COMPLETED, mime_type="video/mp4",
        drive_folder_id=TEST_FOLDER_ID, drive_file_id="DriveFileId0123456789abc",
        expires_at=timezone.now() + timedelta(hours=1))

    class _Up:
        status_code = 206
        headers = {"Content-Length": "4", "Content-Range": "bytes 0-3/1024"}
        def iter_content(self, chunk_size=0):
            yield b"abcd"
        def close(self):
            pass

    seen = []
    monkeypatch.setattr(gdrive, "open_media_stream", lambda conn, fid, rng="": seen.append(rng) or _Up())
    c = Client()
    c.force_login(org)
    page = reverse("tournaments:match_detail", kwargs={"slug": tournament.slug, "match_id": match.id})
    stream = reverse("tournaments:match_clip_stream", kwargs={"slug": tournament.slug, "match_id": match.id, "session_uuid": sub.session_uuid})
    assert "<video" not in Client().get(page).content.decode()
    assert Client().get(stream).status_code == 404  # not published yet
    assign = reverse("toc_api:clips-submission-assign", kwargs={"slug": tournament.slug, "session_uuid": sub.session_uuid})
    r = c.post(assign, data=json.dumps({"published": True}), content_type="application/json")
    assert r.status_code == 200 and r.json()["submission"]["is_published"] is True
    html = Client().get(page).content.decode()
    assert stream in html and "drive.google.com" not in html and "nodownload" in html
    r = Client().get(stream, HTTP_RANGE="bytes=0-3")
    assert r.status_code == 206 and b"".join(r.streaming_content) == b"abcd" and seen == ["bytes=0-3"]
    assert r["Content-Range"] == "bytes 0-3/1024" and r["Cache-Control"] == "private, no-store"
    c.post(assign, data=json.dumps({"published": False}), content_type="application/json")
    assert Client().get(stream).status_code == 404


@pytest.mark.django_db
def test_upload_access_policy_modes_and_midflight_revocation():
    org = _make_user("org_pol")
    member = _make_user("member_pol")
    outsider = _make_user("outsider_pol")
    tournament = _make_tournament(org, slug="policy-cup")
    conn = _connect_drive(org)

    reg_member = Registration.objects.create(tournament=tournament, user=member, status=Registration.CONFIRMED)

    clip_settings = clip_svc.get_or_create_clip_settings(tournament)
    clip_settings.drive_connection = conn
    clip_settings.enabled = True
    clip_settings.access_policy = TournamentClipSettings.ACCESS_ANYONE_WITH_LINK
    guest_token = clip_settings.generate_guest_token()
    clip_settings.save()

    guest_url = reverse("share_clips_guest", kwargs={"token": guest_token})
    init_url = reverse("tournaments:clip_session_init")

    # 1. Anyone with link: anonymous guest can load standalone page and start session
    anon = Client()
    assert "Choose videos" in anon.get(guest_url).content.decode("utf-8")
    with patch(
        "apps.tournaments.services.google_drive_clips.initiate_resumable_upload",
        return_value="https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&upload_id=pol1",
    ):
        r_anon = anon.post(
            init_url,
            data=json.dumps({
                "guest_token": guest_token,
                "guest_name": "Rafi",
                "filename": "anon.mp4",
                "mime_type": "video/mp4",
                "file_size_bytes": 512 * 1024,
                "preferred_mode": "proxy",
            }),
            content_type="application/json",
        )
    assert r_anon.status_code == 201
    inflight = r_anon.json()

    # 2. Switch to members_only -> blocks in-flight chunk/completion AND new anon/outsider sessions
    c_org = Client()
    c_org.force_login(org)
    r_switch = c_org.post(
        reverse("toc_api:clips-settings", kwargs={"slug": tournament.slug}),
        data=json.dumps({"access_policy": TournamentClipSettings.ACCESS_MEMBERS_ONLY}),
        content_type="application/json",
    )
    assert r_switch.status_code == 200
    assert r_switch.json()["settings"]["access_policy"] == TournamentClipSettings.ACCESS_MEMBERS_ONLY

    # Standalone GET now asks anonymous visitor to sign in
    anon_page = anon.get(guest_url).content.decode("utf-8")
    assert "Players only" in anon_page and "Sign in" in anon_page
    assert "Choose videos" not in anon_page

    # In-flight anonymous session cannot complete or upload chunks after switch
    r_inflight_comp = anon.post(
        inflight["complete_url"],
        data=json.dumps({"drive_file_id": "fake-id"}),
        content_type="application/json",
        HTTP_X_CLIP_SESSION_TOKEN=inflight["session_token"],
    )
    assert r_inflight_comp.status_code == 401

    r_anon_new = anon.post(
        init_url,
        data=json.dumps({
            "guest_token": guest_token,
            "guest_name": "Rafi",
            "filename": "anon2.mp4",
            "mime_type": "video/mp4",
            "file_size_bytes": 512 * 1024,
        }),
        content_type="application/json",
    )
    assert r_anon_new.status_code == 401

    # Authenticated non-participant is also blocked in members_only mode (both link & Hub)
    c_out = Client()
    c_out.force_login(outsider)
    assert "not registered in" in c_out.get(guest_url).content.decode("utf-8")
    r_out_link = c_out.post(
        init_url,
        data=json.dumps({
            "guest_token": guest_token,
            "guest_name": "Rafi",
            "filename": "out.mp4",
            "mime_type": "video/mp4",
            "file_size_bytes": 512 * 1024,
        }),
        content_type="application/json",
    )
    assert r_out_link.status_code == 403

    # Registered tournament member CAN upload in members_only mode
    c_mem = Client()
    c_mem.force_login(member)
    assert "Choose videos" in c_mem.get(guest_url).content.decode("utf-8")
    with patch(
        "apps.tournaments.services.google_drive_clips.initiate_resumable_upload",
        return_value="https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&upload_id=pol2",
    ):
        r_mem = c_mem.post(
            init_url,
            data=json.dumps({
                "guest_token": guest_token,
                "guest_name": "Rafi",
                "filename": "member.mp4",
                "mime_type": "video/mp4",
                "file_size_bytes": 512 * 1024,
            }),
            content_type="application/json",
        )
    assert r_mem.status_code == 201
    mem_sess = r_mem.json()
    mem_sub = ClipSubmission.objects.get(session_uuid=mem_sess["session_uuid"])
    assert mem_sub.registration_id == reg_member.id

    # 3. Revoking guest link blocks completion of an active guest-link session
    r_rev = c_org.delete(reverse("toc_api:clips-guest-link", kwargs={"slug": tournament.slug}))
    assert r_rev.status_code == 200
    r_rev_comp = c_mem.post(
        mem_sess["complete_url"],
        data=json.dumps({"drive_file_id": "drive-file-1"}),
        content_type="application/json",
        HTTP_X_CLIP_SESSION_TOKEN=mem_sess["session_token"],
    )
    assert r_rev_comp.status_code == 403

    # 4. Disabling submissions blocks Hub completion as well
    with patch(
        "apps.tournaments.services.google_drive_clips.initiate_resumable_upload",
        return_value="https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&upload_id=pol3",
    ):
        r_hub_init = c_mem.post(
            init_url,
            data=json.dumps({
                "tournament_slug": tournament.slug,
                "source": "hub",
                "filename": "hub_clip.mp4",
                "mime_type": "video/mp4",
                "file_size_bytes": 512 * 1024,
            }),
            content_type="application/json",
        )
    assert r_hub_init.status_code == 201
    hub_sess = r_hub_init.json()

    c_org.post(
        reverse("toc_api:clips-settings", kwargs={"slug": tournament.slug}),
        data=json.dumps({"enabled": False}),
        content_type="application/json",
    )
    r_disabled_comp = c_mem.post(
        hub_sess["complete_url"],
        data=json.dumps({"drive_file_id": "drive-file-2"}),
        content_type="application/json",
        HTTP_X_CLIP_SESSION_TOKEN=hub_sess["session_token"],
    )
    assert r_disabled_comp.status_code == 403


@pytest.mark.django_db
def test_non_organizer_cannot_access_toc_clips_controls():
    org = _make_user("org_rbac")
    player = _make_user("player_rbac")
    tournament = _make_tournament(org, slug="rbac-clips-cup")
    Registration.objects.create(tournament=tournament, user=player, status=Registration.CONFIRMED)

    c_player = Client()
    c_player.force_login(player)

    assert c_player.get(reverse("toc_api:clips", kwargs={"slug": tournament.slug})).status_code == 403
    assert c_player.post(
        reverse("toc_api:clips-settings", kwargs={"slug": tournament.slug}),
        data=json.dumps({"enabled": True}),
        content_type="application/json",
    ).status_code == 403
    assert c_player.post(reverse("toc_api:clips-guest-link", kwargs={"slug": tournament.slug})).status_code == 403
    assert c_player.post(reverse("toc_api:clips-oauth-disconnect", kwargs={"slug": tournament.slug})).status_code == 403



def _guest_session(client, guest_token, *, size=1024 * 1024, name="clip.mp4", uri_id="u1"):
    with patch(
        "apps.tournaments.services.google_drive_clips.initiate_resumable_upload",
        return_value=f"https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&upload_id={uri_id}",
    ):
        return client.post(
            reverse("tournaments:clip_session_init"),
            data=json.dumps({"guest_token": guest_token, "guest_name": "Rafi", "filename": name, "mime_type": "video/mp4", "file_size_bytes": size}),
            content_type="application/json",
        )


def _ready_tournament(slug):
    org = _make_user(f"org_{slug}")
    tournament = _make_tournament(org, slug=slug)
    conn = _connect_drive(org)
    cs = clip_svc.get_or_create_clip_settings(tournament)
    cs.drive_connection = conn
    cs.enabled = True
    token = cs.generate_guest_token()
    cs.save()
    return org, tournament, cs, token


@pytest.mark.django_db
def test_revoking_link_and_disabling_uploads_kill_issued_drive_urls():
    org, tournament, cs, token = _ready_tournament("revoke-cup")
    guest = Client()
    r = _guest_session(guest, token)
    assert r.status_code == 201
    sub = ClipSubmission.objects.get(session_uuid=r.json()["session_uuid"])

    org_client = Client()
    org_client.force_login(org)
    link_url = reverse("toc_api:clips-guest-link", kwargs={"slug": tournament.slug})
    with patch("apps.tournaments.services.google_drive_clips.abort_resumable_upload") as abort:
        assert org_client.delete(link_url).status_code == 200
    abort.assert_called_once()
    sub.refresh_from_db()
    assert sub.status == ClipSubmission.STATUS_CANCELLED and sub.drive_session_uri == ""

    # Disabling uploads also closes a session started from a fresh link
    token2 = org_client.post(link_url).json()["guest_link"]["url"].rstrip("/").rsplit("/", 1)[-1]
    r2 = _guest_session(guest, token2, uri_id="u2")
    assert r2.status_code == 201
    with patch("apps.tournaments.services.google_drive_clips.abort_resumable_upload") as abort2:
        resp = org_client.post(
            reverse("toc_api:clips-settings", kwargs={"slug": tournament.slug}),
            data=json.dumps({"enabled": False}),
            content_type="application/json",
        )
    assert resp.status_code == 200
    abort2.assert_called_once()
    s2 = r2.json()
    chunk = guest.post(s2["complete_url"], HTTP_X_CLIP_SESSION_TOKEN=s2["session_token"])
    assert chunk.status_code in {403, 409}


@pytest.mark.django_db
def test_finished_upload_is_trashed_when_access_is_revoked():
    org, tournament, cs, token = _ready_tournament("orphan-cup")
    r = _guest_session(Client(), token)
    org_client = Client()
    org_client.force_login(org)
    done = {"state": "completed", "drive_file_id": "DriveFileId0123456789"}
    with patch("apps.tournaments.services.google_drive_clips.probe_resumable_upload_status", return_value=done), patch(
        "apps.tournaments.services.google_drive_clips.trash_drive_file", return_value=True
    ) as trash, patch("apps.tournaments.services.google_drive_clips.ensure_valid_access_token", return_value="x"):
        org_client.delete(reverse("toc_api:clips-guest-link", kwargs={"slug": tournament.slug}))
    trash.assert_called_once()
    assert trash.call_args[0][1] == "DriveFileId0123456789"


@pytest.mark.django_db
def test_complete_rejects_foreign_file_and_requires_folder_and_drive_space():
    org, tournament, cs, token = _ready_tournament("bind-cup")
    guest = Client()
    r = _guest_session(guest, token, size=2048)
    s = r.json()
    sub = ClipSubmission.objects.get(session_uuid=s["session_uuid"])

    class Resp:
        status_code = 200

        def __init__(self, meta):
            self._meta = meta

        def json(self):
            return self._meta

    meta = {"id": "OtherFileId0123456789", "name": "someone_elses_clip.mp4", "size": "2048", "parents": [sub.drive_folder_id]}
    with patch("apps.tournaments.services.google_drive_clips.ensure_valid_access_token", return_value="x"), patch(
        "apps.tournaments.services.google_drive_clips.requests.get", return_value=Resp(meta)
    ), patch(
        "apps.tournaments.services.google_drive_clips.probe_resumable_upload_status",
        return_value={"state": "completed", "drive_file_id": "OtherFileId0123456789"},
    ):
        rc = guest.post(s["complete_url"], data=json.dumps({"drive_file_id": "OtherFileId0123456789"}), content_type="application/json", HTTP_X_CLIP_SESSION_TOKEN=s["session_token"])
    assert rc.status_code == 403 and rc.json()["code"] == "file_mismatch"

    # Drive account out of space
    with patch("apps.tournaments.services.google_drive_clips.get_storage_remaining", return_value=100):
        full = _guest_session(Client(), token, size=2048, uri_id="u9")
    assert full.status_code == 507 and full.json()["code"] == "drive_storage_full"

    # Folder removed -> uploads are not offered and cannot be enabled
    cs.drive_folder_id = ""
    cs.save()
    assert _guest_session(Client(), token, uri_id="u10").status_code == 503
    org_client = Client()
    org_client.force_login(org)
    cs.enabled = False
    cs.save()
    bad = org_client.post(
        reverse("toc_api:clips-settings", kwargs={"slug": tournament.slug}),
        data=json.dumps({"enabled": True}),
        content_type="application/json",
    )
    assert bad.status_code == 400 and bad.json()["code"] == "drive_not_ready"


@pytest.mark.django_db
def test_reaper_keeps_finished_clip_and_discards_unfinished():
    org, tournament, cs, token = _ready_tournament("reap-cup")
    guest = Client()
    a = _guest_session(guest, token, name="a.mp4", uri_id="ua").json()
    b = _guest_session(guest, token, name="b.mp4", uri_id="ub").json()
    ClipSubmission.objects.filter(tournament=tournament).update(expires_at=timezone.now() - timedelta(minutes=1))
    sub_a = ClipSubmission.objects.get(session_uuid=a["session_uuid"])

    def probe(uri, total_bytes):
        return {"state": "completed", "drive_file_id": "FinishedFileId01234"} if uri.endswith("ua") else {"state": "incomplete", "bytes_uploaded": 5}

    verified = {"id": "FinishedFileId01234", "web_view_link": "https://drive.example/f", "size": sub_a.file_size_bytes}
    with patch("apps.tournaments.services.google_drive_clips.probe_resumable_upload_status", side_effect=probe), patch(
        "apps.tournaments.services.google_drive_clips.verify_uploaded_file", return_value=verified
    ), patch("apps.tournaments.services.google_drive_clips.abort_resumable_upload") as abort:
        assert clip_svc.reap_expired_sessions(tournament) == 2
    sub_a.refresh_from_db()
    sub_b = ClipSubmission.objects.get(session_uuid=b["session_uuid"])
    assert sub_a.status == ClipSubmission.STATUS_COMPLETED and sub_a.drive_file_id == "FinishedFileId01234"
    assert sub_b.status == ClipSubmission.STATUS_EXPIRED and sub_b.drive_session_uri == ""
    abort.assert_called_once()


def test_client_ip_ignores_spoofed_forwarded_for(rf, settings):
    settings.CLIPS_TRUSTED_PROXY_HOPS = 1
    req = rf.get("/", HTTP_X_FORWARDED_FOR="1.1.1.1, 9.9.9.9", REMOTE_ADDR="10.0.0.1")
    assert clip_svc.client_ip(req) == "9.9.9.9"  # attacker-supplied 1.1.1.1 ignored
    req2 = rf.get("/", HTTP_X_FORWARDED_FOR="2.2.2.2, 9.9.9.9", REMOTE_ADDR="10.0.0.1")
    assert clip_svc.hash_client_ip(req) == clip_svc.hash_client_ip(req2)  # rotating the fake entry can't dodge limits


def test_client_ip_two_hops_and_fallback(rf, settings):
    settings.CLIPS_TRUSTED_PROXY_HOPS = 2
    req = rf.get("/", HTTP_X_FORWARDED_FOR="6.6.6.6, 9.9.9.9, 172.70.0.1", REMOTE_ADDR="10.0.0.1")
    assert clip_svc.client_ip(req) == "9.9.9.9"
    short = rf.get("/", HTTP_X_FORWARDED_FOR="6.6.6.6", REMOTE_ADDR="10.0.0.1")
    assert clip_svc.client_ip(short) == "10.0.0.1"  # header not built by our proxies
    none = rf.get("/", REMOTE_ADDR="10.0.0.1")
    assert clip_svc.client_ip(none) == "10.0.0.1"



@pytest.mark.django_db
def test_library_paging_groups_and_drive_refresh(monkeypatch):
    organizer = _make_user("library_owner")
    outsider = _make_user("library_outsider")
    tournament = _make_tournament(organizer)
    connection = _connect_drive(organizer)
    TournamentClipSettings.objects.create(tournament=tournament, drive_connection=connection)
    group = Group.objects.create(tournament=tournament, name="Group A", max_participants=8)
    match = Match.objects.create(tournament=tournament, round_number=1, match_number=1,
                                 lobby_info={"group_id": str(group.pk)})
    clips = ClipSubmission.objects.bulk_create([
        ClipSubmission(tournament=tournament, original_filename=f"Clip {index}.mp4",
                       sanitized_filename=f"Clip {index}.mp4", status=ClipSubmission.STATUS_COMPLETED,
                       source=ClipSubmission.SOURCE_HUB, file_size_bytes=100, expires_at=timezone.now(),
                       drive_file_id=f"ExampleDriveFile{index:03}", match=match if index == 0 else None)
        for index in range(26)
    ])
    client = Client()
    library = reverse("toc_api:clips", kwargs={"slug": tournament.slug})
    details = reverse("toc_api:clips-metadata", kwargs={
        "slug": tournament.slug, "session_uuid": clips[0].session_uuid,
    })
    client.force_login(outsider)
    assert client.get(library).status_code == 403
    assert client.post(details).status_code == 403
    client.force_login(organizer)
    first = client.get(library, {"queue": "needs_review", "sort": "oldest"}).json()
    second = client.get(library, {"queue": "needs_review", "sort": "oldest", "page": 2}).json()
    assert first["stats"]["needs_review"] == 26 and first["pages"] == 2
    assert first["submissions"][0]["session_uuid"] == str(clips[0].session_uuid)
    assert len(first["submissions"]) == 24 and len(second["submissions"]) == 2
    assert {row["session_uuid"] for row in first["submissions"]}.isdisjoint(
        row["session_uuid"] for row in second["submissions"]
    )
    assert [row["match_id"] for row in client.get(library, {"group": group.pk}).json()["submissions"]] == [match.pk]
    with patch.object(gdrive, "verify_uploaded_file", return_value={"name": "New Drive name.mp4", "duration_ms": 9200}) as lookup:
        assert client.post(details).json() == {"drive_filename": "New Drive name.mp4", "duration_ms": 9200}
        assert client.post(details).status_code == 429
        lookup.assert_called_once()
    assert client.get(library, {"q": "new drive name"}).json()["submissions"][0]["original_filename"] == "Clip 0.mp4"
    ClipSubmission.objects.filter(pk=clips[0].pk).update(metadata_requested_at=timezone.now() - timedelta(minutes=6))
    with patch.object(gdrive, "verify_uploaded_file", side_effect=gdrive.GoogleDriveError("Temporary failure")):
        assert client.post(details).status_code == 502
    clips[0].refresh_from_db()
    assert clips[0].drive_filename == "New Drive name.mp4" and clips[0].duration_ms == 9200


@pytest.mark.django_db
def test_organizer_import_requires_existing_drive_access_and_deduplicates(monkeypatch):
    organizer = _make_user("import_org")
    guest = _make_user("import_guest")
    tournament = _make_tournament(organizer)
    connection = _connect_drive(organizer)
    TournamentClipSettings.objects.update_or_create(
        tournament=tournament, defaults={"drive_folder_id": TEST_FOLDER_ID, "drive_connection": connection},
    )
    file_id = "DemoImportDriveFile0001"
    meta = {
        "id": file_id, "parents": [TEST_FOLDER_ID], "name": "Organizer final.mp4",
        "size": 400, "duration_ms": 3200, "mime_type": "video/mp4", "web_view_link": "",
        "original_filename": "Before rename.mp4", "created_time": "2026-12-18T08:00:00Z",
    }
    lookup = Mock(return_value=meta)
    monkeypatch.setattr(gdrive, "read_video_metadata", lookup)
    client = Client()
    url = reverse("toc_api:clips-import", kwargs={"slug": tournament.slug})

    def submit():
        return client.post(url, {"file_id": file_id}, content_type="application/json")

    client.force_login(guest)
    assert submit().status_code == 403
    lookup.assert_not_called()
    client.force_login(organizer)
    meta["parents"] = ["unrelated-folder"]
    assert submit().status_code == 400
    meta["parents"] = [TEST_FOLDER_ID]
    assert submit().status_code == 201
    outcome = ClipSubmission.objects.get(drive_file_id=file_id)
    assert outcome.source == ClipSubmission.SOURCE_ORGANIZER_IMPORT
    assert outcome.original_filename == "Before rename.mp4"
    assert outcome.drive_filename == "Organizer final.mp4"
    assert outcome.completed_at.isoformat() == "2026-12-18T08:00:00+00:00"
    assert outcome.duration_ms == 3200
    assert outcome.reviewed_at is None and outcome.match_id is None and not outcome.is_published
    assert submit().status_code == 409
    assert lookup.call_count == 2


@pytest.mark.django_db
def test_bulk_metadata_is_scoped_and_bounded():
    organizer = _make_user("bulk_owner")
    tournament = _make_tournament(organizer)
    foreign = _make_tournament(organizer, slug="foreign-clips")
    connection = _connect_drive(organizer)
    TournamentClipSettings.objects.create(tournament=tournament, drive_connection=connection)
    clips = ClipSubmission.objects.bulk_create([
        ClipSubmission(tournament=tournament if i < 5 else foreign,
                       original_filename="Original.mp4", sanitized_filename="Original.mp4",
                       status=ClipSubmission.STATUS_COMPLETED, file_size_bytes=100,
                       expires_at=timezone.now(), drive_file_id=f"driveFile{i:010}")
        for i in range(6)
    ])
    client = Client()
    client.force_login(organizer)
    url = reverse("toc_api:clips-bulk-metadata", kwargs={"slug": tournament.slug})
    payload = {"clips": [str(clip.session_uuid) for clip in clips]}
    with patch.object(gdrive, "verify_uploaded_file", return_value={"name": "Renamed.mp4"}) as lookup:
        result = client.post(url, payload, content_type="application/json")
        assert result.json() == {"refreshed": 3, "failed": 0, "more": True}
        assert lookup.call_count == 3
        assert client.post(url, payload, content_type="application/json").status_code == 429
        assert lookup.call_count == 3
    assert ClipSubmission.objects.filter(tournament=tournament, drive_filename="Renamed.mp4").count() == 3
    assert not ClipSubmission.objects.filter(tournament=foreign, drive_filename__isnull=False).exists()



@pytest.mark.django_db
def test_picker_configuration_is_optional_and_omits_stored_credentials(settings):
    from django.http import HttpResponse
    from django.test import RequestFactory
    from django.urls import resolve
    from deltacrown.middleware.security_headers import CSPMiddleware

    user = _make_user("picker_owner")
    tournament = _make_tournament(user, slug="picker-cup")
    connection = _connect_drive(user)
    TournamentClipSettings.objects.create(
        tournament=tournament, drive_connection=connection, drive_folder_id=TEST_FOLDER_ID,
    )
    client = Client()
    client.force_login(user)
    dashboard = reverse("toc_api:clips", kwargs={"slug": tournament.slug})
    assert client.get(dashboard).json()["picker"] is None

    settings.GOOGLE_DRIVE_PICKER_APP_ID = "42"
    settings.GOOGLE_DRIVE_PICKER_API_KEY = "synthetic-public-picker-value"
    response = client.get(dashboard)
    assert response.json()["picker"] == {
        "app_id": "42", "developer_key": "synthetic-public-picker-value", "client_id": "test-google-client-id",
    }
    assert connection.access_token.encode() not in response.content
    assert connection.refresh_token.encode() not in response.content

    middleware = CSPMiddleware(lambda request: HttpResponse())
    path = reverse("toc:hub", kwargs={"slug": tournament.slug})
    request = RequestFactory().get(path)
    request.resolver_match = resolve(path)
    toc_response = middleware(request)
    assert toc_response["Cross-Origin-Opener-Policy"] == "same-origin-allow-popups"
    assert "https://accounts.google.com/gsi/client" in toc_response["Content-Security-Policy"]
    default_response = middleware(RequestFactory().get("/"))
    assert "https://accounts.google.com/gsi/client" not in default_response["Content-Security-Policy"]
