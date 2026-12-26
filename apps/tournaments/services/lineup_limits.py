"""How many players a team brings to one event: the game's sizes, with the organizer's own numbers on top."""
from apps.games.services import game_service


def lineup_limits(tournament) -> dict:
    limits = game_service.get_roster_limits(tournament.game)
    own = (tournament.config or {}).get("rosters") or {}
    # Only the organizer's own lowest number is a rule for the whole lineup; the game's one is about starters.
    limits["min_players"] = int(own.get("min_roster_size") or limits["min_team_size"])
    limits["min_team_size"] = min(limits["min_team_size"], limits["min_players"])
    if own.get("max_roster_size"):
        limits["max_roster_size"] = int(own["max_roster_size"])
    if own.get("max_subs") is not None:
        limits["max_substitutes"] = int(own["max_subs"])
    if own.get("allow_subs") is False:
        limits["max_substitutes"] = 0
    return limits


def lineup_problem(tournament, starters: int, substitutes: int) -> str:
    """Why this lineup cannot enter, in words for the captain. Empty when it is fine."""
    limits, players = lineup_limits(tournament), starters + substitutes
    if starters < limits["min_team_size"]:
        return f"This event needs at least {limits['min_team_size']} starters. You have {starters}."
    if starters > limits["max_team_size"]:
        return f"This event allows {limits['max_team_size']} starters. You have {starters}. Move the others to substitute or to not playing."
    if players < limits["min_players"]:
        return f"This event needs at least {limits['min_players']} players. You have {players}."
    if players > limits["max_roster_size"]:
        return f"This event allows {limits['max_roster_size']} players in a team. You have {players}. Move the others to not playing."
    if substitutes > limits["max_substitutes"]:
        return f"This event allows {limits['max_substitutes']} substitutes. You have {substitutes}. Move the others to not playing."
    return ""
