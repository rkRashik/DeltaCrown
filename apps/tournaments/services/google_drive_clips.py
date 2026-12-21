"""Google Drive API v3 & OAuth client for OwnLobby Share Clips.

Security invariants:
- OAuth access/refresh tokens are strictly server-side; never returned to participants or logged.
- Minimum necessary scope by default (``drive.file openid email`` via settings.GOOGLE_DRIVE_CLIPS_SCOPES).
- Uses ``requests`` with bounded timeouts; streams single chunks without holding full videos in memory.
"""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import requests
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from apps.tournaments.models.clip import GoogleDriveConnection

logger = logging.getLogger("tournaments.share_clips")

GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"
GOOGLE_USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_DRIVE_FILES_ENDPOINT = "https://www.googleapis.com/drive/v3/files"
GOOGLE_DRIVE_ABOUT_ENDPOINT = "https://www.googleapis.com/drive/v3/about"
GOOGLE_DRIVE_UPLOAD_ENDPOINT = "https://www.googleapis.com/upload/drive/v3/files"

_FOLDER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,128}$")
_FOLDER_URL_PATH_RE = re.compile(r"/folders/([A-Za-z0-9_-]{10,128})")
_RANGE_HEADER_RE = re.compile(r"bytes=(\d+)-(\d+)", re.IGNORECASE)

REQUEST_TIMEOUT_SECONDS = 20
UPLOAD_CHUNK_TIMEOUT_SECONDS = 45


class GoogleDriveError(Exception):
    """Typed error for Google Drive OAuth and API failures."""

    def __init__(self, message: str, *, code: str = "drive_error", status_code: int = 502):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def parse_drive_folder_id(raw_value: str) -> str:
    """Accept a raw Google Drive folder ID or Drive folder URL and return the normalized folder ID."""
    text = str(raw_value or "").strip()
    if not text:
        raise GoogleDriveError("Google Drive folder ID cannot be empty.", code="invalid_folder_id", status_code=400)

    if _FOLDER_ID_RE.fullmatch(text):
        return text

    parsed = urlparse(text)
    if parsed.scheme in {"http", "https"} and "google.com" in parsed.netloc.lower():
        match = _FOLDER_URL_PATH_RE.search(parsed.path or "")
        if match:
            return match.group(1)
        qs_id = parse_qs(parsed.query).get("id", [])
        if qs_id and _FOLDER_ID_RE.fullmatch(qs_id[0].strip()):
            return qs_id[0].strip()

    raise GoogleDriveError(
        "Enter a valid Google Drive folder ID or https://drive.google.com/drive/folders/<ID> URL.",
        code="invalid_folder_id",
        status_code=400,
    )


def _oauth_credentials() -> tuple[str, str]:
    client_id = str(getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "") or "").strip()
    client_secret = str(getattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "") or "").strip()
    if not client_id or not client_secret:
        raise GoogleDriveError(
            "Google OAuth client credentials are not configured on this server.",
            code="oauth_not_configured",
            status_code=503,
        )
    return client_id, client_secret


def build_organizer_oauth_url(*, redirect_uri: str, state: str) -> str:
    """Build the organizer-only Google OAuth authorization URL with minimum Drive scope."""
    client_id, _ = _oauth_credentials()
    scopes = getattr(
        settings,
        "GOOGLE_DRIVE_CLIPS_SCOPES",
        "https://www.googleapis.com/auth/drive.file openid email",
    )
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": scopes,
        "access_type": "offline",
        "include_granted_scopes": "false",
        "prompt": "consent",
        "state": state,
    }
    return f"{GOOGLE_AUTH_ENDPOINT}?{urlencode(params)}"


