"""Community competition operations (CL-03): the frozen pool draw and in-game Custom Tournament rooms."""
from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

ROOM_LIFETIME = timedelta(hours=168)  # eFootball Custom Tournament schedule expiry


class PoolDraw(models.Model):
    """One auditable draw: who was in the roster, the seed, and where everyone landed.

    Frozen once made. A re-draw first stamps ``reset_*`` on the old row (kept for audit), so at most
    one active draw exists per tournament.
    """

    tournament = models.ForeignKey('tournaments.Tournament', on_delete=models.CASCADE, related_name='pool_draws')
    seed = models.CharField(max_length=64)
    algorithm = models.CharField(max_length=32)
    pool_size = models.PositiveSmallIntegerField()
    roster = models.JSONField(default=list, help_text='Confirmed participants at draw time: [{id, name, registration_id}]')
    roster_hash = models.CharField(max_length=64)
    pools = models.JSONField(default=dict, help_text='{"A": [participant_id, ...], ...} in draw order')
    pairings = models.JSONField(default=dict, blank=True, help_text='Imported in-game pairs per block: {"A": [[p, q], ...]}')
    drawn_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    drawn_at = models.DateTimeField(auto_now_add=True)
    reset_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    reset_at = models.DateTimeField(null=True, blank=True)
    reset_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = 'tournament_pool_draw'
        ordering = ['-drawn_at']
        constraints = [
            models.UniqueConstraint(fields=['tournament'], condition=Q(reset_at__isnull=True), name='one_active_pool_draw'),
        ]

    def __str__(self):
        return f'Draw {self.pk} for tournament {self.tournament_id}'


class ExternalRoom(models.Model):
    """The in-game Custom Tournament behind one block (a pool, or an external final stage).

    The password is shown only to that block's participants and tournament staff.
    """

    tournament = models.ForeignKey('tournaments.Tournament', on_delete=models.CASCADE, related_name='external_rooms')
    block = models.CharField(max_length=16, help_text='Pool label (A, B, ...) or FINAL')
    game_tournament_id = models.CharField(max_length=32, blank=True)
    password = models.CharField(max_length=8, blank=True, validators=[RegexValidator(r'^\d{0,8}$', 'Up to 8 digits.')])
    opened_at = models.DateTimeField(null=True, blank=True, help_text='When the organizer created it in game')
    game_settings = models.JSONField(default=dict, blank=True, help_text='Organizer-entered in-game settings (not synced)')
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tournament_external_room'
        constraints = [models.UniqueConstraint(fields=['tournament', 'block'], name='one_room_per_block')]

    def __str__(self):
        return f'{self.block} room for tournament {self.tournament_id}'

    @property
    def expires_at(self):
        return self.opened_at + ROOM_LIFETIME if self.opened_at else None
