"""Share Clips models: organizer Google Drive credentials, tournament config, and clip submissions."""

from __future__ import annotations

import secrets
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from apps.user_profile.fields import EncryptedTextField

DEFAULT_DRIVE_FOLDER_ID = ""  # no shared default: each tournament creates/verifies its own private folder
DEFAULT_ALLOWED_VIDEO_EXTENSIONS = ["mp4", "mov", "webm", "mkv", "avi", "m4v", "3gp"]
DEFAULT_PUBLICATION_NOTICE = (
    "Submitted gameplay clips may be published in tournament highlights, "
    "broadcasts, recaps, and OwnLobby social channels."
)


def _new_guest_clip_token() -> str:
    return secrets.token_urlsafe(12)


class GoogleDriveConnection(models.Model):
    """Organizer-only Google Drive OAuth credentials stored encrypted at rest."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="google_drive_connection",
        help_text="Organizer account that authorized Google Drive uploads",
    )
    google_sub = models.CharField(max_length=191, blank=True, default="")
    google_email = models.CharField(max_length=254, blank=True, default="")
    access_token = EncryptedTextField(blank=True, default="")
    refresh_token = EncryptedTextField(blank=True, default="")
    token_type = models.CharField(max_length=32, blank=True, default="Bearer")
    scopes = models.TextField(blank=True, default="")
    expires_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    last_error = models.CharField(max_length=255, blank=True, default="")
    connected_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "tournaments_google_drive_connection"
        verbose_name = "Google Drive Connection"
        verbose_name_plural = "Google Drive Connections"

    def __str__(self) -> str:
        label = self.google_email or f"user={self.user_id}"
        return f"GoogleDriveConnection<{label}>"

    @property
    def is_usable(self) -> bool:
        return bool(self.is_active and (self.refresh_token or self.access_token))

    @property
    def is_token_expired(self) -> bool:
        if not self.expires_at:
            return True
        return timezone.now() >= (self.expires_at - timezone.timedelta(seconds=60))


class TournamentClipSettings(models.Model):
    """Per-tournament Share Clips configuration, quotas, and revocable guest link."""

    ACCESS_ANYONE_WITH_LINK = "anyone_with_link"
    ACCESS_MEMBERS_ONLY = "members_only"
    ACCESS_POLICY_CHOICES = [
        (ACCESS_ANYONE_WITH_LINK, "Anyone with the link"),
        (ACCESS_MEMBERS_ONLY, "Tournament members only"),
    ]

    tournament = models.OneToOneField(
        "tournaments.Tournament",
        on_delete=models.CASCADE,
        related_name="clip_settings",
    )
    drive_connection = models.ForeignKey(
        GoogleDriveConnection,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tournament_clip_settings",
        help_text="Organizer Drive OAuth connection used for uploads",
    )
    enabled = models.BooleanField(default=False)
    access_policy = models.CharField(
        max_length=24,
        choices=ACCESS_POLICY_CHOICES,
        default=ACCESS_ANYONE_WITH_LINK,
        help_text="Who is allowed to upload clips when submissions are enabled",
    )
    drive_folder_id = models.CharField(
        max_length=128,
        blank=True,
        default=DEFAULT_DRIVE_FOLDER_ID,
        help_text="Google Drive destination folder ID",
    )
    drive_folder_name = models.CharField(max_length=200, blank=True, default="")
    guest_link_token = models.CharField(
        max_length=48,
        unique=True,
        null=True,
        blank=True,
        help_text="Scoped revocable guest upload link token for Messenger",
    )
    guest_link_created_at = models.DateTimeField(null=True, blank=True)
    guest_link_revoked_at = models.DateTimeField(null=True, blank=True)
    max_file_size_mb = models.PositiveIntegerField(
        default=500,
        validators=[MinValueValidator(10), MaxValueValidator(5120)],
        help_text="Maximum single video size in MB",
    )
    max_files_per_session = models.PositiveIntegerField(
        default=10,
        validators=[MinValueValidator(1), MaxValueValidator(50)],
        help_text="Maximum videos selected in one upload batch",
    )
    max_submissions_per_hour = models.PositiveIntegerField(
        default=20,
        validators=[MinValueValidator(1), MaxValueValidator(500)],
        help_text="Rate limit per IP/user per hour",
    )
    tournament_quota_gb = models.PositiveIntegerField(
        default=50,
        validators=[MinValueValidator(1), MaxValueValidator(2000)],
        help_text="Total storage quota across all submissions for this tournament (GB)",
    )
    allowed_extensions = models.JSONField(
        default=list,
        blank=True,
        help_text="Allowed lowercase video file extensions",
    )
    publication_notice = models.TextField(
        blank=True,
        default=DEFAULT_PUBLICATION_NOTICE,
        help_text="Notice shown to submitters about potential clip publication",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "tournaments_clip_settings"
        verbose_name = "Tournament Clip Settings"
        verbose_name_plural = "Tournament Clip Settings"

    def __str__(self) -> str:
        return f"ClipSettings<tournament={self.tournament_id}, enabled={self.enabled}>"

    @property
    def has_active_guest_link(self) -> bool:
        return bool(self.guest_link_token and self.guest_link_revoked_at is None)

    @property
    def effective_extensions(self) -> list[str]:
        raw = self.allowed_extensions if isinstance(self.allowed_extensions, list) else []
        cleaned = [str(ext).strip().lower().lstrip(".") for ext in raw if str(ext).strip()]
        return cleaned or list(DEFAULT_ALLOWED_VIDEO_EXTENSIONS)

    @property
    def max_file_size_bytes(self) -> int:
        return int(self.max_file_size_mb) * 1024 * 1024

    @property
    def tournament_quota_bytes(self) -> int:
        return int(self.tournament_quota_gb) * 1024 * 1024 * 1024

    @property
    def effective_publication_notice(self) -> str:
        return (self.publication_notice or "").strip() or DEFAULT_PUBLICATION_NOTICE

    def generate_guest_token(self) -> str:
        self.guest_link_token = _new_guest_clip_token()
        self.guest_link_created_at = timezone.now()
        self.guest_link_revoked_at = None
        return self.guest_link_token

    def revoke_guest_token(self) -> None:
        self.guest_link_token = None
        self.guest_link_revoked_at = timezone.now()


class ClipSubmission(models.Model):
    """Tracks one video upload session from initiation through server-verified Drive completion."""

    SOURCE_HUB = "hub"
    SOURCE_MATCH_ROOM = "match_room"
    SOURCE_GUEST_LINK = "guest_link"
    SOURCE_CHOICES = [
        (SOURCE_HUB, "Tournament Hub"),
        (SOURCE_MATCH_ROOM, "Match Room"),
        (SOURCE_GUEST_LINK, "Guest Link"),
    ]

    ASSIGNMENT_ASSIGNED = "assigned"
    ASSIGNMENT_UNASSIGNED = "unassigned"
    ASSIGNMENT_REVIEWED = "reviewed"
    ASSIGNMENT_CHOICES = [
        (ASSIGNMENT_ASSIGNED, "Assigned"),
        (ASSIGNMENT_UNASSIGNED, "Unassigned (Needs Review)"),
        (ASSIGNMENT_REVIEWED, "Reviewed"),
    ]

    KIND_CLIP = "clip"
    KIND_HIGHLIGHT = "highlight"
    KIND_FULL_MATCH = "full_match"
    KIND_CHOICES = [
        (KIND_CLIP, "Short clip"),
        (KIND_HIGHLIGHT, "Highlight"),
        (KIND_FULL_MATCH, "Full match"),
    ]

    MODE_DIRECT = "direct"
    MODE_PROXY = "proxy"
    MODE_CHOICES = [
        (MODE_DIRECT, "Direct Browser Upload"),
        (MODE_PROXY, "Streaming Fallback"),
    ]

    STATUS_INITIATED = "initiated"
    STATUS_UPLOADING = "uploading"
    STATUS_VERIFYING = "verifying"
    STATUS_COMPLETED = "completed"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"
    STATUS_EXPIRED = "expired"
    STATUS_CHOICES = [
        (STATUS_INITIATED, "Initiated"),
        (STATUS_UPLOADING, "Uploading"),
        (STATUS_VERIFYING, "Verifying"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_FAILED, "Failed"),
        (STATUS_CANCELLED, "Cancelled"),
        (STATUS_EXPIRED, "Expired"),
    ]

    ACTIVE_STATUSES = (STATUS_INITIATED, STATUS_UPLOADING, STATUS_VERIFYING)

    session_uuid = models.UUIDField(default=uuid.uuid4, unique=True, db_index=True, editable=False)
    tournament = models.ForeignKey(
        "tournaments.Tournament",
        on_delete=models.CASCADE,
        related_name="clip_submissions",
    )
    match = models.ForeignKey(
        "tournaments.Match",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clip_submissions",
    )
    registration = models.ForeignKey(
        "tournaments.Registration",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clip_submissions",
    )
    submitted_by_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clip_submissions",
    )
    source = models.CharField(max_length=24, choices=SOURCE_CHOICES, default=SOURCE_HUB)
    assignment_status = models.CharField(
        max_length=24,
        choices=ASSIGNMENT_CHOICES,
        default=ASSIGNMENT_UNASSIGNED,
        db_index=True,
    )
    drive_filename = models.CharField(max_length=255, null=True, blank=True)
    duration_ms = models.PositiveBigIntegerField(null=True, blank=True)
    metadata_requested_at = models.DateTimeField(null=True, blank=True)
    display_title = models.CharField(max_length=255, blank=True, null=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    youtube_video_id = models.CharField(max_length=11, blank=True, null=True)
    kind = models.CharField(max_length=16, choices=KIND_CHOICES, default=KIND_CLIP)
    is_published = models.BooleanField(default=False, help_text="Plays on the public match page through the OwnLobby player")
    # Playback window on OwnLobby; the stored file is never cut.
    trim_start_s = models.PositiveIntegerField(null=True, blank=True)
    trim_end_s = models.PositiveIntegerField(null=True, blank=True)
    original_filename = models.CharField(max_length=255)
    sanitized_filename = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=120, default="video/mp4")
    file_size_bytes = models.BigIntegerField(validators=[MinValueValidator(1)])
    bytes_uploaded = models.BigIntegerField(default=0, validators=[MinValueValidator(0)])
    upload_mode = models.CharField(max_length=16, choices=MODE_CHOICES, default=MODE_DIRECT)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_INITIATED,
        db_index=True,
    )
    drive_folder_id = models.CharField(max_length=128)
    drive_file_id = models.CharField(max_length=128, blank=True, default="", db_index=True)
    drive_web_view_link = models.URLField(max_length=500, blank=True, default="")
    drive_session_uri = EncryptedTextField(blank=True, default="")
    client_note = models.CharField(max_length=200, blank=True, default="")
    submitter_ip_hash = models.CharField(max_length=64, blank=True, default="")
    idempotency_key = models.CharField(max_length=128, blank=True, default="")
    error_code = models.CharField(max_length=64, blank=True, default="")
    error_message = models.CharField(max_length=500, blank=True, default="")
    expires_at = models.DateTimeField(db_index=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "tournaments_clip_submission"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tournament", "idempotency_key"],
                condition=~models.Q(idempotency_key=""),
                name="unique_clip_idempotency_per_tournament",
            ),
        ]
        indexes = [
            models.Index(fields=["tournament", "status"], name="clip_tourn_status_idx"),
            models.Index(fields=["tournament", "assignment_status"], name="clip_tourn_assign_idx"),
            models.Index(fields=["match", "status"], name="clip_match_status_idx"),
        ]

    @classmethod
    def public_match_videos(cls, *, slug, match_id):
        return cls.objects.filter(
            tournament__slug=slug, match_id=match_id, match__is_deleted=False,
            match__tournament_id=models.F("tournament_id"),
            is_published=True, status=cls.STATUS_COMPLETED,
        ).exclude(drive_file_id="")

    def __str__(self) -> str:
        return f"ClipSubmission<{self.session_uuid}:{self.status}:{self.original_filename}>"

    @property
    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at
