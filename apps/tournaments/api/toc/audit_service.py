"""
TOC Sprint 11 — Audit & Real-Time Service
===========================================
S11-B1  Audit log middleware — capture all TOC write operations
S11-B2  Audit log API endpoint
S11-B3  WebSocket consumer scaffolding
S11-B4  Real-time event dispatch helpers
"""

import json
import logging
import re
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.urls import Resolver404, resolve
from django.utils import timezone

from apps.tournaments.models import Registration, Payment, PaymentVerification

logger = logging.getLogger(__name__)

# Stored actions are "METHOD /endpoint" (or "METHOD url-name" when long). People read these instead.
ACTIVITY_TEXT = {
    "lifecycle-transition": "Changed the event stage",
    "lifecycle-freeze": "Paused the event",
    "lifecycle-unfreeze": "Resumed the event",
    "lifecycle-finalize": "Finished the event",
    "alert-dismiss": "Dismissed an alert",
    "participants-bulk-action": "Updated several players",
    "participants-verification-policy": "Changed how players are checked",
    "participant-detail": "Edited a player",
    "participant-approve": "Approved a player",
    "participant-reject": "Rejected a sign-up",
    "participant-disqualify": "Disqualified a player",
    "participant-hard-block": "Blocked a player",
    "participant-unblock": "Unblocked a player",
    "participant-notify": "Messaged a player",
    "participant-toggle-checkin": "Changed a player's check-in",
    "participant-verify-payment": "Confirmed a player's payment",
    "participant-fee-waiver": "Waived an entry fee",
    "participants-auto-promote": "Moved players up from the waitlist",
    "participant-promote-waitlist": "Moved a player up from the waitlist",
    "participant-move-to-waitlist": "Moved a player to the waitlist",
    "participant-emergency-sub": "Asked for a substitute",
    "emergency-sub-approve": "Approved a substitute",
    "emergency-sub-deny": "Declined a substitute",
    "free-agent-assign": "Assigned a free agent",
    "payments-bulk-verify": "Confirmed several payments",
    "payment-verify": "Confirmed a payment",
    "payment-reject": "Rejected a payment",
    "payment-refund": "Refunded a payment",
    "entry-fee": "Charged an entry fee",
    "distribute-prize": "Paid a prize",
    "prize-distribute": "Paid the prizes",
    "prizes-config-save": "Saved the prizes",
    "prizes-publish": "Published the final placings",
    "prizes-placement-assign": "Set a final placing",
    "prizes-fund-add": "Added prize coins",
    "prizes-fund-return": "Took back unused prize coins",
    "prizes-send": "Sent the coin prizes",
    "prizes-row": "Handled a prize",
    "prizes-claim-action": "Handled a prize claim",
    "brackets-generate": "Created the bracket",
    "brackets-reset": "Reset the bracket",
    "brackets-publish": "Published the bracket",
    "brackets-seeds": "Changed the seeding",
    "brackets-format-config": "Changed the format settings",
    "brackets-br-score-entry": "Entered lobby scores",
    "brackets-bronze-create": "Added a third-place match",
    "prizes-bronze-create": "Added a third-place match",
    "groups-configure": "Set up the groups",
    "groups-draw": "Drew the groups",
    "groups-generate-matches": "Created the group matches",
    "groups-reset": "Reset the groups",
    "groups-resolve-tie": "Settled a tie in a group",
    "swiss-advance-round": "Started the next Swiss round",
    "schedule-auto-generate": "Planned the schedule",
    "schedule-send-reminders": "Sent match reminders",
    "schedule-participant-rescheduling": "Changed the rescheduling rules",
    "schedule-bulk-shift": "Moved several matches",
    "schedule-plan-round": "Set the times for a round",
    "schedule-plan-slot": "Set a match time",
    "schedule-plan-fixture": "Set a match time",
    "schedule-add-break": "Added a break",
    "schedule-reschedule-match": "Moved a match",
    "schedule-manual-match": "Set a match time",
    "match-reschedule": "Moved a match",
    "match-score": "Saved a score",
    "match-verify": "Confirmed a result",
    "match-mark-live": "Started a match",
    "match-pause": "Paused a match",
    "match-resume": "Resumed a match",
    "match-force-complete": "Closed a match",
    "match-reset": "Reset a match",
    "match-forfeit": "Gave a walkover",
    "match-add-note": "Added a match note",
    "match-media": "Added match evidence",
    "match-evidence-action": "Reviewed match evidence",
    "match-submission-scan": "Read a score from a screenshot",
    "dispute-resolve": "Settled a dispute",
    "dispute-escalate": "Passed a dispute up",
    "dispute-assign": "Assigned a dispute",
    "dispute-add-evidence": "Added dispute evidence",
    "dispute-update-status": "Updated a dispute",
    "settings": "Saved the event settings",
    "settings-form-configuration": "Changed the sign-up form",
    "settings-upload": "Uploaded an image or file",
    "settings-clone": "Copied the event",
    "settings-discord-webhook-test": "Tested the Discord link",
    "announcements": "Posted an announcement",
    "announcement-detail": "Edited an announcement",
    "display-settings": "Changed what the public sees",
    "staff": "Added a staff member",
    "staff-detail": "Changed a staff member",
    "checkin-open": "Opened check-in",
    "checkin-close": "Closed check-in",
    "checkin-force": "Checked a player in",
    "checkin-force-match": "Checked players in for a match",
    "checkin-auto-dq": "Removed players who did not check in",
    "checkin-config": "Changed the check-in rules",
    "checkin-blast-reminder": "Sent a check-in reminder",
    "notifications-message": "Changed an automatic message",
    "notifications-email": "Changed the email setting",
    "streams-station": "Added a stream channel",
    "streams-assign": "Put a match on stream",
    "match-center-config": "Changed the match page",
    "lobby-config": "Changed the match room rules",
    "rules": "Changed the rules",
    "rules-publish": "Published the rules",
    "rosters-lock": "Locked the rosters",
    "rosters-unlock": "Unlocked the rosters",
    "clips-settings": "Changed the upload rules",
    "clips-folder": "Set the Drive folder",
    "clips-metadata": "Checked the length of a video",
    "clips-submission-assign": "Reviewed a video",
    "clips-submission-delete": "Deleted a video",
    "audit-log-repair-capacity-overflow": "Fixed players over the limit",
}

