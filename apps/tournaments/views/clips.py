"""Player, Guest, and Organizer OAuth views for Share Clips."""

from __future__ import annotations

import json
import logging
import re
import secrets
from urllib.parse import urlencode

import requests
from asgiref.sync import sync_to_async
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core import signing
from django.core.handlers.asgi import ASGIRequest
from django.http import Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie

from apps.tournaments.models import Tournament
from apps.tournaments.models.clip import ClipSubmission, GoogleDriveConnection, TournamentClipSettings
from apps.tournaments.services.staff_permission_checker import StaffPermissionChecker
from apps.tournaments.services import clip_submission_service as clip_svc
from apps.tournaments.services import google_drive_clips as gdrive

logger = logging.getLogger("tournaments.share_clips")

OAUTH_STATE_SALT = "ownlobby.clips.drive.oauth.v1"
OAUTH_SESSION_NONCE_KEY = "clips_drive_oauth_nonce"
IN_APP_UA_RE = re.compile(r"FBAN|FBAV|FB_IAB|FBIOS|FB4A|Messenger|Instagram|MicroMessenger|Line/", re.I)
_CONTENT_RANGE_RE = re.compile(r"^bytes\s+(\d+)-(\d+)/(\d+)$", re.IGNORECASE)


def _is_organizer_or_superuser(tournament: Tournament, user) -> bool:
    if not user or not getattr(user, "is_authenticated", False):
        return False
    return bool(user.is_superuser or tournament.organizer_id == user.id)


def _in_app_browser(request) -> bool:
    return bool(IN_APP_UA_RE.search(request.META.get("HTTP_USER_AGENT", "")))


def _hero_image_url(request, tournament: Tournament) -> str:
    from apps.common.game_poster_preview import fast_game_card, static_poster

    raw = ""
    if tournament.banner_image:
        try:
            raw = tournament.banner_image.url
        except Exception:
            raw = ""
    if not raw and tournament.game:
        raw = fast_game_card(tournament.game) or static_poster(getattr(tournament.game, "slug", "")) or ""
    if raw and not raw.startswith(("http://", "https://")):
        return request.build_absolute_uri(raw)
    return raw or request.build_absolute_uri("/static/ownlobby/social/og-preview-1200x630.png")


def build_clips_client_config(
    *,
    tournament: Tournament,
    clip_settings: TournamentClipSettings,
    source: str,
    guest_token: str = "",
    match_id: int | None = None,
    matches: list[dict] | None = None,
) -> dict:
    """Build non-sensitive client uploader configuration for Hub, Match Room, and Messenger page."""
    return {
        "tournamentSlug": tournament.slug,
        "tournamentName": tournament.name,
        "source": source,
        "guestToken": guest_token,
        "matchId": match_id,
        "matches": matches or [],
        "enabled": bool(clip_settings.enabled),
        "accessPolicy": clip_settings.access_policy,
        "sessionInitUrl": reverse("tournaments:clip_session_init"),
        "maxFileSizeMb": int(clip_settings.max_file_size_mb),
        "maxFilesPerSession": int(clip_settings.max_files_per_session),
        "allowedExtensions": clip_settings.effective_extensions,
        "publicationNotice": clip_settings.effective_publication_notice,
    }


def _authorize_session_request(request, submission: ClipSubmission) -> bool:
    token = str(request.headers.get("X-Clip-Session-Token") or "").strip()
    if token and clip_svc.verify_session_token(submission, token):
        return True
    if (
        request.user
        and request.user.is_authenticated
        and submission.submitted_by_user_id
        and submission.submitted_by_user_id == request.user.id
    ):
        return True
    return False


class OrganizerDriveOAuthStartView(LoginRequiredMixin, View):
    """Redirect tournament organizer to Google OAuth with minimum Drive permissions."""

    def get(self, request, slug):
        tournament = get_object_or_404(Tournament, slug=slug)
        if not _is_organizer_or_superuser(tournament, request.user):
            raise Http404("Not authorized")

        nonce = secrets.token_urlsafe(16)
        request.session[OAUTH_SESSION_NONCE_KEY] = nonce
        state = signing.dumps(
            {"uid": request.user.id, "slug": tournament.slug, "nonce": nonce},
            salt=OAUTH_STATE_SALT,
        )
        redirect_uri = request.build_absolute_uri(reverse("tournaments:clip_drive_oauth_callback"))
        try:
            auth_url = gdrive.build_organizer_oauth_url(redirect_uri=redirect_uri, state=state)
        except gdrive.GoogleDriveError as exc:
            messages.error(request, str(exc))
            return redirect(reverse("toc:hub", kwargs={"slug": tournament.slug}) + "#clips")
        return redirect(auth_url)


