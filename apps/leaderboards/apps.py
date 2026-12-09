"""
Leaderboards App Configuration
Phase E: Public Leaderboards API
Phase F: Leaderboard Ranking Engine Optimization
Phase 8, Epic 8.2: User Stats Service (Event Handlers)
"""
from django.apps import AppConfig


class LeaderboardsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.leaderboards"
    verbose_name = "Leaderboards"
    
    def ready(self):
        """Import event handlers when app is ready."""
        # Import event handlers to register them with EventBus
        import apps.leaderboards.event_handlers  # noqa: F401

        # Player history and stats follow every finished solo match (idempotent, correction-safe).
        from django.db.models.signals import post_save
        from apps.leaderboards.solo_projector import on_match_saved
        from apps.tournaments.models import Match
        post_save.connect(on_match_saved, sender=Match, dispatch_uid='leaderboards_solo_projector')
