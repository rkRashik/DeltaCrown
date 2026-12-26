"""Business logic, validation, quotas, rate limits, and session management for Share Clips."""

from __future__ import annotations

import hashlib
import logging
import os
import re
from typing import Any
from urllib.parse import urlparse

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.tournaments.models import Match, Registration, Tournament
from apps.tournaments.models.clip import (
    DEFAULT_ALLOWED_VIDEO_EXTENSIONS,
    DEFAULT_DRIVE_FOLDER_ID,
    ClipSubmission,
    GoogleDriveConnection,
    TournamentClipSettings,
)
from apps.tournaments.services import google_drive_clips as gdrive
from apps.tournaments.services.participant_identity import ParticipantIdentityService

logger = logging.getLogger("tournaments.share_clips")

SESSION_TOKEN_SALT = "ownlobby.share_clips.session.v1"
GLOBAL_RATE_MULTIPLIER = 20
DRIVE_GRANULAR_CHUNK_BYTES = 256 * 1024  # Google Drive resumable chunks must align to 256 KiB.
MAX_PROXY_CHUNK_BYTES = int(getattr(settings, "GOOGLE_DRIVE_CLIPS_PROXY_CHUNK_BYTES", 2 * 1024 * 1024))

ALLOWED_VIDEO_MIME_PREFIX = "video/"
ALLOWED_FALLBACK_MIMES = {
    "",
    "application/octet-stream",
    "application/mp4",
    "application/x-matroska",
    "application/vnd.apple.mpegurl",
}
SAFE_MIME_BY_EXTENSION = {
    "mp4": "video/mp4",
    "m4v": "video/x-m4v",
    "mov": "video/quicktime",
    "webm": "video/webm",
    "mkv": "video/x-matroska",
    "avi": "video/x-msvideo",
    "3gp": "video/3gpp",
}

_DISALLOWED_MAGIC_PREFIXES = (
    b"MZ",        # Windows PE executable
    b"\x7fELF",   # ELF binary
    b"#!",        # Script shebang
    b"%PDF-",     # PDF document
    b"<!DOCTYPE", # HTML
    b"<html",     # HTML
    b"<script",   # JS/HTML
    b"<?php",     # PHP
)


