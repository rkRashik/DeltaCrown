"""
Moderation App Configuration
"""
from django.apps import AppConfig


class ModerationConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.moderation'
    verbose_name = 'Moderation'
    
    def ready(self):
        from django.contrib.auth.signals import user_logged_in

        from .blocking import refuse_blocked_sign_in
        user_logged_in.connect(refuse_blocked_sign_in, dispatch_uid="moderation_refuse_blocked_sign_in")