# First part of the endpoint -> the workspace screen it belongs to.
ACTIVITY_SCREEN = {
    "overview": "overview", "lifecycle": "overview", "alerts": "overview",
    "participants": "participants", "emergency-subs": "participants", "free-agents": "participants",
    "waitlist": "participants", "disqualified": "participants", "trust": "participants", "trophies": "participants",
    "payments": "payments", "economy": "payments", "kyc": "payments",
    "prizes": "prizes", "prize-pool": "prizes", "bounties": "prizes",
    "brackets": "brackets", "groups": "brackets", "swiss": "brackets", "pipelines": "brackets",
    "display-settings": "public-hub-config", "stats": "match-stats", "audit-log": "logs",
    "staff": "settings", "roles": "settings", "permissions": "settings", "certificates": "settings",
    **{name: name for name in (
        "schedule", "matches", "disputes", "settings", "announcements", "standings", "checkin", "streams",
        "clips", "match-center", "lobby", "rules", "rosters", "notifications", "analytics",
    )},
}


def infer_screen(endpoint):
    return ACTIVITY_SCREEN.get(endpoint.split("/")[0], "")


def describe_action(action, detail=None):
    """("Saved a score", "matches") for a stored action such as "POST /matches/12/score"."""
    method, _, target = (action or "").partition(" ")
    if method not in ("POST", "PUT", "PATCH", "DELETE"):
        return (action or "Change").replace("_", " ").replace(".", " ").capitalize(), ""
    endpoint = (detail or {}).get("endpoint") or target.strip("/")
    name = target
    if target.startswith("/"):
        try:
            name = resolve(f"/api/toc/event/{endpoint.strip('/')}/").url_name
        except Resolver404:
            name = endpoint
    text = ACTIVITY_TEXT.get(name)
    if method == "DELETE" and not (text or "").startswith("Deleted"):
        text = None
    if not text:
        words = re.sub(r"[/_-]+|\b\d+\b", " ", name).strip()
        text = f"{'Removed' if method == 'DELETE' else 'Updated'} {' '.join(words.split())}"
    return text, infer_screen(endpoint)


