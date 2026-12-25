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
    """Review queues that need a person, with counts and a link to the filtered list.

    Empty queues are left out; with ``user``, so are queues that person may not view.
    """

    def queue(label, detail, icon, count_fn, url_name, query=''):
        if user is not None:
            from django.apps import apps as django_apps
            # admin:<app_label>_<model>_changelist -> that model's view permission (longest label wins: user_profile over user)
            app_model = url_name[len("admin:"):-len("_changelist")]
            app_label = max((c.label for c in django_apps.get_app_configs() if app_model.startswith(c.label + "_")), key=len, default="")
            if not app_label or not user.has_perm(f"{app_label}.view_{app_model[len(app_label) + 1:]}"):
                return None
        try:
            count = count_fn()
            if not count:
                return None
            return {"label": label, "detail": detail, "icon": icon, "count": count, "url": reverse(url_name) + query}
        except Exception:  # an app or table missing in this environment must not break the dashboard
            return None

    def model(path):
        from django.apps import apps as django_apps
        return django_apps.get_model(path)

    rows = [
        queue("Registrations to review", "Signed up and waiting for a decision", "how_to_reg",
              lambda: pending_registrations, "admin:tournaments_registration_changelist",
              "?status__in=pending,submitted,needs_review,payment_submitted"),
        queue("Payments to verify", "Entry fees sent by bKash, Nagad or bank", "payments",
              lambda: model("tournaments.PaymentVerification").objects.filter(status="pending").count(),
              "admin:tournaments_paymentverification_changelist", "?status__exact=pending"),
        queue("Open disputes", "Players disagree on a match result", "gavel",
              lambda: model("tournaments.DisputeRecord").objects.filter(status__in=["open", "under_review", "escalated"]).count(),
              "admin:tournaments_disputerecord_changelist", "?status__in=open,under_review,escalated"),
        queue("Withdrawals to approve", "Coins players want paid out", "account_balance_wallet",
              lambda: model("economy.WithdrawalRequest").objects.filter(status="pending").count(),
              "admin:economy_withdrawalrequest_changelist", "?status__exact=pending"),
        queue("Reports to review", "Players reported for abuse or cheating", "flag",
              lambda: model("moderation.AbuseReport").objects.filter(state="open").count(),
              "admin:moderation_abusereport_changelist", "?state__exact=open"),
        queue("Organizations asking for verification", "Waiting for the verified badge", "verified",
              lambda: model("organizations.Organization").objects.filter(
                  is_verified=False, profile__verification_requested_at__isnull=False).count(),
              "admin:organizations_organization_changelist", "?is_verified__exact=0&profile__verification_requested_at__isempty=0"),
        queue("Identity checks", "Players who sent ID for verification", "badge",
              lambda: model("user_profile.UserProfile").objects.filter(kyc_status="pending").count(),
              "admin:user_profile_userprofile_changelist", "?kyc_status__exact=pending"),
        queue("Accounts scheduled for deletion", "Deleted automatically after 14 days unless cancelled", "person_remove",
              lambda: model("accounts.AccountDeletionRequest").objects.filter(status="SCHEDULED").count(),
              "admin:accounts_accountdeletionrequest_changelist", "?status__exact=SCHEDULED"),
    ]
    return [row for row in rows if row]
