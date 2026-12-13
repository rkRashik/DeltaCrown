"""Quick Join: register a signed-in player through an organizer link with minimal fields (CL-02).

Reuses RegistrationService (capacity lock, waitlist, duplicate and block checks) and the
Game Passport schema validators. Never bypasses organizer requirements: tournaments that
need extra answers, contact channels or a fee fall back to the full registration form.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q

from apps.tournaments.models import Registration, Tournament
from apps.tournaments.models.join_link import TournamentJoinLink

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = (
    Registration.PENDING, Registration.PAYMENT_SUBMITTED, Registration.CONFIRMED,
    Registration.WAITLISTED, Registration.AUTO_APPROVED, Registration.NEEDS_REVIEW, Registration.SUBMITTED,
)
IGN_FIELDS = ('username', 'ign', 'in_game_name')


class QuickJoinError(Exception):
    """User-facing failure; ``code`` maps to a copy key."""

    def __init__(self, code: str, detail: str = '', field_errors: dict | None = None):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail
        self.field_errors = field_errors or {}


@dataclass
class IdentityField:
    name: str
    label: str
    help_text: str = ''
    placeholder: str = ''
    regex: str = ''
    regex_message: str = ''
    max_length: int | None = None
    choices: list = field(default_factory=list)
    value: str = ''
    locked: bool = False

    @property
    def is_name(self) -> bool:
        return self.name in IGN_FIELDS


def resolve_link(token: str) -> TournamentJoinLink | None:
    if not token or len(token) > 32:
        return None
    link = TournamentJoinLink.objects.select_related('tournament', 'tournament__game').filter(token=token).first()
    return link if link and link.is_active else None


def quick_mode(tournament: Tournament) -> str:
    """'quick' when this tournament can take a Quick Join entry, else 'closed' or 'full_form'."""
    if not tournament.is_registration_open():  # status AND the registration window
        return 'closed'
    from apps.tournaments.services.eligibility_service import RegistrationEligibilityService as _Elig
    if tournament.is_full() and _Elig._waitlist_is_full(tournament):
        return 'closed'  # full and the waitlist is full too
    if tournament.participation_type != Tournament.SOLO or tournament.has_entry_fee:
        return 'full_form'
    from apps.tournaments.models.smart_registration import RegistrationQuestion
    from django.db.models import Q
    if RegistrationQuestion.objects.filter(
        Q(tournament=tournament) | Q(game=tournament.game, tournament__isnull=True),
        is_active=True, is_required=True,
    ).exclude(scope=RegistrationQuestion.TEAM_LEVEL).exists():
        return 'full_form'
    try:
        from apps.tournaments.models import TournamentFormConfiguration
        # Only channels the organizer configured explicitly. The platform default (phone required) is replaced
        # here by the verified email plus the optional Messenger name (owner decision, ADR-010).
        channels = TournamentFormConfiguration.get_or_create_for_tournament(tournament).communication_channels
    except Exception:
        logger.warning("Form configuration unavailable for tournament %s", tournament.id, exc_info=True)
        return 'full_form'
    if any(c.get('required') and str(c.get('key', '')).lower() != 'email' for c in channels or []):
        return 'full_form'
    return 'quick'


def existing_registration(tournament: Tournament, user) -> Registration | None:
    return Registration.objects.filter(
        Q(user=user) | Q(partner=user), tournament=tournament, is_deleted=False, status__in=ACTIVE_STATUSES,
    ).first()  # a Duo partner is entered through their captain's registration


def existing_passport(user, game):
    from apps.user_profile.models import GameProfile
    return GameProfile.objects.filter(user=user, game=game).first()


def _choice_schema(game):
    from apps.user_profile.models import GameChoiceConfig
    return GameChoiceConfig.objects.filter(game=game).first()


def fixed_values(tournament: Tournament) -> dict:
    """Identity values the tournament already decides: its platform, when the game offers it."""
    from apps.games.models import GamePlayerIdentityConfig
    from apps.user_profile.services.passport_validator import field_choices
    if not GamePlayerIdentityConfig.objects.filter(game=tournament.game, field_name='platform').exists():
        return {}
    platform = str(tournament.platform or '').upper()
    allowed = {c['value'] for c in field_choices(_choice_schema(tournament.game), 'platform')}
    return {'platform': platform} if platform and (not allowed or platform in allowed) else {}


def identity_fields(game, passport=None, tournament: Tournament | None = None) -> list[IdentityField]:
    """What to ask: the game's required identity fields (any game) plus its in-game name."""
    from apps.games.models import GamePlayerIdentityConfig
    from apps.user_profile.services.passport_validator import field_choices
    configs = list(GamePlayerIdentityConfig.objects.filter(game=game).order_by('order'))
    schema = _choice_schema(game) if configs else None
    skip = set(fixed_values(tournament)) if tournament else set()
    metadata = (passport.metadata or {}) if passport else {}
    fields = []
    for cfg in configs:
        if cfg.field_name in skip or not (cfg.is_required or cfg.field_name in IGN_FIELDS):
            continue
        value = str(metadata.get(cfg.field_name) or '')
        if not value and passport and cfg.field_name in IGN_FIELDS:
            value = passport.ign or ''
        choices = field_choices(schema, cfg.field_name) if str(cfg.field_type).upper() == 'SELECT' else []
        fields.append(IdentityField(
            name=cfg.field_name,
            label=cfg.display_name,
            help_text=(cfg.help_text or '').replace(' (optional)', ''),  # every field shown here is required
            placeholder=cfg.placeholder or '',
            regex=cfg.validation_regex or '',
            regex_message=cfg.validation_error_message or '',
            max_length=cfg.max_length,
            choices=choices,
            value=value,
            locked=bool(passport),
        ))
    if not fields:  # games without identity config still need a name organizers can find
        fields.append(IdentityField(name='ign', label='In-game name', max_length=64,
                                    value=(passport.ign if passport else ''), locked=bool(passport)))
    return fields