class TOCAuditService:
    """Audit log service for TOC operations."""

    def __init__(self, tournament):
        self.tournament = tournament

    # ------------------------------------------------------------------
    # S11-B1  Write audit entry
    # ------------------------------------------------------------------
    @staticmethod
    def log_action(tournament, user, action, tab="", detail=None, diff=None):
        """
        Record a TOC audit entry.
        Uses the existing AuditLog model from the tournaments app.
        """
        from apps.tournaments.models import AuditLog

        try:
            metadata = {}
            if detail:
                metadata["detail"] = detail
            elif tab:
                metadata["detail"] = {"tab": tab}

            if diff:
                metadata["diff"] = diff

            with transaction.atomic():
                AuditLog.objects.create(
                    user=user,
                    action=action,
                    tournament_id=getattr(tournament, "id", None),
                    metadata=metadata,
                )
        except Exception as e:
            logger.warning("Audit log write failed: %s", e)
            # Best-effort — never block the main operation

    # ------------------------------------------------------------------
    # S11-B2  Read audit log with filters
    # ------------------------------------------------------------------
    def get_audit_log(self, filters=None):
        from apps.tournaments.models import AuditLog

        qs = AuditLog.objects.filter(
            tournament_id=self.tournament.id
        ).select_related("user").order_by("-timestamp")

        if filters:
            if filters.get("action"):
                qs = qs.filter(action__icontains=filters["action"])
            if filters.get("user_id"):
                qs = qs.filter(user_id=filters["user_id"])
            if filters.get("since"):
                qs = qs.filter(timestamp__gte=filters["since"])
            if filters.get("tab"):
                qs = qs.filter(metadata__detail__tab=filters["tab"])

        limit = int(filters.get("limit", 100)) if filters else 100
        qs = qs[:limit]

        rows = []
        for a in qs:
            metadata = a.metadata if isinstance(a.metadata, dict) else {}
            summary, screen = describe_action(a.action, metadata.get("detail"))
            rows.append({
                "id": a.pk,
                "user_id": a.user_id,
                "username": a.user.username if a.user else "system",
                "action": a.action,
                "summary": summary,
                "screen": screen,
                "detail": metadata.get("detail"),
                "diff": metadata.get("diff"),
                "created_at": a.timestamp.isoformat(),
            })
        return rows

    def get_anomaly_summary(self):
        """Return critical tournament integrity anomalies for TOC Logs."""
        items = []

        try:
            active_count = self.tournament.active_registration_count()
            max_participants = int(self.tournament.max_participants or 0)
            overflow = max(0, active_count - max_participants)
            if max_participants > 0 and overflow > 0:
                items.append(
                    {
                        "code": "capacity_overflow",
                        "severity": "critical",
                        "title": "More players than places",
                        "detail": f"{active_count} active players for {max_participants} places. {overflow} too many.",
                        "count": overflow,
                    }
                )
        except Exception as e:
            logger.debug("Anomaly check capacity_overflow failed: %s", e)

        try:
            stale_slots = Registration.objects.filter(
                tournament=self.tournament,
                status__in=[Registration.REJECTED, Registration.CANCELLED, Registration.NO_SHOW],
                is_deleted=False,
            ).filter(Q(slot_number__isnull=False) | Q(checked_in=True)).count()
            if stale_slots > 0:
                items.append(
                    {
                        "code": "inactive_slot_leak",
                        "severity": "critical",
                        "title": "Removed players still hold a place",
                        "detail": f"{stale_slots} rejected or removed sign-ups still have a slot or a check-in.",
                        "count": stale_slots,
                    }
                )
        except Exception as e:
            logger.debug("Anomaly check inactive_slot_leak failed: %s", e)

        try:
            inactive_qs = Registration.objects.filter(
                tournament=self.tournament,
                status__in=[Registration.REJECTED, Registration.CANCELLED, Registration.NO_SHOW],
                is_deleted=False,
            )
            pv_conflicts = inactive_qs.filter(
                payment_verification__status=PaymentVerification.Status.VERIFIED
            ).count()
            legacy_payment_conflicts = inactive_qs.filter(
                payment_verification__isnull=True,
                payment__status__in=[Payment.VERIFIED, Payment.WAIVED],
            ).count()
            total_conflicts = pv_conflicts + legacy_payment_conflicts
            if total_conflicts > 0:
                items.append(
                    {
                        "code": "inactive_verified_payment",
                        "severity": "critical",
                        "title": "Inactive/disqualified registrations have verified payment state",
                        "detail": f"{total_conflicts} registration(s) have verified/waived payment while inactive",
                        "count": total_conflicts,
                    }
                )
        except Exception as e:
            logger.debug("Anomaly check inactive_verified_payment failed: %s", e)

        critical_count = sum(int(i.get("count") or 0) for i in items if i.get("severity") == "critical")
        return {
            "critical_count": critical_count,
            "items": items,
            "is_clean": critical_count == 0,
        }

    # ------------------------------------------------------------------
    # S11-B4  Real-time event dispatch helpers
    # ------------------------------------------------------------------
    @staticmethod
    def dispatch_event(tournament_slug, event_type, payload=None):
        """
        Dispatch a real-time event to all connected WebSocket clients.
        Uses Django Channels if available, otherwise a no-op.
        """
        try:
            from channels.layers import get_channel_layer
            from asgiref.sync import async_to_sync

            channel_layer = get_channel_layer()
            if channel_layer:
                group_name = f"toc_{tournament_slug}"
                async_to_sync(channel_layer.group_send)(
                    group_name,
                    {
                        "type": "toc.event",
                        "event_type": event_type,
                        "payload": payload or {},
                    },
                )
        except (ImportError, Exception) as e:
            logger.debug("Real-time dispatch unavailable: %s", e)
