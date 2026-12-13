"""Whether a tournament requires a Game Passport, and the tournament-only identity used when it does not.

Stored in ``Tournament.config['require_game_passport']``; absent means required, so existing events are unchanged.
"""
from __future__ import annotations

from django.core.exceptions import ValidationError

from apps.tournaments.models import Registration, Tournament
from apps.tournaments.services import duo_service as duo
from apps.tournaments.services import quick_join_service as qj

KEY = 'require_game_passport'
SELF_REPORTED = 'self_reported'
EDITABLE_STATUSES = ('draft', 'pending_approval', 'published')


def optional_supported(tournament: Tournament) -> bool:
    """Only solo events can run without a Passport: team and Duo rosters, and API-verified scoring, identify
    players by it."""
    return (tournament.participation_type == Tournament.SOLO and not duo.is_duo(tournament)
            and not tournament.is_api_verified)


def passport_required(tournament: Tournament) -> bool:
    config = tournament.config if isinstance(tournament.config, dict) else {}
    return not optional_supported(tournament) or config.get(KEY, True) is not False


def policy_locked(tournament: Tournament) -> bool:
    """Players must not have the entry rule changed under them: fixed once registration opens or anyone is in."""
    return (tournament.status not in EDITABLE_STATUSES
            or Registration.objects.filter(tournament=tournament, is_deleted=False).exists())


def require_passport_exists(tournament: Tournament, user) -> None:
    game = tournament.game
    if (game and game.is_passport_supported and passport_required(tournament)
            and not qj.existing_passport(user, game)):
        raise ValidationError(f'A Game Passport for {game.display_name or game.name} is required to register.')


def open_fields(tournament: Tournament, passport) -> list:
    """Fields still to ask an entrant.

    A Passport holder is held to what the organizer marked required, plus a User ID the game requires and the
    Passport does not yet hold."""
    fields = qj.identity_fields(tournament.game, passport, tournament)
    if passport:
        chosen = (tournament.config or {}).get(qj.STATES_KEY) or {}
        for f in fields:
            f.required = chosen.get(f.name) == 'required' or (f.name == 'user_id' and f.required)
    return fields


def require_passport(tournament: Tournament, user) -> None:
    """For self-registration routes that collect no fields: refuse when this event still needs something."""
    require_passport_exists(tournament, user)
    game = tournament.game
    passport = qj.existing_passport(user, game) if game else None
    if not passport or tournament.participation_type != Tournament.SOLO:
        return
    missing = [f.label for f in open_fields(tournament, passport) if f.required and not f.locked]
    if qj.messenger_state(tournament) == 'required':
        missing.append('Messenger name')
    if missing:
        raise ValidationError(f"This event also needs: {', '.join(missing)}. Register on the tournament page.")


def entry_identity(tournament: Tournament, user, data) -> dict:
    """Registration data for a solo entrant: Passport values where they exist, this event's answers otherwise.

    Never creates or edits a Passport and claims no verification. Raises ``QuickJoinError`` like Quick Join does."""
    from apps.user_profile.services.passport_validator import validate_passport_payload
    from apps.user_profile.views.game_passports_api import derive_identity_key

    game = tournament.game
    passport = qj.existing_passport(user, game)
    fields = open_fields(tournament, passport)
    values = qj.clean_identity(fields, data)
    typed = {f.name: values[f.name] for f in fields if not f.locked and f.name in values}
    identity_key = ''
    if not passport:
        values.update(qj.fixed_values(tournament))
        ok, errors = validate_passport_payload(game, dict(values), is_update=False)
        if not ok:
            raise qj.QuickJoinError('invalid', field_errors={k: str(v) for k, v in (errors or {}).items()})
        try:
            identity_key, _source = derive_identity_key(game, dict(values))
        except ValidationError:
            identity_key = ''  # no identity field for this game: nothing to collide with
    if qj.identity_taken(game, user, typed, identity_key):
        raise qj.QuickJoinError('identity_in_use')  # someone else's protected identity stays theirs
    if not passport:
        qj._adopt_game_name(user, qj.public_name(values))
    name = qj._display_name(values) or (passport.in_game_name if passport else '') or user.username
    meta = (passport.metadata or {}) if passport else {}
    game_id = values.get('user_id') or meta.get('user_id') or identity_key or (
        passport.identity_key or passport.ign if passport else name)
    result = {'game_id': str(game_id), 'ign': str(name), 'identity': values}
    if not passport:
        result['identity_source'] = SELF_REPORTED
    return result


def identity_error_text(exc: 'qj.QuickJoinError', fields=()) -> str:
    """One readable sentence for the full form, which shows errors as a single message."""
    if exc.code == 'identity_in_use':
        return 'This game ID is linked to another account. Ask the organizer for help.'
    labels = {f.name: f.label for f in fields}
    parts = [f"{labels.get(name, name)}: {'required' if msg == 'field_required' else msg}"
             for name, msg in exc.field_errors.items()]
    return '; '.join(parts) or exc.detail or 'Check your game details.'