class OrganizerDriveOAuthCallbackView(LoginRequiredMixin, View):
    """Handle Google OAuth callback and persist encrypted organizer Drive tokens."""

    def get(self, request):
        error = request.GET.get("error", "").strip()
        state_raw = request.GET.get("state", "").strip()
        code = request.GET.get("code", "").strip()

        slug = ""
        try:
            state_data = signing.loads(state_raw, salt=OAUTH_STATE_SALT, max_age=900)
            slug = str(state_data.get("slug") or "")
            expected_nonce = request.session.pop(OAUTH_SESSION_NONCE_KEY, None)
            if (
                not isinstance(state_data, dict)
                or int(state_data.get("uid") or 0) != request.user.id
                or not expected_nonce
                or state_data.get("nonce") != expected_nonce
            ):
                raise ValueError("OAuth state mismatch")
        except Exception:
            messages.error(request, "Google Drive authorization state expired or did not match. Please try again.")
            if slug:
                return redirect(reverse("toc:hub", kwargs={"slug": slug}) + "#clips")
            return redirect("tournaments:list")

        toc_clips_url = reverse("toc:hub", kwargs={"slug": slug}) + "#clips"
        tournament = get_object_or_404(Tournament, slug=slug)
        if not _is_organizer_or_superuser(tournament, request.user):
            raise Http404("Not authorized")

        if error or not code:
            messages.warning(request, "Google Drive authorization was cancelled.")
            return redirect(toc_clips_url)

        redirect_uri = request.build_absolute_uri(reverse("tournaments:clip_drive_oauth_callback"))
        try:
            tokens = gdrive.exchange_code_for_tokens(code=code, redirect_uri=redirect_uri)
        except gdrive.GoogleDriveError as exc:
            messages.error(request, str(exc))
            return redirect(toc_clips_url)

        conn, _ = GoogleDriveConnection.objects.get_or_create(user=request.user)
        conn.google_sub = tokens.get("google_sub", "") or conn.google_sub
        conn.google_email = tokens.get("google_email", "") or conn.google_email
        conn.access_token = tokens["access_token"]
        if tokens.get("refresh_token"):
            conn.refresh_token = tokens["refresh_token"]
        conn.token_type = tokens.get("token_type", "Bearer")
        conn.scopes = tokens.get("scopes", "")
        conn.expires_at = tokens.get("expires_at")
        conn.is_active = True
        conn.last_error = ""
        conn.save()

        clip_settings = clip_svc.get_or_create_clip_settings(tournament)
        clip_settings.drive_connection = conn
        clip_settings.updated_by = request.user
        clip_settings.save(update_fields=["drive_connection", "updated_by", "updated_at"])

        messages.success(
            request,
            f"Google Drive connected ({conn.google_email or request.user.username}) for Share Clips.",
        )
        return redirect(toc_clips_url)


