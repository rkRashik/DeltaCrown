"""Organizer-created, revocable Quick Join link for one tournament (CL-02)."""
import secrets

from django.conf import settings
from django.db import models
from django.db.models import F
from django.utils import timezone


def _new_token() -> str:
    return secrets.token_urlsafe(9)  # 12 URL-safe chars, ~72 bits


class TournamentJoinLink(models.Model):
    """A shareable shortcut into a tournament's registration.

    The token is stored as-is: the link is meant to be posted in group chats and
    only opens the registration path (sign-in and eligibility still apply).
    Revoke it to stop it working.
    """

    tournament = models.ForeignKey(
        'tournaments.Tournament', on_delete=models.CASCADE, related_name='join_links',
    )
    token = models.CharField(max_length=32, unique=True, default=_new_token, editable=False)
    label = models.CharField(max_length=80, blank=True, help_text="Where this link is shared, e.g. 'Messenger group'")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    join_count = models.PositiveIntegerField(default=0, help_text="Registrations completed through this link")

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f"JoinLink<{self.tournament_id}:{self.label or self.token[:4]}>"

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None and (self.expires_at is None or timezone.now() < self.expires_at)

    def revoke(self) -> None:
        if self.revoked_at is None:
            self.revoked_at = timezone.now()
            self.save(update_fields=['revoked_at'])

    def record_join(self) -> None:
        TournamentJoinLink.objects.filter(pk=self.pk).update(join_count=F('join_count') + 1)
