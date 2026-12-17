"""Read-only audit of OwnLobby account identities and potential email duplicates.

Strictly non-destructive: never merges, modifies, or deletes any accounts.
"""
from __future__ import annotations

import json
from collections import defaultdict

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db.models.functions import Lower

from apps.accounts.models import GoogleIdentity

User = get_user_model()


class Command(BaseCommand):
    help = "Read-only audit of duplicate emails, case variants, and Google identity links."

    def add_arguments(self, parser):
        parser.add_argument("--json", action="store_true", dest="as_json", help="Output report as JSON.")

    def handle(self, *args, **options):
        by_lower = defaultdict(list)
        non_normalized = []
        google_linked_ids = set(GoogleIdentity.objects.values_list("user_id", flat=True))

        for u in User.objects.annotate(email_lc=Lower("email")).order_by("id"):
            raw = u.email or ""
            norm = raw.strip().lower()
            if raw != norm:
                non_normalized.append({"id": u.id, "username": u.username})
            if norm:
                by_lower[norm].append(
                    {
                        "id": u.id,
                        "username": u.username,
                        "is_active": u.is_active,
                        "is_verified": u.is_verified,
                        "has_password": u.has_usable_password(),
                        "has_google": u.id in google_linked_ids,
                    }
                )

        duplicate_groups = [
            {"count": len(rows), "accounts": rows}
            for rows in by_lower.values()
            if len(rows) > 1
        ]
        summary = {
            "total_users": User.objects.count(),
            "google_identities": len(google_linked_ids),
            "duplicate_email_groups": len(duplicate_groups),
            "non_normalized_emails": len(non_normalized),
            "duplicates": duplicate_groups,
        }
        if options["as_json"]:
            self.stdout.write(json.dumps(summary, indent=2))
            return

        self.stdout.write(
            f"Users: {summary['total_users']} | GoogleIdentity: {summary['google_identities']} | "
            f"Case-insensitive duplicate email groups: {summary['duplicate_email_groups']} | "
            f"Non-normalized emails: {summary['non_normalized_emails']}"
        )
        for group in duplicate_groups:
            ids = ", ".join(f"id={a['id']}({a['username']}, active={a['is_active']}, google={a['has_google']})" for a in group["accounts"])
            self.stdout.write(self.style.WARNING(f"  DUPLICATE GROUP ({group['count']}): {ids}"))