class MatchClipStreamView(View):
    """Serve published Drive video bytes without exposing the private source."""

    def _submission(self, slug, match_id, session_uuid):
        return get_object_or_404(
            ClipSubmission.public_match_videos(slug=slug, match_id=match_id)
            .filter(youtube_video_id__isnull=True).select_related("tournament"),
            session_uuid=session_uuid,
        )

    @staticmethod
    def _headers(response):
        response["Accept-Ranges"] = "bytes"
        response["Content-Disposition"] = "inline"
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        return response

    def head(self, request, slug, match_id, session_uuid):
        sub = self._submission(slug, match_id, session_uuid)
        response = HttpResponse(content_type=_video_type(sub.mime_type) or "video/mp4")
        response["Content-Length"] = str(sub.file_size_bytes)
        return self._headers(response)

    def get(self, request, slug, match_id, session_uuid):
        sub = self._submission(slug, match_id, session_uuid)
        range_header = request.headers.get("Range", "")
        if range_header and not re.fullmatch(r"bytes=(?:[0-9]{1,19}-[0-9]{0,19}|-[0-9]{1,19})", range_header, re.I):
            response = HttpResponse(status=416)
            response["Content-Range"] = f"bytes */{sub.file_size_bytes}"
            return self._headers(response)
        try:
            clip_settings = TournamentClipSettings.objects.select_related("drive_connection").filter(tournament=sub.tournament).first()
            conn = clip_svc._resolve_active_drive_connection(clip_settings, sub.tournament)
            upstream = gdrive.open_media_stream(conn, sub.drive_file_id, range_header)
        except (gdrive.GoogleDriveError, clip_svc.ClipServiceError) as exc:
            logger.warning("Public clip provider unavailable: %s (%s)", exc.code, exc.status_code)
            status_code = 404 if exc.status_code == 404 else 503 if exc.status_code == 503 else 502
            return self._headers(HttpResponse(status=status_code))

        if upstream.status_code == 416:
            response = HttpResponse(status=416)
            content_range = upstream.headers.get("Content-Range", "")
            response["Content-Range"] = (
                content_range if re.fullmatch(r"bytes \*/[0-9]+", content_range, re.I)
                else f"bytes */{sub.file_size_bytes}"
            )
            upstream.close()
            return self._headers(response)

        content_range = upstream.headers.get("Content-Range", "")
        if (range_header and upstream.status_code != 206) or (
            upstream.status_code == 206 and not _CONTENT_RANGE_RE.fullmatch(content_range)
        ):
            upstream.close()
            logger.warning("Public clip provider returned an invalid partial response")
            return self._headers(HttpResponse(status=502))

        upstream_type = upstream.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        content_type = _video_type(upstream_type)
        if not content_type and upstream_type in clip_svc.ALLOWED_FALLBACK_MIMES:
            content_type = _video_type(sub.mime_type) or "video/mp4"
        if not content_type or upstream.headers.get("Content-Encoding", "identity").lower() != "identity":
            upstream.close()
            logger.warning("Public clip provider returned an unsupported video response")
            return self._headers(HttpResponse(status=502))

        chunks = upstream.iter_content(chunk_size=256 * 1024)
        response = StreamingHttpResponse(
            _asgi_video_chunks(chunks, upstream.close) if isinstance(request, ASGIRequest) else chunks,
            status=upstream.status_code, content_type=content_type,
        )
        for header in ("Content-Length", "Content-Range"):
            if upstream.headers.get(header):
                response[header] = upstream.headers[header]
        response._resource_closers.append(upstream.close)
        return self._headers(response)


def _video_type(value):
    return value if re.fullmatch(r"video/[a-z0-9.+-]+", value, re.I) else None


async def _asgi_video_chunks(chunks, close_upstream):
    # Django buffers synchronous iterators in ASGI mode. Pull one chunk at a
    # time on a worker thread and let ASGI apply downstream backpressure.
    read_chunk = sync_to_async(next, thread_sensitive=False)
    while True:
        try:
            chunk = await read_chunk(chunks, None)
        except requests.RequestException:
            await sync_to_async(close_upstream, thread_sensitive=False)()
            logger.warning("Public clip provider interrupted a video stream")
            raise OSError("Video stream interrupted") from None
        if chunk is None:
            break
        yield chunk


@method_decorator(ensure_csrf_cookie, name="dispatch")
@method_decorator(never_cache, name="dispatch")
class StandaloneClipUploadView(View):
    """Tournament-specific standalone Messenger upload link (/clips/<token>/).

    GET is strictly read-only so link-preview crawlers never mutate state.
    Guests upload with zero login, Google authorization, or mandatory fields.
    """

    template_name = "tournaments/clips/standalone.html"

    def get(self, request, token):
        token_clean = str(token or "").strip()
        clip_settings = (
            TournamentClipSettings.objects.select_related("tournament", "tournament__game")
            .filter(guest_link_token=token_clean, guest_link_revoked_at__isnull=True)
            .first()
        )
        if not clip_settings:
            return render(
                request,
                self.template_name,
                {
                    "dead": True,
                    "in_app": _in_app_browser(request),
                },
                status=404,
            )

        tournament = clip_settings.tournament
        self_url = request.build_absolute_uri(reverse("share_clips_guest", kwargs={"token": token_clean}))
        drive_ready = clip_svc.drive_ready(clip_settings, tournament)

        members_only = clip_settings.access_policy == TournamentClipSettings.ACCESS_MEMBERS_ONLY
        is_member = False
        if request.user.is_authenticated:
            reg, _ = clip_svc.resolve_player_association(tournament, request.user)
            is_member = bool(reg)

        access_allowed = (not members_only) or is_member
        config = build_clips_client_config(
            tournament=tournament,
            clip_settings=clip_settings,
            source=ClipSubmission.SOURCE_GUEST_LINK,
            guest_token=token_clean,
        )
        config["enabled"] = bool(clip_settings.enabled and drive_ready and access_allowed)
        login_url = reverse("account:login") + "?" + urlencode({"next": request.get_full_path()})

        return render(
            request,
            self.template_name,
            {
                "dead": False,
                "tournament": tournament,
                "clip_settings": clip_settings,
                "drive_ready": drive_ready,
                "members_only": members_only,
                "is_member": is_member,
                "access_allowed": access_allowed,
                "login_url": login_url,
                "in_app": _in_app_browser(request),
                "self_url": self_url,
                "og_image": _hero_image_url(request, tournament),
                "clips_config": config,
            },
        )


