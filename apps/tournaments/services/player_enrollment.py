"""Admin "Add player": create or find an account, then put it on a team and/or in a tournament.

All steps run in one transaction: a failure anywhere leaves nothing half-done, so the admin can
fix the form and submit again. Every step reuses the normal service (team roster rules,
tournament capacity lock, waitlist, duplicate checks).
"""
from __future__ import annotations

import secrets

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.tournaments.models import Registration, Tournament

NO_EMAIL_DOMAIN = 'noemail.ownlobby.invalid'  # reserved TLD: never delivers; admin can set a real email later


class EnrollError(Exception):
    pass


def _message(exc) -> str:
    if isinstance(exc, ValidationError):
        return ' '.join(exc.messages)
    return str(getattr(exc, 'message', '') or exc) or exc.__class__.__name__


def find_or_create_player(username: str, email: str):
    """Return ``(user, created)``. Email wins when it matches; a new account gets no password.

    The account stays unverified: whoever owns the email proves it on first sign-in by email code.
    """
    from apps.accounts.views import create_user_from_email
    User = get_user_model()
    username, email = (username or '').strip(), (email or '').strip().lower()
    if not username and not email:
        raise EnrollError('Enter a username or an email.')
    if email:
        user = User.objects.filter(email__iexact=email).first()
        if user:
            return user, False
    if username:
        user = User.objects.filter(username__iexact=username).first()
        if user:
            if email:
                raise EnrollError(f'Username "{username}" already belongs to an account with a different email.')
            return user, False
        try:
            User._meta.get_field('username').run_validators(username)
        except ValidationError as exc:
            raise EnrollError(_message(exc))
    else:
        return create_user_from_email(email), True
    user = User.objects.create_user(
        username=username, email=email or f'player-{secrets.token_hex(6)}@{NO_EMAIL_DOMAIN}', password=None,
    )
    return user, True


def add_to_team(actor, user, team, slot: str = 'STARTER'):
    """Active roster spot; returns False when the player is already on the team."""
    from apps.organizations.models import TeamMembership
    from apps.organizations.services.team_service import TeamService
    if TeamMembership.objects.filter(team=team, user=user, status=TeamMembership.Status.ACTIVE).exists():
        return False
    role = 'SUBSTITUTE' if slot == 'SUBSTITUTE' else 'PLAYER'
    try:
        TeamService.add_team_member(team_id=team.id, user_lookup=str(user.id), role=role, roster_slot=slot,
                                    added_by_user_id=actor.id)
    except Exception as exc:  # service raises its own NotFound/Conflict/Permission errors
        raise EnrollError(f'Team: {_message(exc)}')
    return True


def _team_snapshot(team, game):
    """Roster at registration time, same keys the registration form stores."""
    from apps.organizations.models import TeamMembership
    from apps.user_profile.models import GameProfile
    members = list(TeamMembership.objects.filter(team=team, status=TeamMembership.Status.ACTIVE).select_related('user'))
    passports = {p.user_id: p for p in GameProfile.objects.filter(user_id__in=[m.user_id for m in members], game=game)}
    snapshot = []
    for m in members:
        entry = {
            'user_id': m.user_id, 'username': m.user.username, 'role': m.role,
            'display_name': m.display_name or m.user.get_full_name() or m.user.username,
            'roster_slot': m.roster_slot or ('COACH' if m.role in ('COACH', 'HEAD_COACH') else 'STARTER'),
            'player_role': m.player_role or '',
        }
        passport = passports.get(m.user_id)
        if passport and passport.player_id:
            entry['game_id'] = passport.player_id
        snapshot.append(entry)
    return snapshot


def register(actor, user, tournament: Tournament, *, team=None, game_id: str = '', ign: str = '', confirm: bool = True,
             source: str = 'admin', extra: dict | None = None):
    """Solo: register ``user``. Team tournament: register ``team`` (its creator is the registrant)."""
    from apps.tournaments.services.registration_service import RegistrationService
    data = {**(extra or {}), 'source': source, 'added_by': actor.id}
    try:
        if tournament.participation_type == Tournament.TEAM:
            if team is None:
                raise EnrollError('This is a team tournament: pick the team to register.')
            if team.game_id != tournament.game_id:
                raise EnrollError("The team's game doesn't match the tournament.")
            if Registration.objects.filter(tournament=tournament, team_id=team.id, is_deleted=False).exists():
                return None
            if not team.created_by_id:
                raise EnrollError('This team has no owner to register it.')
            registration = RegistrationService.register_participant(
                tournament_id=tournament.id, user=team.created_by, team_id=team.id, registration_data=data, waitlist=True,
            )
            registration.lineup_snapshot = _team_snapshot(team, tournament.game)
            registration.save(update_fields=['lineup_snapshot'])
        else:
            if Registration.objects.filter(tournament=tournament, user=user, is_deleted=False).exists():
                return None
            from apps.tournaments.services.quick_join_service import existing_passport
            passport = existing_passport(user, tournament.game)
            data['game_id'] = (game_id or '').strip() or (passport.player_id if passport else '')
            data['ign'] = (ign or '').strip() or (passport.in_game_name or passport.ign if passport else '') or user.username
            registration = RegistrationService.register_participant(
                tournament_id=tournament.id, user=user, registration_data=data, waitlist=True,
            )
        if confirm and registration.status != Registration.WAITLISTED:
            registration = RegistrationService.approve_registration(registration, actor)
        return registration
    except EnrollError:
        raise
    except Exception as exc:
        raise EnrollError(f'Tournament: {_message(exc)}')


@transaction.atomic
def enroll(actor, *, username='', email='', team=None, slot='STARTER', tournament=None,
           game_id='', ign='', confirm=True) -> dict:
    user, created = find_or_create_player(username, email)
    joined_team = add_to_team(actor, user, team, slot) if team else None
    registration = register(actor, user, tournament, team=team, game_id=game_id, ign=ign, confirm=confirm) if tournament else None
    return {'user': user, 'created': created, 'joined_team': joined_team, 'registration': registration,
            'already_registered': bool(tournament) and registration is None}
