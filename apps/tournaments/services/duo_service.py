"""Duo tournaments (CL-04, ADR-013): two players enter as one pair.

A pair is ONE ``Registration`` (the captain's) whose ``partner`` is the second player, so capacity, the draw,
brackets, results and the Play page all treat it as a single entry, exactly like a solo player. Only three
things know about pairs: the entry's display name ("A & B"), the partner's own lookup (``participant_id``),
and player history/stats (one row per player). The partner has no registration of their own, so nobody can
be entered twice (also enforced in the database by ``unique_partner_per_tournament``).
"""
from __future__ import annotations

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q

from apps.tournaments.models import Registration, Tournament

SALT = 'ownlobby-duo-invite'
INVITE_DAYS = 3
NEED_PARTNER = 'need_partner'
ACTIVE = (Registration.PENDING, Registration.PAYMENT_SUBMITTED, Registration.CONFIRMED, Registration.WAITLISTED,
          Registration.AUTO_APPROVED, Registration.NEEDS_REVIEW, Registration.SUBMITTED)


class DuoError(Exception):
    """User-facing failure; ``code`` maps to copy."""

    def __init__(self, code: str, detail: str = ''):
        super().__init__(detail or code)
        self.code, self.detail = code, detail


def is_duo(tournament: Tournament) -> bool:
    return bool((tournament.config or {}).get('duo'))


@transaction.atomic
def set_duo(tournament: Tournament, on: bool) -> bool:
    from apps.tournaments.services import competition_service as cs
    tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
    if tournament.participation_type != Tournament.SOLO:
        raise DuoError('not_solo', 'Duo pairs are set up on solo tournaments.')
    if bool(on) != is_duo(tournament) and cs.active_draw(tournament):
        raise DuoError('drawn', 'The draw is made. Reset it before switching Duo on or off.')
    config = dict(tournament.config or {})
    config['duo'] = bool(on)
    tournament.config = config
    tournament.save(update_fields=['config'])
    return bool(on)


# ---------------------------------------------------------------- lookups

def entry_of(tournament: Tournament, user) -> Registration | None:
    """The pair/entry this user belongs to, as captain or partner."""
    return Registration.objects.filter(
        Q(user=user) | Q(partner=user), tournament=tournament, is_deleted=False, status__in=ACTIVE,
    ).select_related('partner', 'user').first()


def side_players(tournament: Tournament, entry_id: int) -> list[int]:
    """User ids behind a bracket entry id (the captain's id): the captain, plus the partner in Duo."""
    ids = [entry_id]
    if is_duo(tournament):
        partner = Registration.objects.filter(
            tournament=tournament, user_id=entry_id, partner__isnull=False, is_deleted=False, status__in=ACTIVE,
        ).values_list('partner_id', flat=True).first()
        if partner:
            ids.append(partner)
    return ids


def _ign(data: dict, key: str, fallback: str) -> str:
    return (data or {}).get(key) or fallback


def pair_name(registration: Registration) -> str:
    """"Captain & Partner" using in-game names when known."""
    data = registration.registration_data or {}
    first = _ign(data, 'ign', registration.user.username)
    return f"{first} & {_ign(data, 'partner_ign', registration.partner.username)}"


def waiting_for_partner(tournament: Tournament) -> list[Registration]:
    return list(Registration.objects.filter(
        tournament=tournament, is_deleted=False, partner__isnull=True, status__in=ACTIVE,
        registration_data__duo=NEED_PARTNER,
    ).select_related('user').order_by('registered_at'))


# ---------------------------------------------------------------- invite

def invite_token(captain, *, waitlist: bool = False) -> str:
    """``waitlist``: the captain made this link on a page that said the event was full, so the pair may queue."""
    return signing.dumps({'c': captain.pk, 'w': bool(waitlist)}, salt=SALT)


def _captain_accepts_waitlist(token: str) -> bool:
    return bool(signing.loads(token, salt=SALT, max_age=INVITE_DAYS * 86400).get('w'))


def read_invite(token: str):
    """The captain a token was made for, or None (bad signature or older than INVITE_DAYS)."""
    from django.contrib.auth import get_user_model
    try:
        data = signing.loads(token or '', salt=SALT, max_age=INVITE_DAYS * 86400)
    except signing.BadSignature:
        return None
    return get_user_model().objects.filter(pk=data.get('c'), is_active=True).first()


