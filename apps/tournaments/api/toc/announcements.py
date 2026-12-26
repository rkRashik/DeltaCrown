"""TOC announcements: GET|POST announcements/, PUT|DELETE announcements/<id>/."""

import logging

from rest_framework import status
from rest_framework.response import Response

from apps.tournaments.api.toc.base import TOCBaseView
from apps.tournaments.api.toc.announcements_service import TOCAnnouncementsService
from apps.tournaments.services import message_ideas

logger = logging.getLogger("toc.announcements")


class AnnouncementListView(TOCBaseView):
    """GET announcements / POST to create."""

    def get(self, request, slug):
        data = TOCAnnouncementsService.list_announcements(self.tournament)

        # Append derived lifecycle events (system-generated)
        lifecycle = []
        try:
            from apps.tournaments.services.lifecycle_announcements import (
                derive_tournament_events,
            )
            raw_events = derive_tournament_events(self.tournament)

            # Respect automation config — filter out disabled categories
            auto_config = _get_automation_config(self.tournament)

            lifecycle = [
                {
                    "id": f"lifecycle-{evt['event_type']}",
                    "title": _apply_custom_message(evt, auto_config).get("title", evt["title"]),
                    "message": _apply_custom_message(evt, auto_config).get("message", evt["message"]),
                    "author": "System",
                    "created_at": evt["timestamp"].isoformat()
                        if evt.get("timestamp") else None,
                    "is_pinned": False,
                    "is_important": evt.get("urgent", False),
                    "is_derived": True,
                    "icon": evt.get("icon", "info"),
                    "color": evt.get("color", "cyan"),
                    "category": evt.get("category", "system"),
                    "scope": evt.get("scope", "global"),
                }
                for evt in raw_events
                if auto_config.get(evt["event_type"], {}).get("enabled", True)
            ]
        except Exception:
            logger.warning(
                "Failed to derive lifecycle events", exc_info=True,
            )

        return Response({
            "announcements": data,
            "lifecycle": lifecycle,
            **message_ideas.build(self.tournament),
        })

    def post(self, request, slug):
        result = TOCAnnouncementsService.publish(
            self.tournament, request.data, user=request.user,
        )
        return Response(result, status=status.HTTP_201_CREATED)


class AnnouncementDetailView(TOCBaseView):
    """PUT to update / DELETE to remove."""

    def put(self, request, slug, pk):
        result = TOCAnnouncementsService.update_announcement(pk, request.data, tournament=self.tournament)
        return Response(result)

    def delete(self, request, slug, pk):
        result = TOCAnnouncementsService.delete_announcement(pk, tournament=self.tournament)
        return Response(result)


# ── Automation config helpers ────────────────────────────────────────────────

def _get_automation_config(tournament):
    """Read announcement_automation from tournament.config JSON."""
    config = getattr(tournament, 'config', None) or {}
    return config.get('announcement_automation', {})


def _apply_custom_message(evt, auto_config):
    """If organizer set a custom_message for this event type, use it."""
    cat_config = auto_config.get(evt['event_type'], {})
    custom = cat_config.get('custom_message')
    if custom:
        return {'title': evt['title'], 'message': custom}
    return {'title': evt['title'], 'message': evt['message']}