def _normalize(name: str, value: str) -> str:
    value = (value or '').strip()
    if name == 'user_id':
        # Accept "abcd123456789" or spaced input; store the in-game format XXXX-XXX-XXX-XXX.
        compact = re.sub(r'[\s\-]', '', value).upper()
        if re.fullmatch(r'[A-Z]{4}\d{9}', compact):
            return f'{compact[:4]}-{compact[4:7]}-{compact[7:10]}-{compact[10:]}'
        return value.upper()
    return value


def clean_identity(fields: list[IdentityField], data) -> dict:
    values, errors = {}, {}
    for f in fields:
        value = _normalize(f.name, data.get(f.name, ''))
        if not value:
            errors[f.name] = 'field_required'
        elif f.max_length and len(value) > f.max_length:
            errors[f.name] = f'Max {f.max_length} characters.'
        elif f.choices and value not in {c['value'] for c in f.choices}:
            errors[f.name] = 'Pick one from the list.'
        elif f.regex and not re.fullmatch(f.regex, value):
            errors[f.name] = f.regex_message or 'Invalid format.'
        values[f.name] = value
    if errors:
        raise QuickJoinError('invalid', field_errors=errors)
    return values


def ensure_passport(user, game, values: dict):
    """Return the user's passport for ``game``, creating it from ``values`` if missing (never edits one)."""
    from apps.user_profile.models import GameProfile
    from apps.user_profile.services.passport_validator import (
        derive_discriminator_from_metadata, derive_ign_from_metadata, validate_passport_payload,
    )
    from apps.user_profile.views.game_passports_api import derive_identity_key

    passport = existing_passport(user, game)
    if passport:
        return passport
    from apps.user_profile.models import GamePassportCooldown
    if GamePassportCooldown.check_cooldown(user, game)[0]:
        raise QuickJoinError('passport_cooldown')
    metadata = dict(values)
    ok, errors = validate_passport_payload(game, metadata, is_update=False)
    if not ok:
        raise QuickJoinError('invalid', field_errors={k: str(v) for k, v in (errors or {}).items()})
    try:
        identity_key, _source = derive_identity_key(game, metadata)
    except ValidationError as exc:
        raise QuickJoinError('invalid', detail=str(exc))
    ign = derive_ign_from_metadata(metadata) or identity_key  # same rule as the passport API
    display_name = _display_name(metadata) or ign
    try:
        with transaction.atomic():
            _adopt_game_name(user, display_name)
            return GameProfile.objects.create(
                user=user, game=game,
                game_display_name=game.display_name or game.name,
                ign=ign or '',
                discriminator=derive_discriminator_from_metadata(metadata),
                platform=metadata.get('platform') or None,
                region='',
                metadata=metadata,
                identity_key=identity_key,
                in_game_name=display_name,
            )
    except IntegrityError:
        if existing_passport(user, game):
            return existing_passport(user, game)
        raise QuickJoinError('identity_in_use')


