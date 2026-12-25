"""
TOC Notifications Center Service — Sprint 28.

Notification templates, scheduled notifications, auto-notification rules,
delivery channels, notification log, per-team messaging.
"""

import logging
import re
import uuid
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.tournaments.models.tournament import Tournament

logger = logging.getLogger("toc.notifications")
User = get_user_model()


# What the platform sends by itself: event, group, name, who gets it, text on the event page when there is no notification.
AUTO_MESSAGES = [
    ("registration_open", "Sign-ups", "Registration opens", "Your Discord channel", ""),
    ("registrations_closed", "Sign-ups", "Registration closes", "Everyone in the event", ""),
    ("checkin_open", "Check-in", "Check-in opens", "Everyone in the event", ""),
    ("checkin_closed", "Check-in", "Check-in closes", "Everyone in the event", ""),
    ("group_draw_completed", "Competition", "Groups are drawn", "Everyone in the event", ""),
    ("matches_generated", "Competition", "Group matches are ready", "The event page", "Group stage matches generated and ready for play."),
    ("schedule_generated", "Competition", "The schedule is ready", "Everyone in the event", ""),
    ("group_stage_completed", "Competition", "The group stage ends", "The event page", "All group matches concluded. Final standings locked."),
    ("bracket_generated", "Competition", "The bracket is made", "Everyone in the event", ""),
    ("bracket_published", "Competition", "The bracket is published", "Everyone in the event", ""),
    ("knockout_live", "Competition", "Knockouts start", "The event page", "Knockout stage is now live."),
    ("tournament_completed", "Competition", "The event ends", "Everyone in the event", ""),
    ("match_reminder_1h", "Matches", "1 hour before a match", "The two sides", ""),
    ("match_reminder_20m", "Matches", "20 minutes before a match", "The two sides", ""),
    ("match_ready", "Matches", "A match is ready to play", "The two sides", ""),
    ("match_reschedule_proposed", "Matches", "A new match time is proposed", "The other side", ""),
    ("match_reschedule_accepted", "Matches", "A new match time is accepted", "The two sides", ""),
    ("match_reschedule_rejected", "Matches", "A new match time is turned down", "The side that asked", ""),
]