def exchange_code_for_tokens(*, code: str, redirect_uri: str) -> dict[str, Any]:
    """Exchange an OAuth authorization code for tokens and basic Google account identity."""
    client_id, client_secret = _oauth_credentials()
    try:
        resp = requests.post(
            GOOGLE_TOKEN_ENDPOINT,
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        logger.warning("Google OAuth token exchange network failure: %s", exc.__class__.__name__)
        raise GoogleDriveError("Could not reach Google OAuth token server.", code="oauth_network_error") from exc

    if resp.status_code != 200:
        logger.warning("Google OAuth token exchange returned HTTP %s", resp.status_code)
        raise GoogleDriveError("Google authorization failed or expired. Please try again.", code="oauth_exchange_failed", status_code=400)

    token_data = resp.json()
    access_token = str(token_data.get("access_token") or "").strip()
    if not access_token:
        raise GoogleDriveError("Google did not return an access token.", code="oauth_no_token", status_code=400)

    userinfo: dict[str, Any] = {}
    try:
        ui_resp = requests.get(
            GOOGLE_USERINFO_ENDPOINT,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        if ui_resp.status_code == 200:
            userinfo = ui_resp.json() or {}
    except requests.RequestException:
        pass

    expires_in = int(token_data.get("expires_in") or 3600)
    return {
        "access_token": access_token,
        "refresh_token": str(token_data.get("refresh_token") or "").strip(),
        "token_type": str(token_data.get("token_type") or "Bearer"),
        "scopes": str(token_data.get("scope") or ""),
        "expires_at": timezone.now() + timezone.timedelta(seconds=max(60, expires_in)),
        "google_email": str(userinfo.get("email") or "").strip(),
        "google_sub": str(userinfo.get("sub") or "").strip(),
    }


def ensure_valid_access_token(connection: GoogleDriveConnection) -> str:
    """Return a valid Drive access token, refreshing via refresh_token when expired."""
    if not connection or not connection.is_active:
        raise GoogleDriveError(
            "Organizer Google Drive connection is disconnected.",
            code="drive_disconnected",
            status_code=503,
        )

    if connection.access_token and not connection.is_token_expired:
        return connection.access_token

    if not connection.refresh_token:
        connection.last_error = "Missing Google refresh token. Reconnect Google Drive in TOC."
        connection.save(update_fields=["last_error", "updated_at"])
        raise GoogleDriveError(
            "Google Drive authorization expired. Organizer must reconnect in TOC.",
            code="drive_reauth_required",
            status_code=503,
        )

    client_id, client_secret = _oauth_credentials()
    try:
        resp = requests.post(
            GOOGLE_TOKEN_ENDPOINT,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": connection.refresh_token,
                "grant_type": "refresh_token",
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        logger.warning("Google Drive token refresh network failure for connection=%s", connection.pk)
        raise GoogleDriveError("Could not reach Google to refresh Drive authorization.", code="drive_refresh_network") from exc

    if resp.status_code != 200:
        err_msg = "Google Drive authorization was revoked or expired. Please reconnect."
        connection.last_error = f"Token refresh failed (HTTP {resp.status_code})."
        if resp.status_code in {400, 401}:
            connection.is_active = False
        connection.save(update_fields=["last_error", "is_active", "updated_at"])
        raise GoogleDriveError(err_msg, code="drive_reauth_required", status_code=503)

    payload = resp.json()
    new_access = str(payload.get("access_token") or "").strip()
    if not new_access:
        raise GoogleDriveError("Google token refresh returned no access token.", code="drive_reauth_required", status_code=503)

    expires_in = int(payload.get("expires_in") or 3600)
    connection.access_token = new_access
    if payload.get("refresh_token"):
        connection.refresh_token = str(payload["refresh_token"]).strip()
    connection.expires_at = timezone.now() + timezone.timedelta(seconds=max(60, expires_in))
    connection.last_error = ""
    connection.save(update_fields=["access_token", "refresh_token", "expires_at", "last_error", "updated_at"])
    return new_access


def revoke_connection(connection: GoogleDriveConnection) -> None:
    """Revoke organizer Google Drive tokens best-effort and deactivate locally."""
    token_to_revoke = connection.refresh_token or connection.access_token
    if token_to_revoke:
        try:
            requests.post(
                GOOGLE_REVOKE_ENDPOINT,
                params={"token": token_to_revoke},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=10,
            )
        except requests.RequestException:
            pass
    connection.access_token = ""
    connection.refresh_token = ""
    connection.expires_at = None
    connection.is_active = False
    connection.last_error = ""
    connection.save(
        update_fields=["access_token", "refresh_token", "expires_at", "is_active", "last_error", "updated_at"]
    )


def verify_folder_access(connection: GoogleDriveConnection, folder_id: str) -> dict[str, Any]:
    """Verify the organizer Drive connection can inspect and write into ``folder_id``."""
    folder_id = parse_drive_folder_id(folder_id)
    access_token = ensure_valid_access_token(connection)
    try:
        resp = requests.get(
            f"{GOOGLE_DRIVE_FILES_ENDPOINT}/{folder_id}",
            params={
                "fields": "id,name,mimeType,trashed,capabilities(canAddChildren)",
                "supportsAllDrives": "true",
            },
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise GoogleDriveError("Could not reach Google Drive to verify folder.", code="drive_network_error") from exc

    if resp.status_code == 404:
        raise GoogleDriveError(
            "Folder not accessible with current Drive permissions. Under minimum drive.file permission, "
            "create a dedicated folder from TOC or configure GOOGLE_DRIVE_CLIPS_SCOPES if using a pre-existing Drive folder.",
            code="folder_not_accessible",
            status_code=400,
        )
    if resp.status_code in {401, 403}:
        raise GoogleDriveError(
            "Google Drive denied access to this folder. Reconnect or check folder permissions.",
            code="folder_forbidden",
            status_code=403,
        )
    if resp.status_code != 200:
        raise GoogleDriveError(
            f"Google Drive folder verification failed (HTTP {resp.status_code}).",
            code="folder_verify_failed",
            status_code=502,
        )

    data = resp.json() or {}
    if data.get("trashed"):
        raise GoogleDriveError("Selected Google Drive folder is in Trash.", code="folder_trashed", status_code=400)
    if data.get("mimeType") != "application/vnd.google-apps.folder":
        raise GoogleDriveError("Selected Google Drive ID is not a folder.", code="not_a_folder", status_code=400)
    can_add = (data.get("capabilities") or {}).get("canAddChildren", True)
    if not can_add:
        raise GoogleDriveError("Your Google account cannot upload files into this folder.", code="folder_read_only", status_code=403)

    return {
        "id": data.get("id", folder_id),
        "name": data.get("name", ""),
        "can_add_children": bool(can_add),
    }


def create_drive_folder(
    connection: GoogleDriveConnection,
    *,
    name: str,
    parent_folder_id: str = "",
) -> dict[str, Any]:
    """Create a folder inside the organizer's Google Drive (accessible via ``drive.file``)."""
    access_token = ensure_valid_access_token(connection)
    clean_name = re.sub(r"[\x00-\x1f<>:\"/\\|?*]+", " ", str(name or "").strip())[:120] or "OwnLobby Clips"
    body: dict[str, Any] = {
        "name": clean_name,
        "mimeType": "application/vnd.google-apps.folder",
    }
    if parent_folder_id:
        body["parents"] = [parse_drive_folder_id(parent_folder_id)]

    try:
        resp = requests.post(
            GOOGLE_DRIVE_FILES_ENDPOINT,
            params={"fields": "id,name,webViewLink", "supportsAllDrives": "true"},
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json=body,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise GoogleDriveError("Could not reach Google Drive to create folder.", code="drive_network_error") from exc

    if resp.status_code not in {200, 201}:
        raise GoogleDriveError(
            f"Could not create Google Drive folder (HTTP {resp.status_code}).",
            code="folder_create_failed",
            status_code=400 if resp.status_code < 500 else 502,
        )
    data = resp.json() or {}
    return {
        "id": str(data.get("id") or ""),
        "name": str(data.get("name") or clean_name),
        "web_view_link": str(data.get("webViewLink") or ""),
    }


def initiate_resumable_upload(
    connection: GoogleDriveConnection,
    *,
    folder_id: str,
    filename: str,
    mime_type: str,
    file_size_bytes: int,
    description: str = "",
    client_origin: str = "",
) -> str:
    """Create a single-file Google Drive resumable upload session URI.

    Passing ``client_origin`` enables Google Drive CORS headers on the returned
    resumable upload ``Location`` URI so the browser can upload chunks directly
    without ever receiving OAuth tokens.
    """
    access_token = ensure_valid_access_token(connection)
    folder_id = parse_drive_folder_id(folder_id)

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Type": mime_type,
        "X-Upload-Content-Length": str(int(file_size_bytes)),
    }
    if client_origin:
        headers["Origin"] = client_origin

    metadata = {
        "name": filename,
        "parents": [folder_id],
    }
    if description:
        metadata["description"] = description[:1000]

    try:
        resp = requests.post(
            GOOGLE_DRIVE_UPLOAD_ENDPOINT,
            params={"uploadType": "resumable", "supportsAllDrives": "true"},
            headers=headers,
            json=metadata,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise GoogleDriveError("Could not reach Google Drive to start upload.", code="drive_init_network") from exc

    if resp.status_code == 404:
        raise GoogleDriveError(
            "Destination Google Drive folder was not found or is not accessible to the authorized Drive app.",
            code="folder_not_accessible",
            status_code=503,
        )
    if resp.status_code in {401, 403}:
        raise GoogleDriveError(
            "Google Drive rejected upload initialization. Organizer should reconnect Google Drive in TOC.",
            code="drive_auth_rejected",
            status_code=503,
        )
    if resp.status_code not in {200, 201}:
        raise GoogleDriveError(
            f"Google Drive failed to start upload session (HTTP {resp.status_code}).",
            code="drive_init_failed",
            status_code=502,
        )

    session_uri = resp.headers.get("Location", "").strip()
    if not session_uri:
        raise GoogleDriveError("Google Drive did not return a resumable upload URI.", code="drive_missing_location")
    return session_uri


def _parse_range_end(range_header: str) -> int:
    match = _RANGE_HEADER_RE.search(str(range_header or ""))
    if not match:
        return 0
    return int(match.group(2)) + 1


def upload_chunk_to_drive(
    session_uri: str,
    *,
    chunk_bytes: bytes,
    content_range: str,
) -> dict[str, Any]:
    """Forward one aligned byte-range chunk to an existing Google Drive resumable session URI."""
    try:
        resp = requests.put(
            session_uri,
            headers={
                "Content-Length": str(len(chunk_bytes)),
                "Content-Range": content_range,
            },
            data=chunk_bytes,
            timeout=UPLOAD_CHUNK_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise GoogleDriveError("Network error while streaming chunk to Google Drive.", code="drive_chunk_network") from exc

    if resp.status_code == 308:
        bytes_acked = _parse_range_end(resp.headers.get("Range", ""))
        return {"completed": False, "bytes_uploaded": bytes_acked}

    if resp.status_code in {200, 201}:
        payload = resp.json() or {}
        return {
            "completed": True,
            "drive_file_id": str(payload.get("id") or ""),
            "drive_name": str(payload.get("name") or ""),
        }

    if resp.status_code in {404, 410}:
        raise GoogleDriveError("Upload session expired on Google Drive.", code="drive_session_expired", status_code=410)

    if resp.status_code in {429, 500, 502, 503, 504}:
        raise GoogleDriveError(
            f"Temporary Google Drive error (HTTP {resp.status_code}). Retry chunk.",
            code="drive_transient_error",
            status_code=503,
        )

    raise GoogleDriveError(
        f"Google Drive rejected upload chunk (HTTP {resp.status_code}).",
        code="drive_chunk_rejected",
        status_code=502,
    )


def probe_resumable_upload_status(session_uri: str, *, total_bytes: int) -> dict[str, Any]:
    """Ask Google Drive how many bytes are uploaded for ``session_uri`` or if it is complete."""
    if not session_uri:
        return {"state": "missing", "bytes_uploaded": 0}
    try:
        resp = requests.put(
            session_uri,
            headers={
                "Content-Length": "0",
                "Content-Range": f"bytes */{int(total_bytes)}",
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise GoogleDriveError("Could not reach Google Drive to check upload progress.", code="drive_probe_network") from exc

    if resp.status_code == 308:
        return {
            "state": "incomplete",
            "bytes_uploaded": _parse_range_end(resp.headers.get("Range", "")),
        }
    if resp.status_code in {200, 201}:
        payload = resp.json() or {}
        return {
            "state": "completed",
            "bytes_uploaded": int(total_bytes),
            "drive_file_id": str(payload.get("id") or ""),
        }
    if resp.status_code in {404, 410}:
        return {"state": "expired", "bytes_uploaded": 0}

    raise GoogleDriveError(
        f"Unexpected Google Drive session probe status (HTTP {resp.status_code}).",
        code="drive_probe_failed",
    )


def get_storage_remaining(connection: GoogleDriveConnection) -> int | None:
    """Free bytes on the connected Drive account, or ``None`` when unlimited/unknown (never blocks uploads on error)."""
    cache_key = f"clips:drive-free:v1:{connection.pk}"
    cached = cache.get(cache_key)
    if cached is not None:
        return None if cached < 0 else int(cached)
    try:
        access_token = ensure_valid_access_token(connection)
        resp = requests.get(
            GOOGLE_DRIVE_ABOUT_ENDPOINT,
            params={"fields": "storageQuota(limit,usage)"},
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        if resp.status_code != 200:
            return None
        quota = (resp.json() or {}).get("storageQuota") or {}
        limit = int(quota["limit"]) if quota.get("limit") else None
        usage = int(quota.get("usage") or 0)
    except (GoogleDriveError, requests.RequestException, ValueError, TypeError):
        return None
    free = None if limit is None else max(0, limit - usage)
    cache.set(cache_key, -1 if free is None else free, timeout=60)
    return free


def trash_drive_file(connection: GoogleDriveConnection, file_id: str) -> bool:
    """Best-effort: move an orphaned upload to Drive Trash (never a permanent delete)."""
    if not file_id or not _FOLDER_ID_RE.fullmatch(str(file_id).strip()):
        return False
    try:
        access_token = ensure_valid_access_token(connection)
        resp = requests.patch(
            f"{GOOGLE_DRIVE_FILES_ENDPOINT}/{file_id}",
            params={"supportsAllDrives": "true"},
            headers={"Authorization": f"Bearer {access_token}"},
            json={"trashed": True},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        return resp.status_code == 200
    except (GoogleDriveError, requests.RequestException):
        logger.warning("Share Clips could not trash orphaned Drive file for connection=%s", connection.pk)
        return False


def open_media_stream(connection: GoogleDriveConnection, file_id: str, range_header: str = ""):
    """Open a streaming Drive download (honours Range). Caller must close the response."""
    file_id = str(file_id or "").strip()
    if not _FOLDER_ID_RE.fullmatch(file_id):
        raise GoogleDriveError("This video has no Drive file.", status_code=404)
    headers = {"Authorization": f"Bearer {ensure_valid_access_token(connection)}"}
    if range_header:
        headers["Range"] = range_header
    try:
        resp = requests.get(f"{GOOGLE_DRIVE_FILES_ENDPOINT}/{file_id}", params={"alt": "media", "supportsAllDrives": "true"},
                            headers=headers, stream=True, timeout=REQUEST_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise GoogleDriveError("Video is temporarily unavailable.", status_code=502) from exc
    if resp.status_code not in (200, 206):
        resp.close()
        raise GoogleDriveError("Video is temporarily unavailable.", status_code=404 if resp.status_code == 404 else 502)
    return resp


def read_video_metadata(connection: GoogleDriveConnection, file_id: str, *, timeout: int = REQUEST_TIMEOUT_SECONDS) -> dict[str, Any]:
    if not file_id or not _FOLDER_ID_RE.fullmatch(str(file_id).strip()):
        raise GoogleDriveError("Missing or invalid Google Drive file ID.", code="invalid_drive_file", status_code=400)

    access_token = ensure_valid_access_token(connection)
    try:
        resp = requests.get(
            f"{GOOGLE_DRIVE_FILES_ENDPOINT}/{file_id}",
            params={
                "fields": "id,name,size,mimeType,parents,webViewLink,trashed,originalFilename,createdTime,videoMediaMetadata(durationMillis)",
                "supportsAllDrives": "true",
            },
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise GoogleDriveError("Could not reach Google Drive to verify uploaded clip.", code="drive_verify_network") from exc

    if resp.status_code != 200:
        raise GoogleDriveError(
            "Uploaded clip could not be verified on Google Drive.",
            code="drive_verify_failed",
            status_code=400 if resp.status_code == 404 else 502,
        )

    try:
        meta = resp.json()
    except ValueError as exc:
        raise GoogleDriveError("Drive returned unreadable clip metadata.", code="drive_verify_response") from exc
    if not isinstance(meta, dict):
        raise GoogleDriveError("Drive returned unreadable clip metadata.", code="drive_verify_response")
    if meta.get("trashed"):
        raise GoogleDriveError("Uploaded clip was trashed before verification.", code="drive_file_trashed", status_code=400)

    try:
        actual_size = int(meta.get("size") or 0)
    except (TypeError, ValueError):
        actual_size = 0

    video = meta.get("videoMediaMetadata")
    duration = str(video.get("durationMillis", "")) if isinstance(video, dict) else ""
    return {
        "id": str(meta.get("id") or file_id),
        "parents": meta.get("parents") or [],
        "name": str(meta.get("name") or ""),
        "original_filename": str(meta.get("originalFilename") or ""),
        "created_time": str(meta.get("createdTime") or ""),
        "size": actual_size,
        "duration_ms": int(duration) if duration.isdecimal() and len(duration) <= 15 else None,
        "mime_type": str(meta.get("mimeType") or ""),
        "web_view_link": str(meta.get("webViewLink") or ""),
    }


def verify_uploaded_file(
    connection: GoogleDriveConnection,
    *,
    file_id: str,
    expected_size: int,
    expected_folder_id: str = "",
    expected_name: str = "",
    timeout: int = REQUEST_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Server-side verification that the file exists in Google Drive with exact byte size."""
    meta = read_video_metadata(connection, file_id, timeout=timeout)
    actual_size = meta["size"]
    if actual_size != int(expected_size):
        raise GoogleDriveError(
            f"Uploaded size mismatch (expected {expected_size} bytes, got {actual_size} bytes).",
            code="size_mismatch",
            status_code=400,
        )

    parents = meta["parents"]
    if expected_folder_id and expected_folder_id not in parents:
        raise GoogleDriveError("Uploaded clip is not in the expected tournament Drive folder.", code="folder_mismatch", status_code=403)
    # The Drive name embeds this session's id, so a client cannot claim someone else's file.
    if expected_name and meta["name"] != expected_name:
        raise GoogleDriveError("Uploaded file does not belong to this upload session.", code="file_mismatch", status_code=403)

    return meta


def abort_resumable_upload(session_uri: str) -> None:
    """Best-effort cleanup of an abandoned Google Drive resumable upload session."""
    if not session_uri:
        return
    try:
        requests.delete(session_uri, timeout=10)
    except requests.RequestException:
        pass
