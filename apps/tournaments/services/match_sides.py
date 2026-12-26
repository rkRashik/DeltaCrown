"""Whose match is it? A match side holds a team id in team events and a user (or registration) id in solo events, so an
id only means something together with the event's type: team 7 and player 7 are different entrants."""
from django.db.models import Q

from apps.tournaments.models import Registration, Tournament

SOLO = Q(tournament__participation_type=Tournament.SOLO)


def _either_side(ids):
    return Q(participant1_id__in=ids) | Q(participant2_id__in=ids)


def team_matches_q(team_ids):
    """Matches one of these teams plays in."""
    return ~SOLO & _either_side(list(team_ids))


def player_matches(user_id, team_ids=()):
    """(q, ids_for): the matches you or your teams play in, and the ids that name you on one of them."""
    teams = set(team_ids)
    regs = dict(Registration.objects.filter(user_id=user_id, is_deleted=False).values_list('id', 'tournament_id'))
    own = {user_id, *regs}
    q = (SOLO & (_either_side([user_id]) | Q(tournament_id__in=set(regs.values())) & _either_side(own))) | team_matches_q(teams)
    return q, lambda match: own if match.tournament.participation_type == Tournament.SOLO else teams