class TOCNotificationsService:
    """All read/write operations for the Notifications tab."""

    @classmethod
    def get_notifications_dashboard(cls, tournament: Tournament) -> dict:
        """Every message the platform sends by itself, with its switch and text."""
        config = tournament.config or {}
        notif_config = config.get("notifications", {})
        switches = config.get("announcement_automation", {})
        rules = {r.get("event"): r for r in [*cls._default_auto_rules(), *(notif_config.get("auto_rules") or [])]}
        defaults = {t["id"]: t for t in cls._default_templates()}
        saved = {t.get("id"): t for t in notif_config.get("templates") or []}

        messages = []
        for event, group, name, who, feed_text in AUTO_MESSAGES:
            rule, switch = rules.get(event, {}), switches.get(event, {})
            template_id = rule.get("template_id")
            original = defaults.get(template_id) or {"subject": name, "body": feed_text}
            text = saved.get(template_id) or {"subject": original["subject"], "body": switch.get("custom_message") or original["body"]}
            messages.append({
                "event": event, "group": group, "name": name, "who": who, "has_title": bool(rule),
                "enabled": rule.get("enabled", True) and switch.get("enabled", True),
                "title": text["subject"], "text": text["body"], "is_edited": text["body"] != original["body"] or text["subject"] != original["subject"],
            })
        return {
            "messages": messages,
            "email": bool(notif_config.get("channels", {}).get("email", False)),
            "discord": bool(tournament.discord_webhook_url),
            "log": [
                {key: entry.get(key) for key in ("subject", "recipient_count", "sent_at")}
                for entry in reversed((notif_config.get("log") or [])[-30:])
            ],
        }

    @classmethod
    def save_message(cls, tournament: Tournament, event: str, data: dict) -> dict:
        """Switch an automatic message on or off, or change its text. Empty text brings the original back."""
        meta = next((m for m in AUTO_MESSAGES if m[0] == event), None)
        if not meta:
            raise ValidationError({"error": "That message does not exist."})
        config = tournament.config or {}
        notif_config = config.setdefault("notifications", {})
        switch = config.setdefault("announcement_automation", {}).setdefault(event, {})
        rule = next((r for r in cls._default_auto_rules() if r["event"] == event), None)

        if "enabled" in data:
            switch["enabled"] = bool(data["enabled"])
            for stored in notif_config.get("auto_rules") or []:
                if stored.get("event") == event:
                    stored["enabled"] = bool(data["enabled"])
        if "text" in data:
            text, title = str(data["text"] or "").strip()[:500], str(data.get("title") or "").strip()[:120]
            original = next((t for t in cls._default_templates() if rule and t["id"] == rule["template_id"]), {"subject": meta[2], "body": meta[4]})
            unknown = set(re.findall(r"{(\w+)}", text + title)) - {"tournament_name"}
            if unknown:
                raise ValidationError({"error": f"{{{unknown.pop()}}} cannot be filled in. Only {{tournament_name}} works."})
            if rule:
                templates = [t for t in notif_config.get("templates") or [] if t.get("id") != rule["template_id"]]
                if text:
                    templates.append({**original, "subject": title or original["subject"], "body": text})
                notif_config["templates"] = templates
            # The event page shows this text as it is, so fill the name in here.
            switch["custom_message"] = text.replace("{tournament_name}", tournament.name) or None
        tournament.config = config
        tournament.save(update_fields=["config"])
        return cls.get_notifications_dashboard(tournament)

    @staticmethod
    def _default_templates():
        """Default notification templates."""
        return [
            {
                "id": "registration_open",
                "name": "Registration Open",
                "subject": "Registration is now open",
                "body": "Registration for {tournament_name} is now open — sign up before spots fill.",
                "trigger": "registration_open",
                "enabled": True,
            },
            {
                "id": "registrations_closed",
                "name": "Registration Closed",
                "subject": "Registration is now closed",
                "body": "Registration for {tournament_name} is now closed.",
                "trigger": "registrations_closed",
                "enabled": True,
            },
            {
                "id": "tournament_completed",
                "name": "Tournament Completed",
                "subject": "Tournament Complete",
                "body": "All matches in {tournament_name} have concluded. Final standings are available.",
                "trigger": "tournament_completed",
                "enabled": True,
            },
            {
                "id": "match_ready",
                "name": "Match Reminder",
                "subject": "Your match is starting soon",
                "body": "Your match is starting soon in {tournament_name}. Be ready to play.",
                "trigger": "match_ready",
                "enabled": True,
            },
            {
                "id": "match_reminder_1h",
                "name": "Match Reminder (1 Hour)",
                "subject": "Your match starts in about 1 hour",
                "body": "Your match in {tournament_name} starts in about 1 hour. Open the Hub to confirm lobby details and be ready.",
                "trigger": "match_reminder_1h",
                "enabled": True,
            },
            {
                "id": "match_reminder_20m",
                "name": "Match Reminder (20 Minutes)",
                "subject": "Your match starts in about 20 minutes",
                "body": "Your match in {tournament_name} starts in about 20 minutes. Join your match lobby and prepare to start.",
                "trigger": "match_reminder_20m",
                "enabled": True,
            },
            {
                "id": "checkin_reminder",
                "name": "Check-in Reminder",
                "subject": "Check-in is open",
                "body": "Check-in for {tournament_name} is now open. Please check in before it closes.",
                "trigger": "checkin_open",
                "enabled": True,
            },
            {
                "id": "match_result",
                "name": "Match Result",
                "subject": "Match result recorded",
                "body": "Your match result in {tournament_name} has been recorded: {result}.",
                "trigger": "match_complete",
                "enabled": True,
            },
            {
                "id": "tournament_update",
                "name": "Tournament Update",
                "subject": "Tournament Update",
                "body": "{message}",
                "trigger": "manual",
                "enabled": True,
            },
            {
                "id": "round_start",
                "name": "Round Start",
                "subject": "New round starting",
                "body": "Round {round_number} of {tournament_name} is starting. Check your match.",
                "trigger": "round_start",
                "enabled": True,
            },
            {
                "id": "bracket_generated",
                "name": "Bracket Generated",
                "subject": "Bracket is Ready!",
                "body": "The bracket for {tournament_name} has been generated. Check your matchups!",
                "trigger": "bracket_generated",
                "enabled": True,
            },
            {
                "id": "bracket_published",
                "name": "Bracket Published",
                "subject": "Bracket Published",
                "body": "The bracket for {tournament_name} has been published. View it now on the tournament hub.",
                "trigger": "bracket_published",
                "enabled": True,
            },
            {
                "id": "group_draw_completed",
                "name": "Group Draw Completed",
                "subject": "Group Draw Completed",
                "body": "The groups have been drawn for {tournament_name}. Check your group assignment.",
                "trigger": "group_draw_completed",
                "enabled": True,
            },
            {
                "id": "schedule_generated",
                "name": "Schedule Generated",
                "subject": "Match schedule is live",
                "body": "The match schedule is live for {tournament_name}. Check your upcoming match times.",
                "trigger": "schedule_generated",
                "enabled": True,
            },
            {
                "id": "checkin_closed",
                "name": "Check-in Closed",
                "subject": "Check-in has closed",
                "body": "Check-in for {tournament_name} is now closed.",
                "trigger": "checkin_closed",
                "enabled": True,
            },
            {
                "id": "match_reschedule_proposed",
                "name": "Match Reschedule Proposed",
                "subject": "A new match time was proposed",
                "body": "A participant proposed a new time for your match in {tournament_name}. Review and accept or reject from the Hub.",
                "trigger": "match_reschedule_proposed",
                "enabled": True,
            },
            {
                "id": "match_reschedule_accepted",
                "name": "Match Reschedule Accepted",
                "subject": "Match reschedule accepted",
                "body": "A new match time has been accepted in {tournament_name}. Check your updated schedule in the Hub.",
                "trigger": "match_reschedule_accepted",
                "enabled": True,
            },
            {
                "id": "match_reschedule_rejected",
                "name": "Match Reschedule Rejected",
                "subject": "Match reschedule request rejected",
                "body": "Your proposed match time in {tournament_name} was rejected. Review details and coordinate a new proposal.",
                "trigger": "match_reschedule_rejected",
                "enabled": True,
            },
        ]

    @staticmethod
    def _default_auto_rules():
        """Default auto-notification rules."""
        return [
            {"id": "auto_registration_open", "event": "registration_open", "template_id": "registration_open", "enabled": True},
            {"id": "auto_registrations_closed", "event": "registrations_closed", "template_id": "registrations_closed", "enabled": True},
            {"id": "auto_checkin_open", "event": "checkin_open", "template_id": "checkin_reminder", "enabled": True},
            {"id": "auto_checkin_closed", "event": "checkin_closed", "template_id": "checkin_closed", "enabled": True},
            {"id": "auto_match_ready", "event": "match_ready", "template_id": "match_ready", "enabled": True},
            {"id": "auto_match_reminder_1h", "event": "match_reminder_1h", "template_id": "match_reminder_1h", "enabled": True},
            {"id": "auto_match_reminder_20m", "event": "match_reminder_20m", "template_id": "match_reminder_20m", "enabled": True},
            {"id": "auto_match_complete", "event": "match_complete", "template_id": "match_result", "enabled": True},
            {"id": "auto_round_start", "event": "round_start", "template_id": "round_start", "enabled": True},
            {"id": "auto_bracket_generated", "event": "bracket_generated", "template_id": "bracket_generated", "enabled": True},
            {"id": "auto_bracket_published", "event": "bracket_published", "template_id": "bracket_published", "enabled": True},
            {"id": "auto_group_draw", "event": "group_draw_completed", "template_id": "group_draw_completed", "enabled": True},
            {"id": "auto_schedule_generated", "event": "schedule_generated", "template_id": "schedule_generated", "enabled": True},
            {"id": "auto_tournament_completed", "event": "tournament_completed", "template_id": "tournament_completed", "enabled": True},
            {"id": "auto_match_reschedule_proposed", "event": "match_reschedule_proposed", "template_id": "match_reschedule_proposed", "enabled": True},
            {"id": "auto_match_reschedule_accepted", "event": "match_reschedule_accepted", "template_id": "match_reschedule_accepted", "enabled": True},
            {"id": "auto_match_reschedule_rejected", "event": "match_reschedule_rejected", "template_id": "match_reschedule_rejected", "enabled": True},
        ]

    @staticmethod
    def send_notification(tournament: Tournament, data: dict) -> dict:
        """Send an immediate notification to participants."""
        from apps.tournaments.models.registration import Registration
        from apps.tournaments.services.notification_service import TournamentNotificationService

        config = tournament.config or {}
        notif_config = config.get("notifications", {})

        template_id = data.get("template_id")
        subject = data.get("subject", "")
        body = data.get("body", "")
        target = data.get("target", "all")  # "all" players in the event, or a list of user ids
        event_name = str(data.get("event") or "tournament_update")
        notification_url = data.get("url") or f"/tournaments/{tournament.slug}/hub/"
        force_email = bool(data.get("force_email", False))
        dedupe = bool(data.get("dedupe", False))
        email_template = data.get("email_template") or "notifications/email/tournament_update.html"
        email_subject = data.get("email_subject") or subject
        email_cta_label = data.get("email_cta_label") or "View Tournament Hub"
        context_values = data.get("context") if isinstance(data.get("context"), dict) else {}
        extra_email_ctx = data.get("email_ctx") if isinstance(data.get("email_ctx"), dict) else {}

        # Determine template
        if template_id:
            templates = notif_config.get("templates", [])
            tmpl = next((t for t in templates if t["id"] == template_id), None)
            if tmpl:
                subject = subject or tmpl["subject"]
                body = body or tmpl["body"]
                email_subject = email_subject or tmpl["subject"]

        # Replace placeholders
        placeholders = {
            "tournament_name": tournament.name,
            "event_name": event_name.replace("_", " ").title(),
            **context_values,
        }
        for key, value in placeholders.items():
            body = body.replace("{" + key + "}", str(value))
            subject = subject.replace("{" + key + "}", str(value))

        email_subject = (email_subject or subject).replace("{tournament_name}", tournament.name)

        recipient_users_qs = User.objects.none()
        if target and target != "all":
            if isinstance(target, list):
                recipient_users_qs = User.objects.filter(id__in=target)
        else:
            recipient_users_qs = User.objects.filter(id__in=TournamentNotificationService.player_ids(
                Registration.objects.filter(tournament=tournament, status__in=["confirmed", "auto_approved"], is_deleted=False)
            ))

        recipient_users = list(recipient_users_qs.distinct())
        recipient_count = len(recipient_users)

        # Log the notification
        log = notif_config.get("log", [])
        entry = {
            "id": f"notif-{uuid.uuid4().hex[:8]}",
            "event": event_name,
            "subject": subject,
            "body": body[:200],
            "url": notification_url,
            "target": str(target),
            "recipient_count": recipient_count,
            "sent_at": timezone.now().isoformat(),
            "status": "sent",
        }
        log.append(entry)
        notif_config["log"] = log[-200:]  # Keep last 200
        config["notifications"] = notif_config
        tournament.config = config
        tournament.save(update_fields=["config"])

        # ── Dispatch to real notification system ──
        channels = notif_config.get("channels", {})
        strict = bool(data.get("strict", False))
        try:
            from apps.notifications.services import emit as notify_emit

            if recipient_users:
                emit_kwargs = {
                    "title": subject,
                    "body": body,
                    "event": event_name,
                    "tournament": tournament,
                    "url": notification_url,
                    "dedupe": dedupe,
                }
                # Only include email params if email channel is enabled
                if channels.get("email", False) or force_email:
                    emit_kwargs["email_subject"] = email_subject
                    emit_kwargs["email_template"] = email_template
                    emit_kwargs["email_ctx"] = {
                        "tournament_name": tournament.name,
                        "subject": subject,
                        "body": body,
                        "event_name": event_name.replace("_", " ").title(),
                        "cta_url": notification_url,
                        "cta_label": email_cta_label,
                        "generated_at": timezone.now(),
                        **extra_email_ctx,
                    }
                emit_result = notify_emit(recipient_users, **emit_kwargs)
                entry["delivery"] = {
                    "created": getattr(emit_result, "created", 0),
                    "skipped": getattr(emit_result, "skipped", 0),
                    "email_sent": getattr(emit_result, "email_sent", 0),
                    "email_failed": getattr(emit_result, "email_failed", 0),
                }
                logger.info("Dispatched notification '%s' to %d users via emit()", subject, len(recipient_users))
        except Exception as e:
            logger.warning("Failed to dispatch via emit(): %s", e)
            if strict:  # callers that retry (reminder sweep) must see the failure
                raise

        # ── Also dispatch to Discord webhook (announcements) ──
        try:
            from apps.tournaments.services.discord_webhook import DiscordWebhookService
            DiscordWebhookService.send_event_async(tournament, event_name, {
                'subject': subject,
                'body': body,
                'url': notification_url,
            })
        except Exception as e:
            logger.warning("Discord webhook dispatch failed for announcement: %s", e)

        return entry

    @classmethod
    def save_email(cls, tournament: Tournament, enabled: bool) -> dict:
        """Send the automatic messages by email too."""
        config = tournament.config or {}
        config.setdefault("notifications", {}).setdefault("channels", {})["email"] = enabled
        tournament.config = config
        tournament.save(update_fields=["config"])
        return cls.get_notifications_dashboard(tournament)

    @classmethod
    def fire_auto_event(cls, tournament: Tournament, event: str, context: dict = None):
        """
        Fire an auto-notification if a matching enabled rule exists for the event.

        Called by bracket/group/checkin services when key events occur:
          - bracket_generated, bracket_published
          - checkin_open, checkin_closed
          - match_ready, match_complete
          - round_start, group_draw_completed
          - tournament_live

        Args:
            tournament: The tournament instance
            event: Event identifier string (e.g., "bracket_generated")
            context: Optional dict with template placeholders (round_number, result, etc.)
        """
        try:
            # The caller's instance may predate the event (e.g. the playoff draw stamps the
            # current stage); this method saves the whole config, so start from the stored one.
            tournament.refresh_from_db(fields=["config"])
            config = tournament.config or {}
            notif_config = config.get("notifications", {})

            # Respect organizer's announcement_automation toggle
            auto_config = config.get("announcement_automation", {})
            if not auto_config.get(event, {}).get("enabled", True):
                return  # Disabled by organizer in Automation Control Center

            # Get auto-rules/templates and backfill missing defaults for legacy configs.
            default_rules = cls._default_auto_rules()
            stored_rules = notif_config.get("auto_rules") or []
            if stored_rules:
                existing_events = {str(r.get("event")) for r in stored_rules}
                auto_rules = list(stored_rules) + [
                    r for r in default_rules
                    if str(r.get("event")) not in existing_events
                ]
            else:
                auto_rules = default_rules

            default_templates = cls._default_templates()
            stored_templates = notif_config.get("templates") or []
            if stored_templates:
                existing_template_ids = {str(t.get("id")) for t in stored_templates}
                templates = list(stored_templates) + [
                    t for t in default_templates
                    if str(t.get("id")) not in existing_template_ids
                ]
            else:
                templates = default_templates

            # Find matching enabled rule for this event
            matching_rules = [r for r in auto_rules if r.get("event") == event and r.get("enabled", True)]
            if not matching_rules:
                return  # No rule for this event, skip silently

            ctx = dict(context or {})
            strict = bool(ctx.pop("strict", False))
            target_user_ids = ctx.pop("target_user_ids", None)
            target_override = ctx.pop("target", None)
            target = target_user_ids if isinstance(target_user_ids, list) else target_override
            if target is None:
                target = "all"

            force_email = bool(ctx.pop("force_email", False))
            dedupe = bool(ctx.pop("dedupe", False))
            notification_url = ctx.pop("url", f"/tournaments/{tournament.slug}/hub/")
            email_template = ctx.pop("email_template", "notifications/email/tournament_update.html")
            email_cta_label = ctx.pop("email_cta_label", "View Tournament Hub")
            email_ctx = ctx.pop("email_ctx", {})
            if not isinstance(email_ctx, dict):
                email_ctx = {}

            # Explicit empty audience means do not dispatch this event.
            if isinstance(target, list) and not target:
                return

            sent_subject = ""
            sent_body = ""
            delivery = {"created": 0, "skipped": 0, "email_sent": 0, "email_failed": 0}
            for rule in matching_rules:
                template_id = rule.get("template_id")
                tmpl = next((t for t in templates if t.get("id") == template_id and t.get("enabled", True)), None)

                subject = ""
                body = ""
                if tmpl:
                    subject = tmpl.get("subject", "")
                    body = tmpl.get("body", "")
                else:
                    # No template — use event as subject
                    subject = event.replace("_", " ").title()
                    body = f"{tournament.name}: {subject}"

                # Replace common placeholders
                body = body.replace("{tournament_name}", tournament.name)
                subject = subject.replace("{tournament_name}", tournament.name)
                for key, val in ctx.items():
                    body = body.replace("{" + key + "}", str(val))
                    subject = subject.replace("{" + key + "}", str(val))

                entry = cls.send_notification(tournament, {
                    "event": event,
                    "subject": subject,
                    "body": body,
                    "target": target,
                    "url": notification_url,
                    "force_email": force_email,
                    "dedupe": dedupe,
                    "strict": strict,
                    "email_template": email_template,
                    "email_cta_label": email_cta_label,
                    "context": ctx,
                    "email_ctx": {
                        **email_ctx,
                        "notification_rule": rule.get("id", ""),
                    },
                })
                for key, value in (entry.get("delivery") or {}).items():
                    delivery[key] = delivery.get(key, 0) + (value or 0)
                sent_subject = subject
                sent_body = body
                logger.info("Auto-notification fired: event=%s, template=%s for %s", event, template_id, tournament.slug)

            # ── Also dispatch to Discord webhook async (if configured) ──
            try:
                from apps.tournaments.services.discord_webhook import DiscordWebhookService
                discord_ctx = dict(ctx) if ctx else {}
                discord_ctx['subject'] = sent_subject if 'subject' not in discord_ctx else discord_ctx['subject']
                discord_ctx['body'] = sent_body if 'body' not in discord_ctx else discord_ctx['body']
                discord_ctx['url'] = notification_url if 'url' not in discord_ctx else discord_ctx['url']
                DiscordWebhookService.send_event_async(tournament, event, discord_ctx)
            except Exception as discord_err:
                logger.warning("Discord webhook dispatch failed for %s/%s: %s", tournament.slug, event, discord_err)

            # Strict callers get what was persisted/attempted (None = disabled or nothing to send).
            return delivery if strict else None
        except Exception as e:
            logger.warning("Auto-notification fire_auto_event error for %s/%s: %s", tournament.slug, event, e)
            if (context or {}).get("strict"):
                raise