def _squash(text: str) -> str:
    return re.sub(r'[^a-z0-9]', '', (text or '').lower())


def _adopt_game_name(user, ign: str) -> None:
    """A passwordless account is first named after its email; the username is public (profile URL), so once we
    know the in-game name, use that instead. Only touches accounts still carrying the email-derived name."""
    from apps.accounts.views import unique_username_from
    local = _squash((user.email or '').split('@')[0])
    if user.has_usable_password() or not local or not _squash(ign) or not _squash(user.username).startswith(local):
        return
    user.username = unique_username_from(ign)
    user.save(update_fields=['username'])


def _display_name(metadata: dict) -> str:
    return next((str(metadata[f]).strip() for f in IGN_FIELDS if metadata.get(f)), '')


def _registration_game_id(passport, values: dict) -> str:
    meta = passport.metadata or {}
    return str(meta.get('user_id') or values.get('user_id') or passport.identity_key or passport.ign)


def join(link: TournamentJoinLink, user, values: dict, messenger_name: str = '', extra: dict | None = None,
         waitlist: bool = False) -> tuple[Registration, bool]:
    """Register ``user`` through ``link``. Returns (registration, created). Idempotent per user.

    ``waitlist`` is the player's own consent, given on a page that already said the event was full."""
    from apps.tournaments.services.registration_service import RegistrationService

    tournament = link.tournament
    current = existing_registration(tournament, user)
    if current:
        return current, False
    if quick_mode(tournament) != 'quick':
        raise QuickJoinError('full_form')
    from apps.tournaments.services import passport_policy
    if existing_passport(user, tournament.game) or passport_policy.passport_required(tournament):
        passport = ensure_passport(user, tournament.game, {**fixed_values(tournament), **values})
        identity = {
            'game_id': _registration_game_id(passport, values),
            'ign': _display_name(passport.metadata or {}) or passport.in_game_name or passport.ign,
        }
    else:
        identity = passport_policy.self_reported_identity(tournament, user, values)
    registration_data = {'source': 'quick_join', 'join_link_id': link.id, 'terms_agreed': True, **identity}
    if messenger_name:
        registration_data['messenger_name'] = messenger_name.strip()[:80]
    registration_data.update(extra or {})
    try:
        with transaction.atomic():
            registration = RegistrationService.register_participant(
                tournament_id=tournament.id, user=user, registration_data=registration_data,
                waitlist=waitlist,
            )
    except IntegrityError:
        current = existing_registration(tournament, user)
        if current:
            return current, False
        raise
    except ValidationError as exc:
        current = existing_registration(tournament, user)
        if current:
            return current, False
        if getattr(exc, 'code', None) == 'waitlist_confirmation_required':
            raise QuickJoinError('waitlist_confirm')  # it filled after the page was shown: ask, never queue unasked
        raise QuickJoinError('not_eligible', detail=' '.join(exc.messages))
    link.record_join()
    return registration, True
