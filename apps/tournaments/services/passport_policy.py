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


def require_passport(tournament: Tournament, user) -> None:
    """Refuse a self-registration that has no Passport where the tournament requires one."""
    game = tournament.game
    if (game and game.is_passport_supported and passport_required(tournament)
            and not qj.existing_passport(user, game)):
        raise ValidationError(f'A Game Passport for {game.display_name or game.name} is required to register.')


def self_reported_identity(tournament: Tournament, user, data) -> dict:
    """Registration data for an entrant without a Passport. Creates no Passport and claims no verification.

    ``data`` holds the game's identity fields by name. Raises ``QuickJoinError`` like Quick Join does."""
    from apps.user_profile.models import GameProfile
    from apps.user_profile.services.passport_validator import validate_passport_payload
    from apps.user_profile.views.game_passports_api import derive_identity_key

    game = tournament.game
    values = qj.clean_identity(qj.identity_fields(game, None, tournament), data)
    values = {**values, **qj.fixed_values(tournament)}
    ok, errors = validate_passport_payload(game, dict(values), is_update=False)
    if not ok:
        raise qj.QuickJoinError('invalid', field_errors={k: str(v) for k, v in (errors or {}).items()})
    try:
        identity_key, _source = derive_identity_key(game, dict(values))
    except ValidationError as exc:
        raise qj.QuickJoinError('invalid', detail=str(exc))
    if identity_key and GameProfile.objects.filter(game=game, identity_key__iexact=identity_key).exclude(user=user).exists():
        raise qj.QuickJoinError('identity_in_use')  # someone else's protected identity stays theirs
    name = next((str(values[f]).strip() for f in qj.IGN_FIELDS if values.get(f)), '') or str(values.get('ign', ''))
    qj._adopt_game_name(user, name)  # a passwordless account must not show its email-derived name to opponents
    return {
        'game_id': str(values.get('user_id') or identity_key or name),
        'ign': name,
        'identity_source': SELF_REPORTED,
        'identity': values,
    }


def identity_error_text(exc: 'qj.QuickJoinError', fields=()) -> str:
    """One readable sentence for the full form, which shows errors as a single message."""
    if exc.code == 'identity_in_use':
        return 'This game ID is linked to another account. Ask the organizer for help.'
    labels = {f.name: f.label for f in fields}
    parts = [f"{labels.get(name, name)}: {'required' if msg == 'field_required' else msg}"
             for name, msg in exc.field_errors.items()]
    return '; '.join(parts) or exc.detail or 'Check your game details.'
