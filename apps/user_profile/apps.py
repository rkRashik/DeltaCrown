import logging
import os
from django.apps import AppConfig

logger = logging.getLogger(__name__)


class UserProfileConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.user_profile"

    def ready(self):
        from . import checks  # noqa: F401  (registers system checks)
        from django.contrib.auth.signals import user_logged_in
        from .session_registry import remember_session
        user_logged_in.connect(remember_session, dispatch_uid="user_profile_remember_session")

        if os.environ.get("DELTA_MINIMAL_TEST_APPS") == "1":
            return

        # Skip during migrations
        import sys
        if 'migrate' in sys.argv or 'makemigrations' in sys.argv:
            return
        
        # NEW: Register event handlers
        try:
            from .events import register_user_profile_event_handlers
            register_user_profile_event_handlers()
            logger.debug("User profile event handlers registered")
        except Exception as e:
            logger.error(f"❌ Failed to register user profile event handlers: {e}")
        
        # LEGACY: Keep old signals during migration
        try:
            import apps.user_profile.signals  # noqa
            logger.debug("User profile signals registered")
        except Exception as e:
            logger.error(f"❌ Failed to register signals: {e}")
