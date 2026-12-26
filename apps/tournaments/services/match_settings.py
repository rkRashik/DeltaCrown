"""In-game settings an organizer can fix for every match. Players read them in the match room."""

# game slug -> (key, label, type, example). Keys are stored in ``match_settings["values"]``.
_FOOTBALL = [
    ("match_type", "Match type", "text", "Friendly match"),
    ("match_time", "Match time in minutes", "number", "10"),
    ("substitutions", "Substitutions", "text", "5"),
    ("condition_home", "Player condition, home", "text", "Normal"),
    ("condition_away", "Player condition, away", "text", "Normal"),
    ("injuries", "Injuries", "checkbox", ""),
    ("extra_time", "Extra time", "checkbox", ""),
    ("penalties", "Penalties", "checkbox", ""),
]
_MOBA = [
    ("mode", "Mode", "text", "Tournament draft"),
    ("server_region", "Server", "text", "Singapore"),
    ("side_selection", "Who picks the side", "text", "Higher seed in game 1, then the loser"),
    ("pause_limit", "Pause limit in minutes", "number", "10"),
    ("spectators", "Spectators allowed", "checkbox", ""),
]
_BATTLE_ROYALE = [
    ("mode", "Mode", "text", "Squad, third person"),
    ("server_region", "Server", "text", "Asia"),
    ("room_type", "Room type", "text", "Esports room"),
    ("banned_items", "Not allowed", "text", "Flare gun"),
    ("emulators", "Emulators allowed", "checkbox", ""),
    ("spectators", "Spectators allowed", "checkbox", ""),
]
_SHOOTER = [
    ("mode", "Mode", "text", "Competitive"),
    ("server_region", "Server", "text", "Singapore"),
    ("rounds_to_win", "Rounds to win", "number", "13"),
    ("overtime", "Overtime", "checkbox", ""),
    ("friendly_fire", "Friendly fire", "checkbox", ""),
    ("timeouts", "Timeouts for each team", "number", "2"),
]

FIELDS = {
    "efootball": _FOOTBALL,
    "ea-fc": [
        ("match_type", "Match type", "text", "Online friendly"),
        ("half_length", "Minutes in a half", "number", "6"),
        ("squad_type", "Squads", "text", "Overall 85"),
        ("game_speed", "Game speed", "text", "Normal"),
        ("extra_time", "Extra time", "checkbox", ""),
        ("penalties", "Penalties", "checkbox", ""),
    ],
    "rocketleague": [
        ("mode", "Mode", "text", "Soccar 3v3"),
        ("arena", "Arena", "text", "DFH Stadium"),
        ("server_region", "Server", "text", "Asia SE-Mainland"),
        ("match_time", "Match time in minutes", "number", "5"),
        ("overtime", "Golden goal overtime", "checkbox", ""),
        ("mutators", "Mutators", "checkbox", ""),
    ],
    "valorant": [
        ("mode", "Mode", "text", "Standard"),
        ("server_region", "Server", "text", "Singapore"),
        ("cheats", "Cheats", "checkbox", ""),
        ("tournament_mode", "Tournament mode", "checkbox", ""),
        ("overtime_win_by_two", "Overtime: win by two", "checkbox", ""),
    ],
    "cs2": _SHOOTER,
    "codm": [
        ("mode", "Modes", "text", "Hardpoint, Search and Destroy, Domination"),
        ("server_region", "Server", "text", "Garena"),
        ("banned_items", "Not allowed", "text", "Thermite, launchers"),
        ("emulators", "Emulators allowed", "checkbox", ""),
        ("spectators", "Spectators allowed", "checkbox", ""),
    ],
    "r6siege": [
        ("mode", "Mode", "text", "Bomb"),
        ("server_region", "Server", "text", "Southeast Asia"),
        ("rounds_to_win", "Rounds to win", "number", "7"),
        ("operator_bans", "Operator bans for each team", "number", "4"),
        ("overtime", "Overtime", "checkbox", ""),
    ],
    "ow2": [
        ("mode", "Modes", "text", "Control, Hybrid, Escort, Push"),
        ("server_region", "Server", "text", "Singapore"),
        ("hero_bans", "Hero bans for each team", "number", "2"),
        ("role_limit", "Players in each role", "text", "1 tank, 2 damage, 2 support"),
    ],
    "dota2": _MOBA,
    "mlbb": _MOBA,
    "lol": _MOBA,
    "pubgm": _BATTLE_ROYALE,
    "freefire": _BATTLE_ROYALE,
    "apex": _BATTLE_ROYALE,
}

# These two are also set by the bracket, so on their own they do not mean the organizer filled the form.
SHARED_KEYS = {"extra_time", "penalties"}


def fields_for(game_key):
    return FIELDS.get(game_key, [])
