"""Announcements: posts on the event page, and telling people about them."""

from __future__ import annotations

import logging
from typing import Any

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.tournaments.models import Tournament, TournamentAnnouncement, TournamentStaffAssignment
from apps.tournaments.realtime.broadcast import broadcast_event
from apps.tournaments.services import message_ideas
from apps.tournaments.services.discord_webhook import DiscordWebhookService

logger = logging.getLogger("toc.announcements")


class TOCAnnouncementsService:
    """All read/write operations for the Announcements tab."""

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    @staticmethod
    def list_announcements(
        tournament: Tournament,
    ) -> list[dict]:
        qs = TournamentAnnouncement.objects.filter(tournament=tournament)
        rows = qs.order_by("-is_pinned", "-created_at").values(
            "id", "title", "message", "created_by__username",
            "created_at", "updated_at", "is_pinned", "is_important",
        )
        return [
            {
                "id": r["id"],
                "title": r["title"],
                "message": r["message"],
                "author": r["created_by__username"] or "System",
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
                "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
                "is_pinned": r["is_pinned"],
                "is_important": r["is_important"],
            }
            for r in rows
        ]

    @staticmethod
    def create_announcement(tournament: Tournament, data: dict, user=None) -> dict:
        ann = TournamentAnnouncement.objects.create(
            tournament=tournament,
            title=data["title"],
            message=data.get("message", ""),
            created_by=user,
            is_pinned=data.get("is_pinned", False),
            is_important=data.get("is_important", False),
        )
        DiscordWebhookService.send_event_async(tournament, "announcement", {"subject": ann.title, "body": ann.message})
        TOCAnnouncementsService._emit_hub_refresh(
            tournament=tournament,
            action="created",
            announcement_id=ann.id,
        )
        return {
            "id": ann.id,
            "title": ann.title,
            "created_at": ann.created_at.isoformat(),
        }

    @staticmethod
    def update_announcement(announcement_id: int, data: dict, *, tournament: Tournament) -> dict:
        ann = get_object_or_404(TournamentAnnouncement, pk=announcement_id, tournament=tournament)
        for field in ("title", "message", "is_pinned", "is_important"):
            if field in data:
                setattr(ann, field, data[field])
        ann.save()
        TOCAnnouncementsService._emit_hub_refresh(
            tournament=ann.tournament,
            action="updated",
            announcement_id=ann.id,
        )
        return {"id": ann.id, "updated": True}

    @staticmethod
    def delete_announcement(announcement_id: int, *, tournament: Tournament) -> dict:
        get_object_or_404(TournamentAnnouncement, pk=announcement_id, tournament=tournament).delete()
        TOCAnnouncementsService._emit_hub_refresh(
            tournament=tournament,
            action="deleted",
            announcement_id=announcement_id,
        )
        return {"deleted": True}

    # ------------------------------------------------------------------
    # Notify people about it
    # ------------------------------------------------------------------

    @classmethod
    def publish(cls, tournament: Tournament, data: dict, user=None) -> dict:
        """Post an announcement and, if asked, notify people about it.

        ``notify``: "" | "staff" | one of message_ideas.AUDIENCES. A staff message is never posted publicly.
        Players picked by their match get their own opponent, time and match page.
        """
        title = str(data.get("title") or "").strip()[:200]
        target = str(data.get("notify") or "")
        if not title:
            raise ValidationError({"error": "Write a title first."})
        if target not in ("", "staff", *message_ideas.AUDIENCES):
            raise ValidationError({"error": "Pick who gets this message."})

        data = {**data, "title": title}
        result = {} if target == "staff" else cls.create_announcement(tournament, data, user=user)
        if not target:
            return result
        return {**result, "notified": cls.notify(tournament, target, title, str(data.get("message") or ""))}

    @classmethod
    def notify(cls, tournament: Tournament, target: str, title: str, message: str, url: str = "") -> int:
        """Send a notification without a public post. Returns how many people got it."""
        from apps.notifications.models import Notification

        recipients = cls._recipients(tournament, target)
        Notification.objects.bulk_create([
            Notification(
                recipient_id=uid,
                title=f"[{tournament.name}] {title}"[:140],
                body=" ".join(filter(None, [line, message]))[:300],
                category=Notification.NotificationCategory.TOURNAMENT,  # bulk_create skips the spelling fix in save()
                url=link or url or (f"/toc/{tournament.slug}/" if target == "staff" else f"/tournaments/{tournament.slug}/"),
            )
            for uid, (line, link) in recipients.items()
        ], ignore_conflicts=True)
        return len(recipients)

    @classmethod
    def _recipients(cls, tournament: Tournament, target: str) -> dict:
        """{user id: (their own first line, link)}"""
        if target == "staff":
            staff = TournamentStaffAssignment.objects.filter(tournament=tournament, is_active=True)
            return {uid: ("", "") for uid in {tournament.organizer_id, *staff.values_list("user_id", flat=True)}}
        return message_ideas.Context(tournament).audience(target)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _emit_hub_refresh(
        tournament: Tournament,
        action: str,
        announcement_id: int,
    ) -> None:
        """Trigger lightweight real-time feed refresh on connected Hub clients."""
        try:
            broadcast_event(
                tournament_id=tournament.id,
                event_type="announcement_refresh",
                data={
                    "announcement_id": announcement_id,
                    "action": action,
                    "ts": timezone.now().isoformat(),
                },
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("announcement_refresh broadcast skipped: %s", exc)
