"""Public draw identities shared by setup, broadcast and finalized groups."""

from django.utils.dateparse import parse_datetime

from apps.organizations.models import Team
from apps.tournaments.models import Registration


def draw_identity(user, team):
    if team:
        logo = team.get_effective_logo_url()
        return {"name": team.name, "display_name": team.name, "avatar_url": getattr(logo, "url", logo) or ""}
    if user:
        profile = getattr(user, "profile", None)
        name = getattr(profile, "display_name", None) or user.get_full_name() or user.username
        return {"name": name, "display_name": name, "avatar_url": (profile.get_avatar_url("icon") or "") if profile else ""}
    return {"name": "", "display_name": "", "avatar_url": ""}


def draw_participants(tournament_id):
    rows = list(Registration.objects.filter(
        tournament_id=tournament_id,
        status=Registration.CONFIRMED,
        is_deleted=False,
    ).select_related("user", "user__profile"))
    teams = Team.objects.in_bulk({row.team_id for row in rows if row.team_id})
    participants = []
    for row in rows:
        team = teams.get(row.team_id)
        identity = draw_identity(None if row.team_id else row.user, team)
        if not identity["name"]:
            fallback = f"Team {row.team_id}" if row.team_id else f"Registration {row.registration_number}"
            identity.update(name=fallback, display_name=fallback)
        participants.append({
            **identity,
            "registration_id": row.id,
            "user_id": row.team_id or row.user_id or row.id,
            "organization_id": getattr(team, "organization_id", None),
        })
    return participants


def scheduled_draw_at(tournament):
    value = (tournament.config or {}).get("live_draw_starts_at")
    if not isinstance(value, str):
        return None
    try:
        parsed = parse_datetime(value)
    except ValueError:
        return None
    return parsed if parsed and parsed.tzinfo is not None else None
