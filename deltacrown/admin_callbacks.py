"""
DeltaCrown Admin Callbacks — Phase 2

Provides:
- environment_callback: Status badge in admin top-bar (DEV / STAGING / PROD)
- environment_title: Prefix for page title in non-production environments
- _needs_action: review queues for the OwnLobby Control overview
"""

import os

from django.urls import reverse


# ---------------------------------------------------------------------------
# Environment badge
# ---------------------------------------------------------------------------
def environment_callback(request):
    """Return environment name for the top-bar badge."""
    env = os.getenv("DJANGO_ENV", "development").lower()
    mapping = {
        "production": "Production",
        "staging": "Staging",
        "development": "Development",
    }
    return mapping.get(env, env.title())


def environment_title(request):
    """Return prefix for the browser tab title in non-production envs."""
    env = os.getenv("DJANGO_ENV", "development").lower()
    if env == "production":
        return None
    return env.upper()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _needs_action(pending_registrations, user=None):
    """Review queues that need a person, with counts and a link to the Control section that works them.

    Empty queues are left out; with ``user``, so are queues that person may not open.
    """
    from apps.staffconsole.sections import BY_KEY

    def queue(label, detail, icon, count_fn, key, query="", perm=None):
        perm = perm or BY_KEY[key].perm
        if user is not None and not (user.is_superuser if perm == "superuser" else user.has_perm(perm)):
            return None
        try:
            count = count_fn()
            if not count:
                return None
            url = reverse("control:section", args=[key]) if key in BY_KEY else reverse(key)
            return {"label": label, "detail": detail, "icon": icon, "count": count, "url": url + query}
        except Exception:  # an app or table missing in this environment must not break the overview
            return None

    def model(path):
        from django.apps import apps as django_apps
        return django_apps.get_model(path)

    rows = [
        queue("Registrations to review", "Signed up and waiting for a decision", "how_to_reg",
              lambda: pending_registrations, "registrations"),
        queue("Payments to verify", "Entry fees sent by bKash, Nagad or bank", "payments",
              lambda: model("tournaments.Payment").objects.filter(status__in=["pending", "submitted"]).count(), "payments"),
        queue("Open disputes", "Players disagree on a match result", "gavel",
              lambda: model("tournaments.DisputeRecord").objects.filter(status__in=["open", "under_review", "escalated"]).count(),
              "disputes"),
        queue("Withdrawals to approve", "Coins players want paid out", "account_balance_wallet",
              lambda: model("economy.WithdrawalRequest").objects.filter(status="pending").count(),
              "economy:fortress_dashboard", perm="superuser"),  # payouts are worked in Fortress, super admin only
        queue("Reports to review", "Players reported for abuse or cheating", "flag",
              lambda: model("moderation.AbuseReport").objects.filter(state="open").count(), "reports"),
        queue("Organizations asking for verification", "Waiting for the verified badge", "verified",
              lambda: model("organizations.Organization").objects.filter(
                  is_verified=False, profile__verification_requested_at__isnull=False).count(),
              "organizations", "?is_verified=False"),
        queue("Identity checks", "Players who sent ID for verification", "badge",
              lambda: model("user_profile.VerificationRecord").objects.filter(status="pending").count(), "identity"),
        queue("Accounts scheduled for deletion", "Deleted automatically after 14 days unless cancelled", "person_remove",
              lambda: model("accounts.AccountDeletionRequest").objects.filter(status="SCHEDULED").count(), "deletions"),
    ]
    return [row for row in rows if row]