@method_decorator(never_cache, name="dispatch")
class ClipSessionInitView(View):
    """POST /tournaments/api/clips/sessions/ — initialize a resumable video upload session."""

    def post(self, request):
        try:
            body = json.loads((request.body or b"{}").decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return JsonResponse({"error": "Invalid JSON payload.", "code": "invalid_json"}, status=400)

        guest_token = str(body.get("guest_token") or "").strip()
        tournament_slug = str(body.get("tournament_slug") or "").strip()
        source = str(body.get("source") or "").strip()

        tournament = None
        clip_settings = None
        submitter = None

        if guest_token:
            clip_settings = (
                TournamentClipSettings.objects.select_related("tournament", "drive_connection")
                .filter(guest_link_token=guest_token, guest_link_revoked_at__isnull=True)
                .first()
            )
            if not clip_settings:
                return JsonResponse(
                    {"error": "This upload link has expired or been revoked.", "code": "invalid_guest_token"},
                    status=404,
                )
            tournament = clip_settings.tournament
            source = ClipSubmission.SOURCE_GUEST_LINK
            # Anonymous guest uploads stay unassigned; authenticated players on guest links can still associate if logged in
            if request.user.is_authenticated:
                submitter = request.user
        elif tournament_slug:
            if not request.user.is_authenticated:
                return JsonResponse({"error": "Authentication required.", "code": "auth_required"}, status=401)
            tournament = get_object_or_404(Tournament, slug=tournament_slug)
            clip_settings = clip_svc.get_or_create_clip_settings(tournament)
            is_staff = StaffPermissionChecker(tournament, request.user).can_access_organizer_hub()
            reg, _ = clip_svc.resolve_player_association(tournament, request.user)
            if clip_settings.access_policy == TournamentClipSettings.ACCESS_MEMBERS_ONLY and not reg:
                return JsonResponse(
                    {"error": "Only registered participants of this tournament can upload clips.", "code": "not_participant"},
                    status=403,
                )
            if not reg and not is_staff:
                return JsonResponse(
                    {"error": "Only registered tournament participants can upload from the Hub or Match Room.", "code": "not_participant"},
                    status=403,
                )
            submitter = request.user
            if source not in {ClipSubmission.SOURCE_HUB, ClipSubmission.SOURCE_MATCH_ROOM}:
                source = ClipSubmission.SOURCE_HUB
        else:
            return JsonResponse({"error": "Missing tournament or guest upload token.", "code": "missing_scope"}, status=400)

        match_id = body.get("match_id")
        if match_id in ("", None):
            match_id_int = None
        else:
            try:
                match_id_int = int(match_id)
            except (TypeError, ValueError):
                return JsonResponse({"error": "Invalid match_id.", "code": "invalid_match"}, status=400)

        try:
            payload = clip_svc.create_upload_session(
                request=request,
                tournament=tournament,
                clip_settings=clip_settings,
                filename=str(body.get("filename") or ""),
                mime_type=str(body.get("mime_type") or ""),
                file_size_bytes=body.get("file_size_bytes", 0),
                source=source,
                user=submitter,
                match_id=match_id_int,
                client_note=str(body.get("note") or ""),
                guest_name=str(body.get("guest_name") or ""),
                idempotency_key=str(body.get("idempotency_key") or ""),
                preferred_mode=str(body.get("preferred_mode") or ""),
            )
            return JsonResponse(payload, status=200 if payload.get("reused") else 201)
        except clip_svc.ClipServiceError as exc:
            return JsonResponse({"error": str(exc), "code": exc.code}, status=exc.status_code)


@method_decorator(never_cache, name="dispatch")
class ClipSessionStatusView(View):
    """GET /tournaments/api/clips/sessions/<uuid>/status/ — inspect/sync upload offset for resume."""

    def get(self, request, session_uuid):
        submission = get_object_or_404(ClipSubmission, session_uuid=session_uuid)
        if not _authorize_session_request(request, submission):
            return JsonResponse({"error": "Invalid session authorization.", "code": "forbidden"}, status=403)

        try:
            clip_svc.assert_submission_still_authorized(submission, user=request.user)
        except clip_svc.ClipServiceError as exc:
            return JsonResponse({"error": str(exc), "code": exc.code}, status=exc.status_code)

        submission = clip_svc.refresh_upload_status(submission)
        return JsonResponse(
            {
                "session_uuid": str(submission.session_uuid),
                "status": submission.status,
                "upload_mode": submission.upload_mode,
                "bytes_uploaded": submission.bytes_uploaded,
                "file_size_bytes": submission.file_size_bytes,
                "expires_at": submission.expires_at.isoformat(),
                "error_code": submission.error_code,
                "error_message": submission.error_message,
            }
        )


@method_decorator(never_cache, name="dispatch")
class ClipSessionChunkView(View):
    """PUT/POST /tournaments/api/clips/sessions/<uuid>/chunk/ — bounded streaming fallback to Google Drive."""

    def put(self, request, session_uuid):
        return self._handle_chunk(request, session_uuid)

    def post(self, request, session_uuid):
        return self._handle_chunk(request, session_uuid)

    def _handle_chunk(self, request, session_uuid):
        submission = get_object_or_404(ClipSubmission, session_uuid=session_uuid)
        if not _authorize_session_request(request, submission):
            return JsonResponse({"error": "Invalid session authorization.", "code": "forbidden"}, status=403)

        try:
            content_length = int(request.META.get("CONTENT_LENGTH") or 0)
        except (TypeError, ValueError):
            content_length = 0
        if content_length <= 0:
            return JsonResponse({"error": "Empty upload chunk.", "code": "empty_chunk"}, status=400)
        if content_length > clip_svc.MAX_PROXY_CHUNK_BYTES:
            return JsonResponse(
                {"error": "Chunk exceeds maximum allowed fallback chunk size.", "code": "chunk_too_large"},
                status=413,
            )

        range_header = str(
            request.headers.get("Content-Range")
            or request.headers.get("X-Content-Range")
            or ""
        ).strip()
        match = _CONTENT_RANGE_RE.match(range_header)
        if not match:
            return JsonResponse({"error": "Missing or invalid Content-Range header.", "code": "invalid_range"}, status=400)

        start_byte = int(match.group(1))
        end_byte = int(match.group(2))
        total_bytes = int(match.group(3))

        chunk_bytes = request.body
        try:
            result = clip_svc.process_proxy_chunk(
                submission,
                start_byte=start_byte,
                end_byte=end_byte,
                total_bytes=total_bytes,
                chunk_bytes=chunk_bytes,
                user=request.user,
            )
            return JsonResponse(result)
        except clip_svc.ClipServiceError as exc:
            return JsonResponse({"error": str(exc), "code": exc.code}, status=exc.status_code)


@method_decorator(never_cache, name="dispatch")
class ClipSessionCompleteView(View):
    """POST /tournaments/api/clips/sessions/<uuid>/complete/ — server-side Drive verification."""

    def post(self, request, session_uuid):
        submission = get_object_or_404(ClipSubmission, session_uuid=session_uuid)
        if not _authorize_session_request(request, submission):
            return JsonResponse({"error": "Invalid session authorization.", "code": "forbidden"}, status=403)

        drive_file_id_hint = ""
        if request.body:
            try:
                body = json.loads(request.body.decode("utf-8"))
                drive_file_id_hint = str(body.get("drive_file_id") or "").strip()
            except (ValueError, UnicodeDecodeError):
                pass

        try:
            submission = clip_svc.complete_upload_session(
                submission,
                drive_file_id_hint=drive_file_id_hint,
                user=request.user,
            )
            return JsonResponse(
                {
                    "session_uuid": str(submission.session_uuid),
                    "status": submission.status,
                    "bytes_uploaded": submission.bytes_uploaded,
                    "file_size_bytes": submission.file_size_bytes,
                    "completed_at": submission.completed_at.isoformat() if submission.completed_at else None,
                }
            )
        except clip_svc.ClipServiceError as exc:
            return JsonResponse({"error": str(exc), "code": exc.code}, status=exc.status_code)


@method_decorator(never_cache, name="dispatch")
class ClipSessionCancelView(View):
    """POST /tournaments/api/clips/sessions/<uuid>/cancel/ — cancel active upload and clean up Drive session."""

    def post(self, request, session_uuid):
        submission = get_object_or_404(ClipSubmission, session_uuid=session_uuid)
        if not _authorize_session_request(request, submission):
            return JsonResponse({"error": "Invalid session authorization.", "code": "forbidden"}, status=403)

        submission = clip_svc.cancel_upload_session(submission)
        return JsonResponse(
            {
                "session_uuid": str(submission.session_uuid),
                "status": submission.status,
            }
        )