class ClipServiceError(Exception):
    """Typed domain exception raised by Share Clips operations."""

    def __init__(self, message: str, *, code: str = "clip_error", status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def get_or_create_clip_settings(tournament: Tournament) -> TournamentClipSettings:
    default_folder = getattr(settings, "GOOGLE_DRIVE_CLIPS_DEFAULT_FOLDER_ID", DEFAULT_DRIVE_FOLDER_ID)
    obj, _ = TournamentClipSettings.objects.get_or_create(
        tournament=tournament,
        defaults={"drive_folder_id": default_folder or DEFAULT_DRIVE_FOLDER_ID},
    )
    return obj


def client_ip(request) -> str:
    """Client IP that a caller cannot spoof via ``X-Forwarded-For``.

    Each trusted proxy appends the peer it saw, so only the right-hand entries are
    trustworthy. ``CLIPS_TRUSTED_PROXY_HOPS`` is how many proxies sit in front of the
    app (Render alone = 1, Cloudflare + Render = 2); the client is the entry just
    before them. Fewer entries than hops means the header was not set by our proxies,
    so fall back to ``REMOTE_ADDR``.
    """
    hops = max(0, int(getattr(settings, "CLIPS_TRUSTED_PROXY_HOPS", 1)))
    parts = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
    if hops and len(parts) >= hops:
        return parts[-hops][:64]
    return (request.META.get("REMOTE_ADDR") or "unknown")[:64]


def hash_client_ip(request) -> str:
    return hashlib.sha256(client_ip(request).encode("utf-8")).hexdigest()[:24]


def sanitize_video_filename(raw_name: str, *, allowed_extensions: list[str]) -> tuple[str, str]:
    """Normalize client filename and return ``(clean_filename, lowercase_ext)``."""
    base = os.path.basename(str(raw_name or "").replace("\\", "/")).strip()
    base = re.sub(r"[\x00-\x1f\x7f]+", "", base)
    if not base or "." not in base:
        raise ClipServiceError("File must include a valid video extension (e.g. .mp4, .mov).", code="invalid_extension")

    stem, ext = base.rsplit(".", 1)
    ext = ext.strip().lower()
    if ext not in set(allowed_extensions):
        allowed_label = ", ".join(f".{e}" for e in allowed_extensions)
        raise ClipServiceError(
            f"Unsupported video format '.{ext}'. Allowed formats: {allowed_label}.",
            code="unsupported_extension",
        )

    clean_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")[:90] or "clip"
    return f"{clean_stem}.{ext}", ext


def validate_video_metadata(
    clip_settings: TournamentClipSettings,
    *,
    filename: str,
    mime_type: str,
    file_size_bytes: int,
) -> tuple[str, str, str]:
    """Validate filename, extension, MIME type, and file size against tournament limits."""
    clean_name, ext = sanitize_video_filename(filename, allowed_extensions=clip_settings.effective_extensions)

    try:
        size_int = int(file_size_bytes)
    except (TypeError, ValueError) as exc:
        raise ClipServiceError("Invalid file size.", code="invalid_file_size") from exc

    if size_int <= 0:
        raise ClipServiceError("Video file cannot be empty.", code="empty_file")

    max_bytes = clip_settings.max_file_size_bytes
    if size_int > max_bytes:
        raise ClipServiceError(
            f"Video exceeds the {clip_settings.max_file_size_mb} MB per-clip limit.",
            code="file_too_large",
            status_code=413,
        )

    normalized_mime = str(mime_type or "").split(";", 1)[0].strip().lower()
    if normalized_mime and not normalized_mime.startswith(ALLOWED_VIDEO_MIME_PREFIX) and normalized_mime not in ALLOWED_FALLBACK_MIMES:
        raise ClipServiceError(
            f"Unsupported file MIME type '{normalized_mime}'. Only video files are permitted.",
            code="unsupported_mime",
        )

    effective_mime = (
        normalized_mime
        if normalized_mime.startswith(ALLOWED_VIDEO_MIME_PREFIX)
        else SAFE_MIME_BY_EXTENSION.get(ext, "video/mp4")
    )
    return clean_name, ext, effective_mime


def validate_first_chunk_bytes(chunk_bytes: bytes) -> None:
    """Reject non-video executables/scripts/documents on chunk 0 in proxy streaming mode."""
    if not chunk_bytes:
        raise ClipServiceError("Empty upload chunk.", code="empty_chunk")
    head = chunk_bytes[:64].lstrip()
    lower_head = head.lower()
    for sig in _DISALLOWED_MAGIC_PREFIXES:
        if head.startswith(sig) or lower_head.startswith(sig.lower()):
            raise ClipServiceError("File content failed video validation.", code="invalid_video_header")


def check_submission_rate_limit(
    tournament: Tournament,
    *,
    ip_hash: str,
    user_id: int | None,
    limit_per_hour: int,
) -> None:
    """Enforce per-hour upload-session rate limiting without hitting the database."""
    actor = f"u:{user_id}" if user_id else f"ip:{ip_hash}"
    # Backstop for spoofed or rotating client IPs: one shared cap for the whole tournament.
    buckets = (
        (f"clips:rl:v1:{tournament.id}:{actor}", int(limit_per_hour)),
        (f"clips:rl:v1:{tournament.id}:all", int(limit_per_hour) * GLOBAL_RATE_MULTIPLIER),
    )
    try:
        for cache_key, cap in buckets:
            current = cache.get(cache_key)
            if current is not None and int(current) >= cap:
                raise ClipServiceError(
                    "Hourly upload limit reached for this tournament. Please try again later.",
                    code="rate_limited",
                    status_code=429,
                )
        for cache_key, _cap in buckets:
            if cache.get(cache_key) is None:
                cache.set(cache_key, 1, timeout=3600)
                continue
            try:
                cache.incr(cache_key)
            except Exception:
                cache.set(cache_key, int(cache.get(cache_key) or 0) + 1, timeout=3600)
    except ClipServiceError:
        raise
    except Exception:
        # Cache outage should not break uploads; fail-open with warning.
        logger.warning("Share Clips rate-limit cache check failed", exc_info=True)


def expire_stale_sessions(tournament: Tournament) -> int:
    """Mark expired active sessions so they release reserved storage quota."""
    now = timezone.now()
    # The Drive session URI is kept so ``reap_expired_sessions`` can still finalize or discard a finished file.
    return ClipSubmission.objects.filter(
        tournament=tournament,
        status__in=ClipSubmission.ACTIVE_STATUSES,
        expires_at__lte=now,
    ).update(status=ClipSubmission.STATUS_EXPIRED, updated_at=now)


def compute_quota_usage(tournament: Tournament, clip_settings: TournamentClipSettings) -> dict[str, int]:
    """Return completed, reserved, total_used, and quota_bytes for ``tournament``."""
    now = timezone.now()
    completed_bytes = (
        ClipSubmission.objects.filter(tournament=tournament, status=ClipSubmission.STATUS_COMPLETED)
        .aggregate(total=Sum("file_size_bytes"))
        .get("total")
        or 0
    )
    reserved_bytes = (
        ClipSubmission.objects.filter(
            tournament=tournament,
            status__in=ClipSubmission.ACTIVE_STATUSES,
            expires_at__gt=now,
        )
        .aggregate(total=Sum("file_size_bytes"))
        .get("total")
        or 0
    )
    quota_bytes = clip_settings.tournament_quota_bytes
    used_bytes = int(completed_bytes) + int(reserved_bytes)
    return {
        "completed_bytes": int(completed_bytes),
        "reserved_bytes": int(reserved_bytes),
        "used_bytes": used_bytes,
        "quota_bytes": quota_bytes,
        "remaining_bytes": max(0, quota_bytes - used_bytes),
    }


def sign_session_token(submission: ClipSubmission) -> str:
    """Create a scoped, signed token authorizing chunk/complete/cancel calls for one upload session."""
    return signing.dumps(
        {"sid": str(submission.session_uuid), "tid": submission.tournament_id},
        salt=SESSION_TOKEN_SALT,
    )


def verify_session_token(submission: ClipSubmission, token: str) -> bool:
    if not token:
        return False
    max_age = int(getattr(settings, "GOOGLE_DRIVE_CLIPS_SESSION_TTL_HOURS", 6)) * 3600 + 300
    try:
        payload = signing.loads(token, salt=SESSION_TOKEN_SALT, max_age=max_age)
    except signing.BadSignature:
        return False
    return (
        isinstance(payload, dict)
        and str(payload.get("sid") or "") == str(submission.session_uuid)
        and int(payload.get("tid") or 0) == submission.tournament_id
    )


def _user_team_ids(user) -> list[int]:
    if not user or not getattr(user, "is_authenticated", False):
        return []
    try:
        from apps.organizations.models import TeamMembership

        return list(
            TeamMembership.objects.filter(user=user, status=TeamMembership.Status.ACTIVE).values_list("team_id", flat=True)
        )
    except Exception:
        return []


def resolve_player_association(
    tournament: Tournament,
    user,
    *,
    match_id: int | None = None,
) -> tuple[Registration | None, Match | None]:
    """Resolve authenticated player's registration and optional verified match association."""
    if not user or not getattr(user, "is_authenticated", False):
        return None, None

    team_ids = _user_team_ids(user)
    reg_q = Q(user=user) | Q(partner=user)
    if team_ids:
        reg_q |= Q(team_id__in=team_ids)

    registration = (
        Registration.objects.filter(tournament=tournament, is_deleted=False)
        .filter(reg_q)
        .order_by("-created_at")
        .first()
    )

    match_obj = None
    if match_id:
        match_obj = Match.objects.filter(
            pk=match_id,
            tournament=tournament,
            is_deleted=False,
        ).first()
        if not match_obj:
            raise ClipServiceError("Selected match does not belong to this tournament.", code="invalid_match", status_code=404)

        from apps.tournaments.services.staff_permission_checker import StaffPermissionChecker

        is_staff = StaffPermissionChecker(tournament, user).can_access_organizer_hub()
        if not is_staff:
            participant_ids = {user.id, *team_ids}
            if registration:
                participant_ids.add(registration.id)
                if registration.team_id:
                    participant_ids.add(registration.team_id)
            if match_obj.participant1_id not in participant_ids and match_obj.participant2_id not in participant_ids:
                raise ClipServiceError(
                    "You can only attach clips to matches you participated in.",
                    code="match_not_participant",
                    status_code=403,
                )

    return registration, match_obj


def get_participant_matches(tournament: Tournament, user) -> list[dict[str, Any]]:
    """Return tournament matches for the authenticated player (used in Hub Share Clips picker)."""
    if not user or not getattr(user, "is_authenticated", False):
        return []
    team_ids = _user_team_ids(user)
    reg_ids = list(
        Registration.objects.filter(tournament=tournament, is_deleted=False)
        .filter(Q(user=user) | Q(partner=user))
        .values_list("id", flat=True)
    )
    participant_ids = {user.id, *team_ids, *reg_ids}
    if not participant_ids:
        return []

    matches = (
        Match.objects.filter(tournament=tournament, is_deleted=False)
        .filter(Q(participant1_id__in=participant_ids) | Q(participant2_id__in=participant_ids))
        .order_by("-completed_at", "-round_number", "-match_number")[:25]
    )
    matches = list(matches)
    names = ParticipantIdentityService.names(tournament, [pid for m in matches for pid in (m.participant1_id, m.participant2_id)])
    return [
        {
            "id": m.id,
            "round_number": m.round_number,
            "match_number": m.match_number,
            "state": m.state,
            "label": " vs ".join(filter(None, ParticipantIdentityService.sides(m, names))) + f", round {m.round_number}",
        }
        for m in matches
    ]


def _resolve_active_drive_connection(clip_settings: TournamentClipSettings | None, tournament: Tournament) -> GoogleDriveConnection:
    conn = clip_settings.drive_connection if clip_settings else None
    if conn and conn.is_usable:
        return conn
    # Fallback to tournament organizer's active connection if linked later
    organizer_conn = GoogleDriveConnection.objects.filter(user=tournament.organizer, is_active=True).first()
    if organizer_conn and organizer_conn.is_usable:
        return organizer_conn
    raise ClipServiceError(
        "Clip uploads are not ready yet because the organizer has not connected Google Drive.",
        code="drive_not_connected",
        status_code=503,
    )


def drive_ready(clip_settings: TournamentClipSettings, tournament: Tournament) -> bool:
    """True when a usable organizer Drive connection AND a destination folder are configured."""
    if not (clip_settings.drive_folder_id or "").strip():
        return False
    conn = clip_settings.drive_connection
    if conn and conn.is_usable:
        return True
    return GoogleDriveConnection.objects.filter(user_id=tournament.organizer_id, is_active=True).exists()


def _validated_client_origin(request) -> str:
    raw_origin = str(request.META.get("HTTP_ORIGIN") or "").strip()
    if not raw_origin:
        scheme = "https" if request.is_secure() else "http"
        host = request.get_host()
        return f"{scheme}://{host}" if host else ""
    parsed = urlparse(raw_origin)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return ""


def _build_drive_filename(
    *,
    tournament: Tournament,
    match: Match | None,
    user,
    session_uuid_str: str,
    clean_name: str,
    guest_name: str = "",
) -> str:
    slug_part = re.sub(r"[^A-Za-z0-9_-]+", "", tournament.slug)[:24] or f"t{tournament.id}"
    match_part = f"R{match.round_number}M{match.match_number}" if match else "Unassigned"
    user_part = re.sub(r"[^A-Za-z0-9_-]+", "", getattr(user, "username", "") or "")[:20]
    if not user_part:
        user_part = re.sub(r"[^A-Za-z0-9_-]+", "", re.sub(r"\s+", "_", guest_name.strip()))[:20] or "Guest"
    short_id = session_uuid_str.split("-", 1)[0]
    return f"[{slug_part}]_{match_part}_{user_part}_{short_id}_{clean_name}"[:240]


def assert_upload_access_allowed(
    tournament: Tournament,
    clip_settings: TournamentClipSettings,
    *,
    source: str,
    user=None,
) -> None:
    """Enforce organizer enablement, guest-link validity, and upload access policy."""
    if not clip_settings.enabled:
        raise ClipServiceError(
            "Clip submissions are currently disabled for this tournament.",
            code="clips_disabled",
            status_code=403,
        )

    if source == ClipSubmission.SOURCE_GUEST_LINK and not clip_settings.has_active_guest_link:
        raise ClipServiceError(
            "This upload link has expired or been revoked.",
            code="guest_link_revoked",
            status_code=403,
        )

    if clip_settings.access_policy == TournamentClipSettings.ACCESS_MEMBERS_ONLY:
        if not user or not getattr(user, "is_authenticated", False):
            raise ClipServiceError(
                "Sign in with a registered tournament account to upload clips.",
                code="members_only_auth_required",
                status_code=401,
            )
        reg, _ = resolve_player_association(tournament, user)
        if not reg:
            raise ClipServiceError(
                "Only registered participants of this tournament can upload clips.",
                code="not_participant",
                status_code=403,
            )


def assert_submission_still_authorized(submission: ClipSubmission, *, user=None) -> TournamentClipSettings:
    """Re-verify policy and link status for in-flight chunks, status checks, and completion."""
    clip_settings = get_or_create_clip_settings(submission.tournament)
    effective_user = submission.submitted_by_user or (
        user if (user and getattr(user, "is_authenticated", False)) else None
    )
    assert_upload_access_allowed(
        submission.tournament,
        clip_settings,
        source=submission.source,
        user=effective_user,
    )
    return clip_settings


def create_upload_session(
    *,
    request,
    tournament: Tournament,
    clip_settings: TournamentClipSettings,
    filename: str,
    mime_type: str,
    file_size_bytes: int,
    source: str,
    user=None,
    match_id: int | None = None,
    client_note: str = "",
    guest_name: str = "",
    idempotency_key: str = "",
    preferred_mode: str = "",
) -> dict[str, Any]:
    """Validate, reserve quota, initiate Google Drive resumable upload, and persist ClipSubmission."""
    assert_upload_access_allowed(tournament, clip_settings, source=source, user=user)

    clean_name, _ext, effective_mime = validate_video_metadata(
        clip_settings,
        filename=filename,
        mime_type=mime_type,
        file_size_bytes=file_size_bytes,
    )
    ip_hash = hash_client_ip(request)
    clean_idem = re.sub(r"[^A-Za-z0-9_.:-]+", "", str(idempotency_key or "").strip())[:120]

    # Idempotent replay guard: return existing active/completed session for the same submitter + key
    if clean_idem:
        existing = ClipSubmission.objects.filter(tournament=tournament, idempotency_key=clean_idem).first()
        if existing:
            same_actor = (
                (user and getattr(user, "is_authenticated", False) and existing.submitted_by_user_id == user.id)
                or (not existing.submitted_by_user_id and existing.submitter_ip_hash == ip_hash)
            )
            if not same_actor:
                raise ClipServiceError("Duplicate request key conflict.", code="idempotency_conflict", status_code=409)
            if existing.status in ClipSubmission.ACTIVE_STATUSES and not existing.is_expired:
                return serialize_session_init_response(existing, reuse=True)
            if existing.status == ClipSubmission.STATUS_COMPLETED:
                return serialize_session_init_response(existing, reuse=True)

    check_submission_rate_limit(
        tournament,
        ip_hash=ip_hash,
        user_id=getattr(user, "id", None) if (user and getattr(user, "is_authenticated", False)) else None,
        limit_per_hour=clip_settings.max_submissions_per_hour,
    )

    registration, match_obj = resolve_player_association(tournament, user, match_id=match_id)
    drive_conn = _resolve_active_drive_connection(clip_settings, tournament)
    if not (clip_settings.drive_folder_id or "").strip():
        raise ClipServiceError(
            "Clip uploads are not ready yet because the organizer has not set up a Drive folder.",
            code="folder_not_configured",
            status_code=503,
        )
    folder_id = gdrive.parse_drive_folder_id(clip_settings.drive_folder_id)

    drive_free = gdrive.get_storage_remaining(drive_conn)
    if drive_free is not None and int(file_size_bytes) > drive_free:
        raise ClipServiceError(
            "The organizer's Google Drive is full. Please tell the organizer.",
            code="drive_storage_full",
            status_code=507,
        )
    reap_expired_sessions(tournament, limit=3)

    direct_default = bool(getattr(settings, "GOOGLE_DRIVE_CLIPS_DIRECT_DEFAULT", True))
    mode = ClipSubmission.MODE_PROXY if preferred_mode == ClipSubmission.MODE_PROXY or not direct_default else ClipSubmission.MODE_DIRECT

    ttl_hours = max(1, int(getattr(settings, "GOOGLE_DRIVE_CLIPS_SESSION_TTL_HOURS", 6)))
    expires_at = timezone.now() + timezone.timedelta(hours=ttl_hours)

    with transaction.atomic():
        locked_settings = TournamentClipSettings.objects.select_for_update().get(pk=clip_settings.pk)
        expire_stale_sessions(tournament)
        usage = compute_quota_usage(tournament, locked_settings)
        if int(file_size_bytes) > usage["remaining_bytes"]:
            raise ClipServiceError(
                "Tournament clip storage quota reached. Contact the tournament organizer.",
                code="quota_exceeded",
                status_code=507,
            )

        is_authenticated = bool(user and getattr(user, "is_authenticated", False))
        guest_name = str(guest_name or "").strip()[:40]
        if source == ClipSubmission.SOURCE_GUEST_LINK and not is_authenticated:
            if not guest_name:
                raise ClipServiceError("Please add your name so the organizer knows whose clip this is.", code="name_required", status_code=400)
            client_note = f"{guest_name}: {client_note.strip()}" if str(client_note or "").strip() else guest_name
        submission = ClipSubmission(
            tournament=tournament,
            match=match_obj,
            registration=registration,
            submitted_by_user=user if is_authenticated else None,
            source=source if source in {
                ClipSubmission.SOURCE_HUB,
                ClipSubmission.SOURCE_MATCH_ROOM,
                ClipSubmission.SOURCE_GUEST_LINK,
            } else ClipSubmission.SOURCE_GUEST_LINK,
            assignment_status=(
                ClipSubmission.ASSIGNMENT_ASSIGNED
                if (is_authenticated and (match_obj or registration))
                else ClipSubmission.ASSIGNMENT_UNASSIGNED
            ),
            original_filename=clean_name,
            sanitized_filename="",
            mime_type=effective_mime,
            file_size_bytes=int(file_size_bytes),
            upload_mode=mode,
            status=ClipSubmission.STATUS_INITIATED,
            drive_folder_id=folder_id,
            client_note=str(client_note or "").strip()[:200],
            submitter_ip_hash=ip_hash,
            idempotency_key=clean_idem,
            expires_at=expires_at,
        )
        submission.sanitized_filename = _build_drive_filename(
            tournament=tournament,
            match=match_obj,
            user=user if is_authenticated else None,
            session_uuid_str=str(submission.session_uuid),
            clean_name=clean_name,
            guest_name=guest_name,
        )

        client_origin = _validated_client_origin(request) if mode == ClipSubmission.MODE_DIRECT else ""
        description = (
            f"Tournament: {tournament.name} ({tournament.slug}) | "
            f"Source: {submission.source} | "
            f"Submitter: {getattr(user, 'username', 'Guest') if is_authenticated else 'Guest'}"
        )
        if submission.client_note:
            description += f" | Note: {submission.client_note}"

        try:
            session_uri = gdrive.initiate_resumable_upload(
                drive_conn,
                folder_id=folder_id,
                filename=submission.sanitized_filename,
                mime_type=effective_mime,
                file_size_bytes=int(file_size_bytes),
                description=description,
                client_origin=client_origin,
            )
        except gdrive.GoogleDriveError as exc:
            raise ClipServiceError(str(exc), code=exc.code, status_code=exc.status_code) from exc

        submission.drive_session_uri = session_uri
        try:
            submission.save()
        except IntegrityError:
            if clean_idem:
                existing = ClipSubmission.objects.filter(tournament=tournament, idempotency_key=clean_idem).first()
                if existing:
                    return serialize_session_init_response(existing, reuse=True)
            raise

    return serialize_session_init_response(submission, reuse=False)


def serialize_session_init_response(submission: ClipSubmission, *, reuse: bool = False) -> dict[str, Any]:
    """Build client upload-session response without leaking any Google OAuth credentials."""
    from django.urls import reverse

    sid = str(submission.session_uuid)
    session_token = sign_session_token(submission)
    is_direct = submission.upload_mode == ClipSubmission.MODE_DIRECT and bool(submission.drive_session_uri)
    return {
        "session_uuid": sid,
        "session_token": session_token,
        "reused": reuse,
        "status": submission.status,
        "upload_mode": submission.upload_mode,
        "direct_upload_url": submission.drive_session_uri if is_direct else "",
        "proxy_chunk_url": reverse("tournaments:clip_session_chunk", kwargs={"session_uuid": sid}),
        "complete_url": reverse("tournaments:clip_session_complete", kwargs={"session_uuid": sid}),
        "status_url": reverse("tournaments:clip_session_status", kwargs={"session_uuid": sid}),
        "cancel_url": reverse("tournaments:clip_session_cancel", kwargs={"session_uuid": sid}),
        "proxy_chunk_bytes": MAX_PROXY_CHUNK_BYTES,
        "direct_chunk_bytes": 4 * 1024 * 1024,  # 4 MiB adaptive starting chunk (multiple of 256 KiB)
        "chunk_granularity_bytes": DRIVE_GRANULAR_CHUNK_BYTES,
        "bytes_uploaded": submission.bytes_uploaded,
        "file_size_bytes": submission.file_size_bytes,
        "expires_at": submission.expires_at.isoformat(),
    }


def switch_session_to_proxy_mode(submission: ClipSubmission) -> ClipSubmission:
    """Switch a session to server streaming fallback when client CORS/network blocks direct Drive PUT."""
    if submission.status not in ClipSubmission.ACTIVE_STATUSES:
        raise ClipServiceError("Upload session is no longer active.", code="session_not_active", status_code=409)
    if submission.is_expired:
        submission.status = ClipSubmission.STATUS_EXPIRED
        submission.save(update_fields=["status", "updated_at"])
        raise ClipServiceError("Upload session expired.", code="session_expired", status_code=410)

    if submission.upload_mode != ClipSubmission.MODE_PROXY:
        submission.upload_mode = ClipSubmission.MODE_PROXY
        submission.save(update_fields=["upload_mode", "updated_at"])
    return submission


def process_proxy_chunk(
    submission: ClipSubmission,
    *,
    start_byte: int,
    end_byte: int,
    total_bytes: int,
    chunk_bytes: bytes,
    user=None,
) -> dict[str, Any]:
    """Stream one bounded byte-range chunk through Django to Google Drive."""
    assert_submission_still_authorized(submission, user=user)
    if submission.status == ClipSubmission.STATUS_COMPLETED:
        return {
            "completed": True,
            "status": submission.status,
            "bytes_uploaded": submission.file_size_bytes,
            "drive_file_id": submission.drive_file_id,
        }
    if submission.status not in ClipSubmission.ACTIVE_STATUSES:
        raise ClipServiceError("Upload session is no longer active.", code="session_not_active", status_code=409)
    if submission.is_expired:
        submission.status = ClipSubmission.STATUS_EXPIRED
        submission.save(update_fields=["status", "updated_at"])
        raise ClipServiceError("Upload session expired.", code="session_expired", status_code=410)

    if total_bytes != submission.file_size_bytes:
        raise ClipServiceError("Total file size mismatch for upload session.", code="size_mismatch")
    if start_byte < 0 or end_byte < start_byte or end_byte >= total_bytes:
        raise ClipServiceError("Invalid Content-Range byte boundaries.", code="invalid_range")

    expected_len = end_byte - start_byte + 1
    if len(chunk_bytes) != expected_len:
        raise ClipServiceError("Chunk payload length does not match Content-Range.", code="chunk_length_mismatch")
    if len(chunk_bytes) > MAX_PROXY_CHUNK_BYTES:
        raise ClipServiceError("Chunk exceeds maximum proxy chunk size.", code="chunk_too_large", status_code=413)

    is_final_chunk = end_byte == (total_bytes - 1)
    if not is_final_chunk and (len(chunk_bytes) % DRIVE_GRANULAR_CHUNK_BYTES != 0 or start_byte % DRIVE_GRANULAR_CHUNK_BYTES != 0):
        raise ClipServiceError(
            "Intermediate chunks must align to 256 KiB boundaries.",
            code="unaligned_chunk",
        )

    if start_byte == 0:
        validate_first_chunk_bytes(chunk_bytes)

    if not submission.drive_session_uri:
        raise ClipServiceError("Google Drive upload URI is missing or closed.", code="missing_session_uri", status_code=410)

    if submission.upload_mode != ClipSubmission.MODE_PROXY or submission.status == ClipSubmission.STATUS_INITIATED:
        submission.upload_mode = ClipSubmission.MODE_PROXY
        submission.status = ClipSubmission.STATUS_UPLOADING
        submission.save(update_fields=["upload_mode", "status", "updated_at"])

    content_range = f"bytes {start_byte}-{end_byte}/{total_bytes}"
    try:
        result = gdrive.upload_chunk_to_drive(
            submission.drive_session_uri,
            chunk_bytes=chunk_bytes,
            content_range=content_range,
        )
    except gdrive.GoogleDriveError as exc:
        if exc.code == "drive_session_expired":
            submission.status = ClipSubmission.STATUS_EXPIRED
            submission.drive_session_uri = ""
            submission.error_code = exc.code
            submission.error_message = str(exc)
            submission.save(update_fields=["status", "drive_session_uri", "error_code", "error_message", "updated_at"])
        raise ClipServiceError(str(exc), code=exc.code, status_code=exc.status_code) from exc

    if result.get("completed"):
        submission.bytes_uploaded = submission.file_size_bytes
        if result.get("drive_file_id"):
            submission.drive_file_id = result["drive_file_id"]
        submission.status = ClipSubmission.STATUS_VERIFYING
        submission.save(update_fields=["bytes_uploaded", "drive_file_id", "status", "updated_at"])
        return {
            "completed": True,
            "status": submission.status,
            "bytes_uploaded": submission.bytes_uploaded,
            "drive_file_id": submission.drive_file_id,
        }

    acked = max(submission.bytes_uploaded, int(result.get("bytes_uploaded") or (end_byte + 1)))
    submission.bytes_uploaded = min(submission.file_size_bytes, acked)
    submission.status = ClipSubmission.STATUS_UPLOADING
    submission.save(update_fields=["bytes_uploaded", "status", "updated_at"])
    return {
        "completed": False,
        "status": submission.status,
        "bytes_uploaded": submission.bytes_uploaded,
    }


def refresh_upload_status(submission: ClipSubmission) -> ClipSubmission:
    """Sync active upload byte offset with Google Drive (supports resuming interrupted transfers)."""
    if submission.status not in ClipSubmission.ACTIVE_STATUSES:
        return submission
    if submission.is_expired:
        submission.status = ClipSubmission.STATUS_EXPIRED
        submission.save(update_fields=["status", "updated_at"])
        return submission
    if not submission.drive_session_uri:
        return submission

    try:
        probe = gdrive.probe_resumable_upload_status(
            submission.drive_session_uri,
            total_bytes=submission.file_size_bytes,
        )
    except gdrive.GoogleDriveError:
        return submission

    state = probe.get("state")
    if state == "expired":
        submission.status = ClipSubmission.STATUS_EXPIRED
        submission.drive_session_uri = ""
        submission.error_code = "drive_session_expired"
        submission.error_message = "Resumable upload session expired on Google Drive."
        submission.save(update_fields=["status", "drive_session_uri", "error_code", "error_message", "updated_at"])
    elif state == "incomplete":
        submission.bytes_uploaded = max(submission.bytes_uploaded, int(probe.get("bytes_uploaded") or 0))
        submission.save(update_fields=["bytes_uploaded", "updated_at"])
    elif state == "completed":
        submission.bytes_uploaded = submission.file_size_bytes
        if probe.get("drive_file_id"):
            submission.drive_file_id = str(probe["drive_file_id"])
        submission.status = ClipSubmission.STATUS_VERIFYING
        submission.save(update_fields=["bytes_uploaded", "drive_file_id", "status", "updated_at"])
    return submission


def complete_upload_session(
    submission: ClipSubmission,
    *,
    drive_file_id_hint: str = "",
    user=None,
) -> ClipSubmission:
    """Perform server-side completion verification against Google Drive and finalize submission."""
    clip_settings = assert_submission_still_authorized(submission, user=user)
    if submission.status == ClipSubmission.STATUS_COMPLETED:
        return submission
    if submission.status in {ClipSubmission.STATUS_CANCELLED, ClipSubmission.STATUS_EXPIRED}:
        raise ClipServiceError("Cannot complete a cancelled or expired upload session.", code="session_closed", status_code=409)
    if submission.is_expired:
        submission.status = ClipSubmission.STATUS_EXPIRED
        submission.save(update_fields=["status", "updated_at"])
        raise ClipServiceError("Upload session expired before verification.", code="session_expired", status_code=410)

    submission.status = ClipSubmission.STATUS_VERIFYING
    submission.save(update_fields=["status", "updated_at"])

    file_id = str(submission.drive_file_id or drive_file_id_hint or "").strip()
    if not file_id and submission.drive_session_uri:
        try:
            probe = gdrive.probe_resumable_upload_status(
                submission.drive_session_uri,
                total_bytes=submission.file_size_bytes,
            )
            if probe.get("state") == "completed":
                file_id = str(probe.get("drive_file_id") or "").strip()
            elif probe.get("state") == "incomplete":
                submission.bytes_uploaded = int(probe.get("bytes_uploaded") or submission.bytes_uploaded)
                submission.status = ClipSubmission.STATUS_UPLOADING
                submission.save(update_fields=["bytes_uploaded", "status", "updated_at"])
                raise ClipServiceError(
                    "Upload is still incomplete on Google Drive.",
                    code="upload_incomplete",
                    status_code=409,
                )
            elif probe.get("state") == "expired":
                submission.status = ClipSubmission.STATUS_EXPIRED
                submission.drive_session_uri = ""
                submission.save(update_fields=["status", "drive_session_uri", "updated_at"])
                raise ClipServiceError("Upload session expired on Google Drive.", code="session_expired", status_code=410)
        except gdrive.GoogleDriveError as exc:
            submission.status = ClipSubmission.STATUS_FAILED
            submission.error_code = exc.code
            submission.error_message = str(exc)
            submission.save(update_fields=["status", "error_code", "error_message", "updated_at"])
            raise ClipServiceError(str(exc), code=exc.code, status_code=exc.status_code) from exc

    if not file_id:
        submission.status = ClipSubmission.STATUS_FAILED
        submission.error_code = "missing_drive_file_id"
        submission.error_message = "Google Drive did not confirm a completed file ID."
        submission.save(update_fields=["status", "error_code", "error_message", "updated_at"])
        raise ClipServiceError(submission.error_message, code="missing_drive_file_id", status_code=400)

    drive_conn = _resolve_active_drive_connection(clip_settings, submission.tournament)

    if ClipSubmission.objects.filter(drive_file_id=file_id).exclude(pk=submission.pk).exists():
        submission.status = ClipSubmission.STATUS_FAILED
        submission.error_code = "duplicate_drive_file"
        submission.error_message = "This Drive file is already attached to another upload."
        submission.save(update_fields=["status", "error_code", "error_message", "updated_at"])
        raise ClipServiceError(submission.error_message, code="duplicate_drive_file", status_code=409)

    try:
        verified = gdrive.verify_uploaded_file(
            drive_conn,
            file_id=file_id,
            expected_size=submission.file_size_bytes,
            expected_folder_id=submission.drive_folder_id,
            expected_name=submission.sanitized_filename,
        )
    except gdrive.GoogleDriveError as exc:
        submission.status = ClipSubmission.STATUS_FAILED
        submission.error_code = exc.code
        submission.error_message = str(exc)
        submission.save(update_fields=["status", "error_code", "error_message", "updated_at"])
        raise ClipServiceError(str(exc), code=exc.code, status_code=exc.status_code) from exc

    return _mark_completed(submission, verified)


def _mark_completed(submission: ClipSubmission, verified: dict[str, Any]) -> ClipSubmission:
    submission.drive_filename = (verified.get("name") or "")[:255] or None
    submission.duration_ms = verified.get("duration_ms")
    submission.drive_file_id = verified["id"]
    submission.drive_web_view_link = verified.get("web_view_link", "")
    submission.bytes_uploaded = submission.file_size_bytes
    submission.status = ClipSubmission.STATUS_COMPLETED
    submission.completed_at = timezone.now()
    submission.drive_session_uri = ""
    submission.error_code = ""
    submission.error_message = ""
    submission.save(
        update_fields=[
            "drive_file_id",
            "drive_web_view_link",
            "drive_filename",
            "duration_ms",
            "bytes_uploaded",
            "status",
            "completed_at",
            "drive_session_uri",
            "error_code",
            "error_message",
            "updated_at",
        ]
    )
    return submission


def _discard_drive_upload(submission: ClipSubmission, session_uri: str) -> None:
    """Kill the issued Drive upload URL; if the file already finished uploading, move it to Trash."""
    if not session_uri:
        return
    try:
        probe = gdrive.probe_resumable_upload_status(session_uri, total_bytes=submission.file_size_bytes)
    except gdrive.GoogleDriveError:
        probe = {}
    if probe.get("state") == "completed" and probe.get("drive_file_id"):
        try:
            conn = _resolve_active_drive_connection(get_or_create_clip_settings(submission.tournament), submission.tournament)
            gdrive.trash_drive_file(conn, probe["drive_file_id"])
        except ClipServiceError:
            logger.warning("Share Clips orphan file left in Drive for session=%s (no usable connection)", submission.session_uuid)
        return
    gdrive.abort_resumable_upload(session_uri)


def cancel_upload_session(submission: ClipSubmission, *, reason: str = "") -> ClipSubmission:
    """Cancel an in-progress upload session and clean up Drive resumable state."""
    if submission.status == ClipSubmission.STATUS_COMPLETED:
        return submission
    session_uri = submission.drive_session_uri
    submission.status = ClipSubmission.STATUS_CANCELLED
    submission.drive_session_uri = ""
    fields = ["status", "drive_session_uri", "updated_at"]
    if reason:
        submission.error_code = reason
        fields += ["error_code"]
    submission.save(update_fields=fields)
    _discard_drive_upload(submission, session_uri)
    return submission


def cancel_active_sessions(tournament: Tournament, *, guest_only: bool = False, anonymous_only: bool = False, reason: str = "access_changed", limit: int = 200) -> int:
    """Revoke in-flight uploads after the organizer disables uploads, revokes a link or tightens access.

    Backend checks alone cannot stop an already-issued Drive upload URL, so each URL is deleted here.
    """
    qs = ClipSubmission.objects.filter(tournament=tournament, status__in=ClipSubmission.ACTIVE_STATUSES)
    if guest_only:
        qs = qs.filter(source=ClipSubmission.SOURCE_GUEST_LINK)
    if anonymous_only:
        qs = qs.filter(submitted_by_user__isnull=True)
    count = 0
    for sub in qs.order_by("created_at")[:limit]:
        cancel_upload_session(sub, reason=reason)
        count += 1
    return count


def reap_expired_sessions(tournament: Tournament | None = None, *, limit: int = 20) -> int:
    """Finalize or discard sessions whose browser vanished (closed tab, lost network, Messenger killed).

    A fully uploaded file with a valid, still-authorized session is verified and kept; anything else is aborted or trashed.
    """
    now = timezone.now()
    qs = ClipSubmission.objects.filter(
        status__in=[*ClipSubmission.ACTIVE_STATUSES, ClipSubmission.STATUS_EXPIRED],
        expires_at__lte=now,
    ).exclude(drive_session_uri="")
    if tournament is not None:
        qs = qs.filter(tournament=tournament)
    handled = 0
    for sub in qs.select_related("tournament").order_by("expires_at")[:limit]:
        uri = sub.drive_session_uri
        sub.drive_session_uri = ""
        sub.status = ClipSubmission.STATUS_EXPIRED
        sub.save(update_fields=["status", "drive_session_uri", "updated_at"])
        try:
            probe = gdrive.probe_resumable_upload_status(uri, total_bytes=sub.file_size_bytes)
        except gdrive.GoogleDriveError:
            continue
        if probe.get("state") == "completed" and probe.get("drive_file_id"):
            try:
                settings_obj = get_or_create_clip_settings(sub.tournament)
                if not settings_obj.enabled:
                    raise ClipServiceError("disabled")
                conn = _resolve_active_drive_connection(settings_obj, sub.tournament)
                verified = gdrive.verify_uploaded_file(
                    conn,
                    file_id=probe["drive_file_id"],
                    expected_size=sub.file_size_bytes,
                    expected_folder_id=sub.drive_folder_id,
                    expected_name=sub.sanitized_filename,
                )
                _mark_completed(sub, verified)
            except (ClipServiceError, gdrive.GoogleDriveError):
                try:
                    conn = _resolve_active_drive_connection(get_or_create_clip_settings(sub.tournament), sub.tournament)
                    gdrive.trash_drive_file(conn, probe["drive_file_id"])
                except ClipServiceError:
                    pass
        else:
            gdrive.abort_resumable_upload(uri)
        handled += 1
    return handled
