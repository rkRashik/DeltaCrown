"""How many games a match is, until the organizer changes one match."""

from apps.tournaments.models.game_config import GameMatchConfig

BEST_OF = {'bo1': 1, 'bo3': 3, 'bo5': 5, 'bo7': 7}


def usual_match_format(tournament) -> str:
    """The organizer's "Usual match length" setting; before it is set, the game's own default."""
    config = GameMatchConfig.objects.filter(tournament=tournament).first()
    if config:
        return config.default_match_format
    game = getattr(tournament.game, 'tournament_config', None) if tournament.game_id else None
    usual = str(getattr(game, 'default_match_format', '') or '').lower()
    return usual if usual in BEST_OF else 'bo1'


def usual_best_of(tournament) -> int:
    return BEST_OF.get(usual_match_format(tournament), 1)


def match_config(tournament) -> GameMatchConfig:
    """The event's match settings row. Made with the usual length, so adding a map does not turn a best of 3 into one game."""
    return GameMatchConfig.objects.get_or_create(
        tournament=tournament, defaults={'default_match_format': usual_match_format(tournament)},
    )[0]
