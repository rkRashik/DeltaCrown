"""TOC API Views — Media Submissions (Share Clips)."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from django.core.cache import cache
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response

from apps.tournaments.api.toc.base import TOCBaseView
from apps.tournaments.models import Match, Registration
from apps.tournaments.models.group import Group
from apps.tournaments.models.clip import (
    DEFAULT_ALLOWED_VIDEO_EXTENSIONS,
    ClipSubmission,
    GoogleDriveConnection,
    TournamentClipSettings,
)
from apps.tournaments.services import clip_submission_service as clip_svc
from apps.tournaments.services import google_drive_clips as gdrive
from apps.tournaments.services.bracket_view_model import match_codes
from apps.tournaments.services.participant_identity import ParticipantIdentityService
from apps.tournaments.services.youtube_playback import parse_video_id


def _is_organizer(tournament, user) -> bool:
    return bool(user and user.is_authenticated and (user.is_superuser or tournament.organizer_id == user.id))


def _match_label(match, codes) -> str:
    """"P2: Naimul vs Rafi", with the same short names the other screens use."""
    p1, p2 = ParticipantIdentityService.sides(match, {})
    if not p2:
        return p1
    group = str((match.lobby_info or {}).get("group_label") or "")
    if group and not group.lower().startswith("group"):
        group = f"Group {group}"
    place = codes.get(match.id) or group or f"Match {match.match_number}"
    return f"{place}: {p1} vs {p2}"


def _serialize_submission(sub: ClipSubmission) -> dict:
    user = sub.submitted_by_user
    reg = sub.registration
    match = sub.match
    match_label = _match_label(match, {}) if match else ""

    return {
        "session_uuid": str(sub.session_uuid),
        "original_filename": sub.original_filename,
        "sanitized_filename": sub.sanitized_filename,
        "mime_type": sub.mime_type,
        "file_size_bytes": sub.file_size_bytes,
        "bytes_uploaded": sub.bytes_uploaded,
        "upload_mode": sub.upload_mode,
        "status": sub.status,
        "source": sub.source,
        "assignment_status": sub.assignment_status,
        "drive_filename": sub.drive_filename,
        "duration_ms": sub.duration_ms,
        "display_title": sub.display_title or "",
        "youtube_url": f"https://www.youtube.com/watch?v={sub.youtube_video_id}" if sub.youtube_video_id else "",
        "reviewed_at": sub.reviewed_at.isoformat() if sub.reviewed_at else None,
        "kind": sub.kind,
        "is_published": sub.is_published,
        "trim_start_s": sub.trim_start_s,
        "trim_end_s": sub.trim_end_s,
        "reviewed_by": getattr(sub.reviewed_by, "username", "") if sub.reviewed_by_id else "",
        "submitted_by": getattr(user, "username", "") if user else "",
        "registration_id": reg.id if reg else None,
        "match_id": match.id if match else None,
        "match_label": match_label,
        "client_note": sub.client_note,
        "drive_file_id": sub.drive_file_id,
        "drive_web_view_link": sub.drive_web_view_link,
        "error_message": sub.error_message,
        "created_at": sub.created_at.isoformat() if sub.created_at else None,
        "completed_at": sub.completed_at.isoformat() if sub.completed_at else None,
    }


def _suggest_matches(subs, matches) -> dict:
    """Matches the submitter plays in, newest first (max 3). Anonymous guests get none."""
    out: dict = {}
    by_user: dict = {}
    for s in subs:
        if s.match_id or not s.status == ClipSubmission.STATUS_COMPLETED:
            continue
        ids = {s.registration_id} if s.registration_id else set()
        if s.submitted_by_user_id:
            if s.submitted_by_user_id not in by_user:
                by_user[s.submitted_by_user_id] = {s.submitted_by_user_id, *clip_svc._user_team_ids(s.submitted_by_user)}
            ids |= by_user[s.submitted_by_user_id]
        if ids:
            hits = [m["id"] for m in matches if m["p1"] in ids or m["p2"] in ids]
            if hits:
                out[s.id] = hits[:3]
    return out


def _build_dashboard_payload(request, tournament, clip_settings: TournamentClipSettings) -> dict:
    if cache.add(f"toc:clip-cleanup:{tournament.pk}", True, timeout=60):
        clip_svc.expire_stale_sessions(tournament)
        clip_svc.reap_expired_sessions(tournament, limit=3)
    quota = clip_svc.compute_quota_usage(tournament, clip_settings)

    conn = clip_settings.drive_connection or GoogleDriveConnection.objects.filter(
        user=tournament.organizer, is_active=True
    ).first()
    is_org = _is_organizer(tournament, request.user)

    guest_url = ""
    if clip_settings.has_active_guest_link:
        guest_url = request.build_absolute_uri(
            reverse("share_clips_guest", kwargs={"token": clip_settings.guest_link_token})
        )

    qs = ClipSubmission.objects.filter(tournament=tournament).select_related("submitted_by_user", "match", "registration", "reviewed_by")
    status_filter = str(request.GET.get("status") or "").strip().lower()
    assign_filter = str(request.GET.get("assignment") or "").strip().lower()
    q = str(request.GET.get("q") or "").strip()[:255]

    needs_review = Q(status=ClipSubmission.STATUS_COMPLETED, reviewed_at__isnull=True)
    ready = Q(status=ClipSubmission.STATUS_COMPLETED, reviewed_at__isnull=False, is_published=False)
    counts = qs.aggregate(
        total=Count("pk"), completed=Count("pk", filter=Q(status="completed")),
        unassigned=Count("pk", filter=Q(status="completed", assignment_status="unassigned")),
        active=Count("pk", filter=Q(status__in=ClipSubmission.ACTIVE_STATUSES)),
        failed=Count("pk", filter=Q(status__in=["failed", "expired", "cancelled"])),
        needs_review=Count("pk", filter=needs_review),
        reviewed=Count("pk", filter=Q(reviewed_at__isnull=False)),
        published=Count("pk", filter=Q(is_published=True)),
        ready=Count("pk", filter=ready),
    )
    counts["problems"] = counts["failed"]
    counts["kinds"] = dict(qs.values_list("kind").annotate(n=Count("pk")).order_by())
    queue = request.GET.get("queue")
    queues = {"needs_review": needs_review, "ready": ready, "reviewed": Q(reviewed_at__isnull=False),
              "published": Q(is_published=True), "problems": Q(status__in=["failed", "expired", "cancelled"])}
    if queue in queues:
        qs = qs.filter(queues[queue])
    for field, value in (("kind", request.GET.get("kind")), ("status", status_filter),
                         ("assignment_status", assign_filter), ("source", request.GET.get("source"))):
        if value and value != "all":
            qs = qs.filter(**{field: value})
    match_filter = request.GET.get("match", "")
    if match_filter == "none":
        qs = qs.filter(match__isnull=True)
    elif match_filter.isdecimal() and len(match_filter) <= 18:
        qs = qs.filter(match_id=int(match_filter))
    groups = Group.objects.filter(tournament=tournament, is_deleted=False).order_by("display_order", "pk")
    group_filter = request.GET.get("group", "")
    if group_filter.isdecimal() and len(group_filter) <= 18:
        group_id = int(group_filter)
        if groups.filter(pk=group_id).exists():
            qs = qs.filter(match__is_deleted=False, match__bracket__isnull=True).filter(
                Q(match__lobby_info__group_id=group_id) | Q(match__lobby_info__group_id=str(group_id))
            )
        else:
            qs = qs.none()
    if q:
        qs = qs.filter(Q(display_title__icontains=q) | Q(original_filename__icontains=q)
                       | Q(drive_filename__icontains=q) | Q(client_note__icontains=q) | Q(submitted_by_user__username__icontains=q))
    order = {"oldest": "created_at", "reviewed": F("reviewed_at").desc(nulls_last=True)}.get(request.GET.get("sort"), "-created_at")
    page = Paginator(qs.order_by(order, "pk"), 24).get_page(request.GET.get("page", 1))
    filtered = list(page.object_list)

    # A video is of a match that was played, so those come first, the newest on top.
    event_matches = list(Match.objects.filter(tournament=tournament, is_deleted=False).order_by(
        F("scheduled_time").desc(nulls_last=True), "-round_number", "-match_number")[:500])
    event_matches.sort(key=lambda m: m.state in (Match.SCHEDULED, Match.CHECK_IN, Match.READY))
    codes = match_codes(tournament) if any(m.bracket_id for m in event_matches) else {}
    matches = [
        {
            "id": m.id,
            "label": _match_label(m, codes),
            "state": m.state,
            "p1": m.participant1_id,
            "p2": m.participant2_id,
        }
        for m in event_matches
    ]
    suggestions = _suggest_matches(filtered[:100], matches)
    for m in matches:
        m.pop("p1"), m.pop("p2")

    participants = [
        {
            "id": r.id,
            "label": getattr(r.user, "username", "") or f"Reg #{r.id}",
        }
        for r in Registration.objects.filter(tournament=tournament, is_deleted=False)
        .select_related("user")
        .order_by("id")[:200]
    ]

    return {
        "settings": {
            "enabled": bool(clip_settings.enabled),
            "access_policy": clip_settings.access_policy or TournamentClipSettings.ACCESS_ANYONE_WITH_LINK,
            "drive_folder_id": clip_settings.drive_folder_id or "",
            "drive_folder_name": clip_settings.drive_folder_name,
            "max_file_size_mb": clip_settings.max_file_size_mb,
            "max_files_per_session": clip_settings.max_files_per_session,
            "max_submissions_per_hour": clip_settings.max_submissions_per_hour,
            "tournament_quota_gb": clip_settings.tournament_quota_gb,
            "allowed_extensions": clip_settings.effective_extensions,
            "publication_notice": clip_settings.effective_publication_notice,
        },
        "drive_connection": {
            "connected": bool(conn and conn.is_usable),
            "google_email": conn.google_email if conn and conn.is_usable else "",
            "scopes": conn.scopes if conn and conn.is_usable else "",
            "last_error": conn.last_error if conn else "",
            "can_authorize_oauth": is_org,
            "oauth_start_url": reverse("toc:clips_oauth_start", kwargs={"slug": tournament.slug}) if is_org else "",
        },
        "guest_link": {
            "active": clip_settings.has_active_guest_link,
            "url": guest_url,
            "created_at": clip_settings.guest_link_created_at.isoformat() if clip_settings.guest_link_created_at else None,
        },
        "ready": clip_svc.drive_ready(clip_settings, tournament),
        "quota": quota,
        "stats": counts,
        "page": page.number,
        "pages": page.paginator.num_pages,
        "page_size": page.paginator.per_page,
        "total": page.paginator.count,
        "formats": DEFAULT_ALLOWED_VIDEO_EXTENSIONS,
        "submissions": [
            {**_serialize_submission(s), "suggested_match_ids": suggestions.get(s.id, [])}
            for s in filtered[:100]
        ],
        "matches": matches,
        "groups": list(groups.values("id", "name")),
        "participants": participants,
    }


class TOCClipsDashboardView(TOCBaseView):
    """GET /api/toc/<slug>/clips/ — full Media Submissions dashboard."""

    def get(self, request, slug):
        clip_settings = clip_svc.get_or_create_clip_settings(self.tournament)
        return Response(_build_dashboard_payload(request, self.tournament, clip_settings))


class TOCClipsSettingsUpdateView(TOCBaseView):
    """POST/PUT /api/toc/<slug>/clips/settings/ — update Media Submissions configuration."""

    required_capabilities = ("edit_settings",)

    def post(self, request, slug):
        return self._save(request)

    def put(self, request, slug):
        return self._save(request)

    def _save(self, request):
        clip_settings = clip_svc.get_or_create_clip_settings(self.tournament)
        data = request.data or {}
        was_enabled = bool(clip_settings.enabled)
        old_policy = clip_settings.access_policy

        if "enabled" in data:
            clip_settings.enabled = bool(data.get("enabled"))

        if "access_policy" in data:
            policy = str(data.get("access_policy") or "").strip().lower()
            valid_policies = {
                TournamentClipSettings.ACCESS_ANYONE_WITH_LINK,
                TournamentClipSettings.ACCESS_MEMBERS_ONLY,
            }
            if policy not in valid_policies:
                return Response(
                    {"error": "Invalid upload access policy.", "code": "invalid_access_policy"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            clip_settings.access_policy = policy

        if "drive_folder_id" in data:
            raw_folder = str(data.get("drive_folder_id") or "").strip()
            try:
                parsed_id = gdrive.parse_drive_folder_id(raw_folder) if raw_folder else ""
            except gdrive.GoogleDriveError as exc:
                return Response({"error": str(exc), "code": exc.code}, status=status.HTTP_400_BAD_REQUEST)
            if parsed_id != clip_settings.drive_folder_id:
                clip_settings.drive_folder_name = ""
            clip_settings.drive_folder_id = parsed_id

        int_limits = {
            "max_file_size_mb": (10, 5120),
            "max_files_per_session": (1, 50),
            "max_submissions_per_hour": (1, 500),
            "tournament_quota_gb": (1, 2000),
        }
        for field, (low, high) in int_limits.items():
            if field in data:
                try:
                    val = int(data.get(field))
                except (TypeError, ValueError):
                    return Response({"error": f"Invalid numeric value for {field}."}, status=status.HTTP_400_BAD_REQUEST)
                if val < low or val > high:
                    return Response(
                        {"error": f"{field} must be between {low} and {high}."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                setattr(clip_settings, field, val)

        if "allowed_extensions" in data:
            raw_exts = data.get("allowed_extensions")
            if isinstance(raw_exts, str):
                raw_exts = [x.strip() for x in raw_exts.split(",") if x.strip()]
            if isinstance(raw_exts, list):
                valid_set = set(DEFAULT_ALLOWED_VIDEO_EXTENSIONS)
                cleaned = [str(x).strip().lower().lstrip(".") for x in raw_exts if str(x).strip().lower().lstrip(".") in valid_set]
                if not cleaned:
                    return Response(
                        {"error": "Select at least one supported video extension."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                clip_settings.allowed_extensions = sorted(set(cleaned))

        if "publication_notice" in data:
            clip_settings.publication_notice = str(data.get("publication_notice") or "").strip()[:1000]

        if clip_settings.enabled and not clip_svc.drive_ready(clip_settings, self.tournament):
            return Response(
                {"error": "Connect Google Drive and create or verify a folder before turning uploads on.", "code": "drive_not_ready"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        clip_settings.updated_by = request.user
        clip_settings.save()
        # Already-issued Drive upload URLs outlive backend checks, so close in-flight sessions explicitly.
        if was_enabled and not clip_settings.enabled:
            clip_svc.cancel_active_sessions(self.tournament, reason="uploads_disabled")
        elif old_policy != clip_settings.access_policy and clip_settings.access_policy == TournamentClipSettings.ACCESS_MEMBERS_ONLY:
            clip_svc.cancel_active_sessions(self.tournament, anonymous_only=True, reason="access_tightened")
        return Response(_build_dashboard_payload(request, self.tournament, clip_settings))


class TOCClipsFolderActionView(TOCBaseView):
    """POST /api/toc/<slug>/clips/folder/ — verify folder access or create a dedicated Drive folder."""

    required_capabilities = ("edit_settings",)

    def post(self, request, slug):
        clip_settings = clip_svc.get_or_create_clip_settings(self.tournament)
        conn = clip_settings.drive_connection or GoogleDriveConnection.objects.filter(
            user=self.tournament.organizer, is_active=True
        ).first()
        if not conn or not conn.is_usable:
            return Response(
                {"error": "Connect Google Drive as the tournament organizer first."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        action = str((request.data or {}).get("action") or "verify").strip().lower()
        try:
            if action == "create":
                folder_name = str((request.data or {}).get("folder_name") or f"{self.tournament.name} Clips").strip()
                parent_id = str((request.data or {}).get("parent_folder_id") or "").strip()
                created = gdrive.create_drive_folder(conn, name=folder_name, parent_folder_id=parent_id)
                clip_settings.drive_folder_id = created["id"]
                clip_settings.drive_folder_name = created["name"]
                clip_settings.updated_by = request.user
                clip_settings.save(update_fields=["drive_folder_id", "drive_folder_name", "updated_by", "updated_at"])
                return Response({"ok": True, "folder": created, **_build_dashboard_payload(request, self.tournament, clip_settings)})

            raw_folder = str((request.data or {}).get("drive_folder_id") or clip_settings.drive_folder_id or "")
            verified = gdrive.verify_folder_access(conn, raw_folder)
            clip_settings.drive_folder_id = verified["id"]
            clip_settings.drive_folder_name = verified["name"]
            clip_settings.updated_by = request.user
            clip_settings.save(update_fields=["drive_folder_id", "drive_folder_name", "updated_by", "updated_at"])
            return Response({"ok": True, "folder": verified, **_build_dashboard_payload(request, self.tournament, clip_settings)})
        except gdrive.GoogleDriveError as exc:
            return Response({"error": str(exc), "code": exc.code}, status=exc.status_code)


class TOCClipsGuestLinkView(TOCBaseView):
    """POST/DELETE /api/toc/<slug>/clips/guest-link/ — generate or revoke Messenger guest upload link."""

    required_capabilities = ("edit_settings",)

    def post(self, request, slug):
        clip_settings = clip_svc.get_or_create_clip_settings(self.tournament)
        if clip_settings.has_active_guest_link:
            clip_svc.cancel_active_sessions(self.tournament, guest_only=True, reason="link_regenerated")
        clip_settings.generate_guest_token()
        clip_settings.updated_by = request.user
        clip_settings.save(
            update_fields=["guest_link_token", "guest_link_created_at", "guest_link_revoked_at", "updated_by", "updated_at"]
        )
        return Response(_build_dashboard_payload(request, self.tournament, clip_settings))

    def delete(self, request, slug):
        clip_settings = clip_svc.get_or_create_clip_settings(self.tournament)
        clip_svc.cancel_active_sessions(self.tournament, guest_only=True, reason="link_revoked")
        clip_settings.revoke_guest_token()
        clip_settings.updated_by = request.user
        clip_settings.save(update_fields=["guest_link_token", "guest_link_revoked_at", "updated_by", "updated_at"])
        return Response(_build_dashboard_payload(request, self.tournament, clip_settings))


class TOCClipsDisconnectDriveView(TOCBaseView):
    """POST /api/toc/<slug>/clips/oauth/disconnect/ — organizer-only Google Drive disconnect."""

    def post(self, request, slug):
        if not _is_organizer(self.tournament, request.user):
            return Response(
                {"error": "Only the tournament organizer can disconnect Google Drive credentials."},
                status=status.HTTP_403_FORBIDDEN,
            )
        clip_settings = clip_svc.get_or_create_clip_settings(self.tournament)
        conn = clip_settings.drive_connection or GoogleDriveConnection.objects.filter(
            user=self.tournament.organizer
        ).first()
        clip_svc.cancel_active_sessions(self.tournament, reason="drive_disconnected")
        if conn:
            gdrive.revoke_connection(conn)
        if clip_settings.drive_connection_id:
            clip_settings.drive_connection = None
            clip_settings.save(update_fields=["drive_connection", "updated_at"])
        return Response(_build_dashboard_payload(request, self.tournament, clip_settings))


def _refresh_clip_metadata(clip, now, connection):
    eligible = Q(metadata_requested_at__isnull=True) | Q(metadata_requested_at__lt=now - timedelta(minutes=5))
    if not ClipSubmission.objects.filter(eligible, pk=clip.pk).update(metadata_requested_at=now):
        return {"error": "Metadata was checked recently. Try again in five minutes."}, 429
    try:
        meta = gdrive.verify_uploaded_file(
            connection, file_id=clip.drive_file_id, expected_size=clip.file_size_bytes,
            expected_folder_id=clip.drive_folder_id, timeout=3,
        )
    except gdrive.GoogleDriveError:
        return {"error": "Drive metadata is unavailable. Cached details were kept."}, 502
    clip.drive_filename = meta["name"][:255]
    clip.duration_ms = meta.get("duration_ms")
    clip.save(update_fields=["drive_filename", "duration_ms"])
    return {"drive_filename": clip.drive_filename, "duration_ms": clip.duration_ms}, 200


class TOCClipMetadataView(TOCBaseView):
    required_capabilities = ("edit_settings", "manage_media")

    def post(self, request, slug, session_uuid):
        clip = get_object_or_404(ClipSubmission, tournament=self.tournament, session_uuid=session_uuid,
                                 status=ClipSubmission.STATUS_COMPLETED)
        if not clip.drive_file_id:
            return Response({"error": "No Drive file is linked."}, status=400)
        settings_obj = clip_svc.get_or_create_clip_settings(self.tournament)
        try:
            connection = clip_svc._resolve_active_drive_connection(settings_obj, self.tournament)
        except clip_svc.ClipServiceError as exc:
            return Response({"error": str(exc)}, status=502)
        payload, code = _refresh_clip_metadata(clip, timezone.now(), connection)
        return Response(payload, status=code)


class TOCClipBulkMetadataView(TOCBaseView):
    required_capabilities = ("edit_settings", "manage_media")

    def post(self, request, slug):
        raw_ids = request.data.get("clips") if isinstance(request.data, dict) else None
        if not isinstance(raw_ids, list) or not 1 <= len(raw_ids) <= 24:
            return Response({"error": "Choose between 1 and 24 library videos."}, status=400)
        try:
            ids = list(dict.fromkeys(UUID(value) for value in raw_ids if isinstance(value, str)))
            if not ids or any(not isinstance(value, str) for value in raw_ids):
                raise ValueError
        except ValueError:
            return Response({"error": "Invalid library selection."}, status=400)
        now = timezone.now()
        eligible = Q(metadata_requested_at__isnull=True) | Q(metadata_requested_at__lt=now - timedelta(minutes=5))
        candidates = list(ClipSubmission.objects.filter(
            eligible, tournament=self.tournament, session_uuid__in=ids, status=ClipSubmission.STATUS_COMPLETED,
        ).exclude(drive_file_id="").order_by(F("metadata_requested_at").asc(nulls_first=True), "pk")[:4])
        if not candidates:
            return Response({"refreshed": 0, "failed": 0, "more": False})
        if not cache.add(f"toc:clip-bulk-metadata:{self.tournament.pk}", True, 60):
            return Response({"error": "A bulk refresh ran recently. Try again in one minute."}, status=429)
        try:
            settings_obj = clip_svc.get_or_create_clip_settings(self.tournament)
            connection = clip_svc._resolve_active_drive_connection(settings_obj, self.tournament)
        except clip_svc.ClipServiceError as exc:
            return Response({"error": str(exc)}, status=502)
        refreshed = failed = 0
        for clip in candidates[:3]:
            _, code = _refresh_clip_metadata(clip, now, connection)
            refreshed += code == 200
            failed += code == 502
        return Response({"refreshed": refreshed, "failed": failed, "more": len(candidates) > 3})


class TOCClipsSubmissionAssignView(TOCBaseView):
    """POST /api/toc/<slug>/clips/submissions/<uuid>/assign/ — review or assign unassigned guest clips."""

    required_capabilities = ("edit_settings", "manage_media")

    @transaction.atomic
    def post(self, request, slug, session_uuid):
        submission = get_object_or_404(ClipSubmission.objects.select_for_update(), tournament=self.tournament, session_uuid=session_uuid)
        data = request.data
        if not isinstance(data, dict):
            return Response({"error": "Provide a JSON object."}, status=400)

        if "display_title" in data:
            title = data["display_title"]
            if not isinstance(title, str) or len(title.strip()) > 255:
                return Response({"error": "Enter a title of up to 255 characters."}, status=400)
            submission.display_title = title.strip() or None
        if data.get("confirm_review") is True:
            if submission.status != ClipSubmission.STATUS_COMPLETED:
                return Response({"error": "Only completed videos can be reviewed."}, status=400)
            submission.reviewed_at = timezone.now()
            submission.reviewed_by = request.user
        if "match_id" in data:
            if submission.match_id and str(data["match_id"]) != str(submission.match_id):
                if submission.is_published:
                    return Response({"error": "Unpublish the video before changing its match."}, status=409)
                if data.get("confirmed_previous_match") != submission.match_id:
                    return Response({"error": "Confirm changing the current match assignment."}, status=409)
            raw_match = data.get("match_id")
            if raw_match in (None, "", 0, "0"):
                submission.match = None
            else:
                try:
                    match_obj = Match.objects.get(
                        pk=int(raw_match), tournament=self.tournament, is_deleted=False
                    )
                except (Match.DoesNotExist, TypeError, ValueError):
                    return Response({"error": "Match not found in this tournament."}, status=status.HTTP_404_NOT_FOUND)
                submission.match = match_obj

        if "registration_id" in data:
            raw_reg = data.get("registration_id")
            if raw_reg in (None, "", 0, "0"):
                submission.registration = None
            else:
                try:
                    reg_obj = Registration.objects.get(
                        pk=int(raw_reg), tournament=self.tournament, is_deleted=False
                    )
                except (Registration.DoesNotExist, TypeError, ValueError):
                    return Response({"error": "Registration not found."}, status=status.HTTP_404_NOT_FOUND)
                submission.registration = reg_obj

        for key in ("trim_start_s", "trim_end_s"):
            if key in data:
                value = data[key]
                if value in (None, ""):
                    setattr(submission, key, None)
                elif isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 86400:
                    setattr(submission, key, value)
                else:
                    return Response({"error": "Enter trim times as whole seconds."}, status=400)
        start, end = submission.trim_start_s or 0, submission.trim_end_s
        if end is not None and end <= start:
            return Response({"error": "The end must come after the start."}, status=400)
        if submission.duration_ms and (start * 1000 >= submission.duration_ms or (end and end * 1000 > submission.duration_ms + 999)):
            return Response({"error": "Trim times must be inside the video length."}, status=400)

        if str(data.get("kind") or "") in {k for k, _ in ClipSubmission.KIND_CHOICES}:
            submission.kind = data["kind"]

        if "published" in data:
            if any(key in data for key in ("confirm_review", "match_id", "registration_id", "display_title", "kind", "youtube_url", "trim_start_s", "trim_end_s")):
                return Response({"error": "Change publication separately from editing or review."}, status=400)
            want = data["published"]
            if not isinstance(want, bool):
                return Response({"error": "Invalid publication choice."}, status=400)
            if want != submission.is_published:
                if want and (not submission.match_id or submission.status != ClipSubmission.STATUS_COMPLETED or not submission.drive_file_id):
                    return Response({"error": "Only finished uploads can be shown publicly."}, status=status.HTTP_400_BAD_REQUEST)
                submission.is_published = want

        if "youtube_url" in data:
            url = data["youtube_url"]
            try:
                youtube_id = None if isinstance(url, str) and not url.strip() else parse_video_id(url)
            except ValueError as exc:
                return Response({"error": str(exc)}, status=400)
            if youtube_id != submission.youtube_video_id:
                if submission.is_published:
                    return Response({"error": "Unpublish the video before changing its public playback source."}, status=409)
                if youtube_id and (not submission.reviewed_at or submission.status != ClipSubmission.STATUS_COMPLETED):
                    return Response({"error": "Confirm review before attaching a YouTube video."}, status=400)
                submission.youtube_video_id = youtube_id

        requested_status = str(data.get("assignment_status") or "").strip().lower()
        if requested_status in {
            ClipSubmission.ASSIGNMENT_ASSIGNED,
            ClipSubmission.ASSIGNMENT_UNASSIGNED,
            ClipSubmission.ASSIGNMENT_REVIEWED,
        }:
            submission.assignment_status = requested_status
        elif "match_id" in data or "registration_id" in data:
            submission.assignment_status = (
                ClipSubmission.ASSIGNMENT_ASSIGNED
                if submission.match_id or submission.registration_id
                else ClipSubmission.ASSIGNMENT_REVIEWED
            )

        submission.save(update_fields=["display_title", "reviewed_at", "reviewed_by", "match", "registration", "kind", "is_published", "assignment_status", "youtube_video_id", "trim_start_s", "trim_end_s", "updated_at"])
        return Response({"ok": True, "submission": _serialize_submission(submission)})


class TOCClipsSubmissionDeleteView(TOCBaseView):
    """DELETE /api/toc/<slug>/clips/submissions/<uuid>/ — remove submission from TOC list."""

    required_capabilities = ("edit_settings", "manage_media")

    def delete(self, request, slug, session_uuid):
        submission = get_object_or_404(ClipSubmission, tournament=self.tournament, session_uuid=session_uuid)
        if submission.status in ClipSubmission.ACTIVE_STATUSES:
            clip_svc.cancel_upload_session(submission)
        submission.delete()
        return Response({"ok": True})
