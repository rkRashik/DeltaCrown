"""Organizer Quick Operations (CL-05): the next step, entry decisions, copy-ready Messenger posts, the champion.

Thin on purpose: every action calls the service that already owns it (RegistrationService for decisions,
TournamentLifecycleService for stage changes), so the guards and audit trails are the same as in the full TOC.
"""
from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.tournaments.models import Match, Registration, Tournament
from apps.tournaments.services import competition_service as cs
from apps.tournaments.services import duo_service as duo

T = Tournament
# status -> (next status, button, what it does)
NEXT = {
    T.DRAFT: (T.PUBLISHED, 'Publish tournament', 'Shows the tournament page to players.'),
    T.PUBLISHED: (T.REGISTRATION_OPEN, 'Open registration', 'Players can join with your link.'),
    T.REGISTRATION_OPEN: (T.REGISTRATION_CLOSED, 'Close registration', 'End new entries before the draw. Pending entries remain available for review.'),
    T.REGISTRATION_CLOSED: (T.LIVE, 'Start tournament', 'Matches begin. Needs enough confirmed players.'),
    T.LIVE: (T.COMPLETED, 'Finish and publish champion', 'Locks results and shows the champion everywhere.'),
}
OPEN_STATES = (Registration.PENDING, Registration.PAYMENT_SUBMITTED, Registration.NEEDS_REVIEW, Registration.SUBMITTED)


class QuickOpsError(Exception):
    pass


def next_step(tournament: Tournament):
    return NEXT.get(tournament.status)


def blocked(tournament: Tournament) -> str:
    """Why the next step must wait ('' when it can go). Stops a tournament being started or finished empty."""
    if tournament.status == T.REGISTRATION_CLOSED and cs.is_external_competition(tournament) \
            and not Match.objects.filter(tournament=tournament, bracket__isnull=False, is_deleted=False).exists():
        return 'Draw the pools and save the in-game pairs first. That builds the matches.'
    if tournament.status == T.LIVE and not champion(tournament):
        return 'Available once the final has a result.'
    return ''


def advance(tournament: Tournament, actor, *, expected_status: str, confirm_close: bool = False) -> Tournament:
    from apps.tournaments.services.lifecycle_service import TournamentLifecycleService as L
    try:
        with transaction.atomic():  # a refused step leaves nothing changed, including the deadline
            tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
            if tournament.status != expected_status:
                raise QuickOpsError('The tournament stage changed. Review the current next step before continuing.')
            step = next_step(tournament)
            if not step:
                raise QuickOpsError('There is no next step.')
            reason = blocked(tournament)
            if reason:
                raise QuickOpsError(reason)
            if step[0] == T.REGISTRATION_CLOSED and not confirm_close:
                raise QuickOpsError('Confirm that you want to close registration.')
            if step[0] == T.REGISTRATION_CLOSED and tournament.registration_end and tournament.registration_end > timezone.now():
                # the TOC's date-based auto-advance would otherwise reopen it while the deadline is still ahead
                Tournament.objects.filter(pk=tournament.pk).update(registration_end=timezone.now())
            return L.transition(tournament.pk, step[0], actor=actor, reason='Quick Ops')
    except QuickOpsError:
        raise
    except ValidationError as exc:
        raise QuickOpsError(' '.join(exc.messages))
    except Exception as exc:  # the lifecycle service words its own refusals
        raise QuickOpsError(str(exc))


def entries(tournament: Tournament) -> list[dict]:
    regs = Registration.objects.filter(tournament=tournament, is_deleted=False).exclude(
        status__in=[Registration.CANCELLED, Registration.DRAFT]).select_related('user', 'partner').order_by('registered_at')
    rows = []
    for r in regs:
        data = r.registration_data or {}
        rows.append({
            'id': r.pk, 'status': r.status, 'label': r.get_status_display(),
            'name': duo.pair_name(r) if r.partner_id else (data.get('ign') or r.user.username),
            'game_id': data.get('game_id', ''), 'messenger': data.get('messenger_name', ''),
            'duo_wait': data.get('duo') == duo.NEED_PARTNER and not r.partner_id,
            'can_approve': r.status in OPEN_STATES + (Registration.WAITLISTED,),
            'can_reject': r.status in OPEN_STATES + (Registration.WAITLISTED, Registration.CONFIRMED),
        })
    return rows


