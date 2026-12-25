from django.apps import AppConfig
from django.conf import settings
from django.contrib.auth.signals import user_logged_in

STAFF_SESSION_SECONDS = 12 * 60 * 60


def _short_staff_session(sender, request, user, **kwargs):
    """Staff sessions end 12 hours after sign-in, so a forgotten browser does not stay in Control for weeks."""
    if user.is_staff and hasattr(request, "session"):
        request.session.set_expiry(getattr(settings, "STAFF_SESSION_SECONDS", STAFF_SESSION_SECONDS))


class StaffConsoleConfig(AppConfig):
    name = "apps.staffconsole"
    verbose_name = "OwnLobby Control"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        user_logged_in.connect(_short_staff_session, dispatch_uid="control_short_staff_session")
