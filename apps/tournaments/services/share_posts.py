"""Copy-ready posts for the organizer's Messenger group, and the champion's name (CL-05)."""
from __future__ import annotations

from zoneinfo import ZoneInfo

from django.utils import timezone

from apps.tournaments.models import Match, Tournament
from apps.tournaments.services import competition_service as cs
from apps.tournaments.services import duo_service as duo


def champion(tournament: Tournament) -> str:
    """Name of the final's winner once the bracket's last main-bracket match is done, else ''."""
    from apps.brackets.models import BracketNode
    node = (BracketNode.objects.filter(bracket__tournament=tournament, bracket_type='main', match__isnull=False)
            .order_by('-round_number').select_related('match').first())
    match = node.match if node else None
    if not match or match.state != Match.COMPLETED or not match.winner_id:
        return ''
    return match.participant1_name if match.winner_id == match.participant1_id else match.participant2_name


def posts(tournament: Tournament, *, join_url: str, page_url: str) -> list[dict]:
    """The messages that fit where the event is now. Never includes room passwords."""
    board, champ, out = cs.board(tournament), champion(tournament), []
    if tournament.status == Tournament.REGISTRATION_OPEN:
        start = 'soon'
        if tournament.tournament_start:
            local = timezone.localtime(tournament.tournament_start, ZoneInfo(tournament.timezone_name or 'Asia/Dhaka'))
            start = local.strftime('%a %d %b, %I:%M %p').replace(' 0', ' ')
        out.append({
            'title': 'Registration is open',
            'text': (f"{tournament.name} is open for entries!\n"
                     f"{'2-player teams. ' if duo.is_duo(tournament) else ''}Spots are limited ({tournament.max_participants}).\n"
                     f"Join here:\n{join_url}\n"
                     f"Starts {start}. Rules and details: {page_url}"),
        })
    if board['draw']:
        lines = [f"Pool {b['key']}: " + ', '.join(p['name'] for p in b['players'])
                 for b in board['blocks'] if b['key'] != cs.FINAL]
        out.append({'title': 'The draw',
                    'text': f"The draw for {tournament.name} is done.\n" + '\n'.join(lines)
                            + f"\nOpen your Play page for your in-game tournament ID and opponent: {page_url}"})
    ready = Match.objects.filter(tournament=tournament, is_deleted=False, participant1_id__isnull=False,
                                 participant2_id__isnull=False).exclude(
        state__in=[Match.COMPLETED, Match.FORFEIT, Match.CANCELLED]).count()
    if ready:
        how = (f"Find your opponent and in-game tournament ID on your Play page: {page_url}\n"
               "Play, then send your result screenshot to the organizer. Be quick, the room closes."
               if cs.is_external_competition(tournament) else
               f"Open your match room to see your opponent and report the result: {page_url}")
        out.append({'title': 'Match day',
                    'text': f"{tournament.name}: {ready} match{'es are' if ready != 1 else ' is'} ready to play.\n{how}"})
    if champ:
        out.append({'title': 'Champion',
                    'text': f"{champ} won {tournament.name}! Congratulations, and thank you all for playing.\n"
                            f"Full bracket and results: {page_url}"})
    return out