def accept_invite(link, token: str, partner, captain_values: dict, partner_values: dict, messenger_name: str = '',
                  waitlist: bool = False):
    """Create the pair's registration. The seat is taken only now, so an unanswered invite costs nobody a seat."""
    from apps.tournaments.services import quick_join_service as qj
    from apps.tournaments.services.registration_service import RegistrationService

    tournament = link.tournament
    if not is_duo(tournament):
        raise DuoError('not_duo')
    captain = read_invite(token)
    if captain is None:
        raise DuoError('invite_invalid')
    if captain.pk == partner.pk:
        raise DuoError('self_invite')
    cap_pass = qj.existing_passport(captain, tournament.game)
    if cap_pass is None:
        raise DuoError('invite_invalid')
    part_pass = qj.ensure_passport(partner, tournament.game, {**qj.fixed_values(tournament), **partner_values})
    try:
        with transaction.atomic():
            Tournament.objects.select_for_update().get(pk=tournament.pk)  # one pair at a time per tournament
            if entry_of(tournament, partner):
                raise DuoError('already_in')
            if entry_of(tournament, captain):
                raise DuoError('invite_used')
            data = {
                'source': 'quick_join_duo', 'join_link_id': link.id, 'duo': 'paired',
                'game_id': qj._registration_game_id(cap_pass, {}),
                'ign': qj._display_name(cap_pass.metadata or {}) or cap_pass.in_game_name or cap_pass.ign,
                'partner_user_id': partner.pk,
                'partner_game_id': qj._registration_game_id(part_pass, partner_values),
                'partner_ign': qj._display_name(part_pass.metadata or {}) or part_pass.in_game_name or part_pass.ign,
                'terms_agreed': True,
            }
            if messenger_name:
                data['partner_messenger_name'] = messenger_name.strip()[:80]
            registration = RegistrationService.register_participant(
                tournament_id=tournament.id, user=captain, registration_data=data,
                waitlist=waitlist and _captain_accepts_waitlist(token))  # one click enters both: both must have agreed
            registration.partner = partner
            registration.save(update_fields=['partner'])
    except IntegrityError:
        raise DuoError('already_in')
    except ValidationError as exc:
        if getattr(exc, 'code', None) == 'waitlist_confirmation_required':
            raise DuoError('partner_waitlist' if waitlist else 'waitlist_confirm')
        raise DuoError('not_eligible', ' '.join(exc.messages))
    link.record_join()
    return registration


# ---------------------------------------------------------------- organizer pairing

@transaction.atomic
def pair_players(tournament: Tournament, actor, first_id: int, second_id: int) -> Registration:
    """Join two "need a partner" entries into one pair (the first one's registration stays; the second is closed)."""
    Tournament.objects.select_for_update().get(pk=tournament.pk)
    if first_id == second_id:
        raise DuoError('same_player', 'Pick two different players.')
    regs = {r.pk: r for r in Registration.objects.select_for_update(of=('self',)).filter(
        pk__in=[first_id, second_id], tournament=tournament, is_deleted=False, status__in=ACTIVE).select_related('user')}
    if len(regs) != 2:
        raise DuoError('unknown_entry', 'Both players must still be entered.')
    a, b = regs[first_id], regs[second_id]
    if a.partner_id or b.partner_id or a.registration_data.get('duo') != NEED_PARTNER \
            or b.registration_data.get('duo') != NEED_PARTNER:
        raise DuoError('not_waiting', 'Only players waiting for a partner can be paired.')
    data = dict(a.registration_data)
    data.update({'duo': 'paired', 'partner_user_id': b.user_id, 'paired_by': actor.pk, 'paired_by_organizer': True,
                 'partner_game_id': b.registration_data.get('game_id', ''),
                 'partner_ign': b.registration_data.get('ign', '') or b.user.username})
    if b.registration_data.get('messenger_name'):
        data['partner_messenger_name'] = b.registration_data['messenger_name']
    b.status = Registration.CANCELLED
    b.registration_data = {**b.registration_data, 'merged_into': a.pk}
    b.save(update_fields=['status', 'registration_data'])  # frees the user's own seat before they become a partner
    a.partner, a.registration_data = b.user, data
    a.save(update_fields=['partner', 'registration_data'])
    return a
