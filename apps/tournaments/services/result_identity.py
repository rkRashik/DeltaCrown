"""Resolve the id stored on a Match (participant1_id, winner_id, ...) to the Registration it names.

Solo matches have been written with two conventions: the registration id (organizer competition flow) and the user id
(bracket generator, group stage). A bare number is therefore ambiguous, and picking one convention blindly names the
wrong player whenever it collides with another entrant. The stored participant name settles it, then the convention the
rest of the tournament's matches follow.
"""
from __future__ import annotations

from typing import Optional

from django.core.exceptions import ValidationError
from django.db.models import Q

from apps.tournaments.models import Match, Registration, Tournament


def _norm(value) -> str:
    return ' '.join(str(value or '').strip().casefold().split())


def _names_of(reg: Registration) -> set[str]:
    user = getattr(reg, 'user', None)
    names = set()
    if user:
        names.update({_norm(user.username), _norm(user.get_full_name())})
        profile = getattr(user, 'profile', None)
        names.add(_norm(getattr(profile, 'display_name', '')))
    try:
        from apps.tournaments.services.duo_service import pair_name
        if getattr(reg, 'partner_id', None):
            names.add(_norm(pair_name(reg)))
    except Exception:  # a label helper must never break result resolution
        pass
    names.discard('')
    return names


class AmbiguousParticipant(ValidationError):
    """A stored participant id fits two different entrants and nothing in the data says which one it names."""


def _convention(tournament: Tournament, pks: set, user_ids: set) -> Optional[str]:
    """'pk' or 'user' from what the tournament's matches already store; None when the ids fit both (or neither)."""
    ids = set()
    for p1, p2 in Match.objects.filter(tournament=tournament, is_deleted=False).values_list('participant1_id', 'participant2_id'):
        ids.update(i for i in (p1, p2) if i)
    if ids and ids <= user_ids and not ids <= pks:
        return 'user'
    if ids and ids <= pks and not ids <= user_ids:
        return 'pk'
    return None


def resolve_registration(tournament: Tournament, participant_id: Optional[int], name: str = '', *, strict: bool = False) -> Optional[Registration]:
    """The Registration a match participant id (plus its stored display name) refers to, or None.

    When the id fits two entrants and neither the name nor the tournament's id convention decides, ``strict`` raises
    AmbiguousParticipant (use it wherever a wrong pick would crown or reward the wrong player); otherwise the
    registration-id reading is returned for display purposes.
    """
    qs = Registration.objects.select_related('user').filter(tournament=tournament, is_deleted=False)
    if participant_id and (tournament.participation_type or '').lower() == Tournament.TEAM:
        reg = qs.filter(team_id=participant_id).first()
        if reg:
            return reg
    by_pk = qs.filter(pk=participant_id).first() if participant_id else None
    by_user = qs.filter(user_id=participant_id).first() if participant_id else None
    wanted = _norm(name)
    if by_pk and by_user and by_pk.pk != by_user.pk:
        if wanted:
            matches = [r for r in (by_pk, by_user) if wanted in _names_of(r)]
            if len(matches) == 1:
                return matches[0]
        pks = set(qs.values_list('pk', flat=True))
        user_ids = set(qs.exclude(user_id__isnull=True).values_list('user_id', flat=True))
        convention = _convention(tournament, pks, user_ids)
        if convention is None and strict:
            raise AmbiguousParticipant(
                f"Participant id {participant_id} matches two different entrants ({by_pk.pk} and {by_user.pk}) and the stored "
                "name does not settle which; resolve the result manually before finalizing.")
        return by_user if convention == 'user' else by_pk
    reg = by_pk or by_user
    if reg and wanted and wanted not in _names_of(reg):
        # A removed (soft-deleted) entrant's number must not be read as whoever else holds it.
        removed = Registration.objects.deleted_only().select_related('user').filter(
            Q(pk=participant_id) | Q(user_id=participant_id), tournament=tournament)
        if any(wanted in _names_of(r) for r in removed):
            if strict:
                raise AmbiguousParticipant(
                    f"Participant id {participant_id} belongs to a removed entrant; resolve the result manually.")
            return None
    if reg or not wanted:
        return reg
    return next((r for r in qs if wanted in _names_of(r)), None)


def solo_result_user_ids(match: Match) -> Optional[tuple]:
    """(winner, loser) user ids of a head-to-head Solo result; None for team, lobby or unresolvable results."""
    tournament = match.tournament
    if tournament.participation_type != Tournament.SOLO or tournament.format == Tournament.BATTLE_ROYALE:
        return None
    try:
        regs = [resolve_registration(tournament, pid, participant_name(match, pid), strict=True)
                for pid in (match.winner_id, match.loser_id)]
    except AmbiguousParticipant:
        return None
    return tuple(r.user_id for r in regs) if all(r and r.user_id for r in regs) else None


def participant_name(match: Match, participant_id: Optional[int]) -> str:
    """The display name a match stored for one of its participants."""
    if participant_id and participant_id == match.participant1_id:
        return match.participant1_name or ''
    if participant_id and participant_id == match.participant2_id:
        return match.participant2_name or ''
    return ''


def viewer_participant_ids(tournament: Tournament, registration: Optional[Registration], user=None) -> set:
    """The ids on this tournament's matches that really name the viewer.

    The viewer's registration id and user id are both candidates; a candidate only counts when the match slot that
    carries it resolves to the viewer's own registration. A registration id that merely equals another entrant's
    user id (or the reverse) therefore never makes someone else's match "yours".
    """
    if registration is None:
        return set()
    if (tournament.participation_type or '').lower() == Tournament.TEAM:
        return {registration.team_id} if registration.team_id else set()
    candidates = {registration.pk, registration.user_id or getattr(user, 'id', None)} - {None}
    slots = {}
    for p1, n1, p2, n2 in Match.objects.filter(tournament=tournament, is_deleted=False).values_list(
            'participant1_id', 'participant1_name', 'participant2_id', 'participant2_name'):
        for pid, name in ((p1, n1), (p2, n2)):
            if pid in candidates:
                slots.setdefault(pid, name or '')
    mine = set()
    for pid, name in slots.items():
        resolved = resolve_registration(tournament, pid, name)
        if resolved is not None and resolved.pk == registration.pk:
            mine.add(pid)
        elif resolved is not None and name and _norm(name) not in _names_of(resolved) | _names_of(registration):
            mine.add(pid)  # the stored label names neither claimant (a custom display name): nothing speaks against the viewer
    # A candidate no match carries cannot claim anyone's match; keep it so announcements and results still resolve.
    return mine | (candidates - set(slots))
