"""Roster room check for the paths that put a person on a team.

Players and substitutes count against the game's maximum roster size (GameRosterConfig.max_roster_size). Coaches,
analysts, managers and scouts do not take a roster slot. The check is off until TEAM_ROSTER_CAP_ENFORCED is true, so it
can be rolled out after existing over-limit teams have been reviewed (see `roster_overflow_report`).
"""
from django.conf import settings

from apps.organizations.choices import MembershipRole, MembershipStatus

_PLAYER_ROLES = (MembershipRole.PLAYER, MembershipRole.SUBSTITUTE)


def _config(team):
    from apps.games.models.roster_config import GameRosterConfig

    return GameRosterConfig.objects.filter(game_id=team.game_id).first()


def player_count(team):
    return team.vnext_memberships.filter(status=MembershipStatus.ACTIVE, role__in=_PLAYER_ROLES).count()


def roster_full_message(team, role=MembershipRole.PLAYER):
    """A short reason when `team` has no room for one more `role`, else None. Always None while the flag is off."""
    if not getattr(settings, "TEAM_ROSTER_CAP_ENFORCED", False) or role not in _PLAYER_ROLES:
        return None
    cfg = _config(team)
    if cfg is None or player_count(team) < cfg.max_roster_size:
        return None
    return f"This roster is full ({cfg.max_roster_size} players for this game)."


def roster_locked_message(team, user=None):
    """A short reason when the owner has locked the roster and `user` may not bypass it, else None.

    Only the people who can toggle the lock (the team creator or a superuser) can change a locked roster.
    """
    if not getattr(team, "roster_locked", False):
        return None
    if user is not None and (getattr(user, "is_superuser", False) or team.created_by_id == getattr(user, "id", None)):
        return None
    return "The roster is locked. The team owner can unlock it in Settings."


def roster_overflow_report():
    """Teams already over their game's limit, as (team, players, limit). Read-only; run before enabling the flag."""
    from apps.organizations.models import Team
    from apps.organizations.choices import TeamStatus

    rows = []
    for team in Team.objects.filter(status=TeamStatus.ACTIVE):
        cfg = _config(team)
        if cfg is None:
            continue
        n = player_count(team)
        if n > cfg.max_roster_size:
            rows.append((team, n, cfg.max_roster_size))
    return rows