def decide(tournament: Tournament, actor, reg_id: int, action: str) -> None:
    from apps.tournaments.services.registration_service import RegistrationService
    reg = Registration.objects.filter(pk=reg_id, tournament=tournament, is_deleted=False).first()
    if not reg:
        raise QuickOpsError('Unknown entry.')
    try:
        if action == 'approve':
            RegistrationService.approve_registration(reg, actor)
        elif action == 'reject':
            RegistrationService.reject_registration(reg, actor)
        else:
            raise QuickOpsError('Unknown action.')
    except ValidationError as exc:
        raise QuickOpsError(' '.join(exc.messages))


def approve_all(tournament: Tournament, actor) -> int:
    from apps.tournaments.services.registration_service import RegistrationService
    done = 0
    for reg in Registration.objects.filter(tournament=tournament, is_deleted=False, status__in=OPEN_STATES).order_by('registered_at'):
        try:
            RegistrationService.approve_registration(reg, actor)
            done += 1
        except ValidationError:
            break  # capacity reached: the rest stay pending
    return done


def champion(tournament: Tournament) -> str:
    """Name of the final's winner once the bracket's last main-bracket match is done, else ''."""
    from apps.brackets.models import BracketNode
    node = (BracketNode.objects.filter(bracket__tournament=tournament, bracket_type='main', match__isnull=False)
            .order_by('-round_number').select_related('match').first())
    match = node.match if node else None
    if not match or match.state != Match.COMPLETED or not match.winner_id:
        return ''
    return match.participant1_name if match.winner_id == match.participant1_id else match.participant2_name


def progress(tournament: Tournament) -> dict:
    matches = Match.objects.filter(tournament=tournament, bracket__isnull=False, is_deleted=False)
    return {
        'matches': matches.count(),
        'done': matches.filter(state__in=['completed', 'forfeit']).count(),
        'ready': matches.exclude(state__in=['completed', 'forfeit', 'cancelled']).exclude(
            participant1_id__isnull=True).exclude(participant2_id__isnull=True).count(),
    }


def posts(tournament: Tournament, *, join_url: str, page_url: str, board: dict, champ: str, ready: int) -> list[dict]:
    """Copy-ready English messages for the Messenger group. Never includes room passwords."""
    duo_on = duo.is_duo(tournament)
    unit = 'pair' if duo_on else 'player'
    pools = [b for b in board.get('blocks', []) if b['key'] != cs.FINAL]
    start = tournament.tournament_start.strftime('%a %d %b, %I:%M %p').replace(' 0', ' ') if tournament.tournament_start else 'soon'
    out = [{
        'key': 'open', 'title': 'Registration is open',
        'text': (f"{tournament.name} is open for entries!\n"
                 f"{'2-player teams. ' if duo_on else ''}Spots are limited ({tournament.max_participants}).\n"
                 f"Join in about a minute, no password:\n{join_url}\n"
                 f"Starts {start}. Rules and details: {page_url}"),
    }]
    if board.get('draw'):
        lines = [f"Pool {b['key']}: " + ', '.join(p['name'] for p in b['players']) for b in pools]
        out.append({'key': 'draw', 'title': 'The draw',
                    'text': f"The draw for {tournament.name} is done.\n" + '\n'.join(lines)
                            + f"\nOpen your Play page for your in-game tournament ID and opponent: {page_url}"})
    if ready:
        out.append({'key': 'matchday', 'title': 'Match day',
                    'text': (f"{tournament.name}: {ready} match{'es are' if ready != 1 else ' is'} ready to play.\n"
                             f"Find your opponent and in-game tournament ID on your Play page: {page_url}\n"
                             f"Play, then send your {unit} result screenshot to the organizer. Be quick, the room closes.")})
    if champ:
        out.append({'key': 'champion', 'title': 'Champion',
                    'text': f"{champ} won {tournament.name}! Congratulations, and thank you all for playing.\n"
                            f"Full bracket and results: {page_url}"})
    return out
