"""Import Google Form responses (CSV export) as registrations, after an organizer preview (CL-02).

Nothing is written until the organizer confirms the preview. Each row is checked the same way
Quick Join checks a player: a valid email, the game's own ID fields, and no game ID that another
account already owns. Confirmed rows go through the shared enrollment path (account, Game
Passport, RegistrationService), one transaction per row, so a bad row never blocks the others and
re-importing the same file adds nobody twice.
"""
from __future__ import annotations

import csv
import io
import re

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models.functions import Lower

from apps.tournaments.services import player_enrollment as pe
from apps.tournaments.services import quick_join_service as qj

MAX_BYTES = 1024 * 1024
MAX_ROWS = 500
NEW, EXISTING, REGISTERED, DUPLICATE, INVALID, ID_TAKEN = 'new', 'existing', 'registered', 'duplicate', 'invalid', 'id_taken'
IMPORTABLE = (NEW, EXISTING)
EMAIL, MESSENGER = 'email', 'messenger'
# Header words that point at a column, besides the field's own label.
HINTS = {
    EMAIL: ('email', 'e-mail', 'mail'),
    MESSENGER: ('messenger', 'facebook', 'fb'),
    'user_id': ('user id', 'konami', 'game id', 'player id', 'uid'),
    'ign': ('in-game name', 'in game name', 'ign', 'name'),
}


class ResponseImportError(Exception):
    pass


def read_csv(upload) -> tuple[list[str], list[list[str]]]:
    if upload.size > MAX_BYTES:
        raise ResponseImportError('The file is over 1 MB. Export only the response sheet.')
    try:
        text = upload.read().decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ResponseImportError('Save the file as CSV (UTF-8) and try again.')
    rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise ResponseImportError('The file has no responses.')
    if len(rows) - 1 > MAX_ROWS:
        raise ResponseImportError(f'Up to {MAX_ROWS} responses per file.')
    return [h.strip() for h in rows[0]], rows[1:]


def _norm(text: str) -> str:
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9@\- ]', ' ', (text or '').lower())).strip()


def columns_for(tournament) -> list[dict]:
    """What the organizer maps: email, the game's ID fields, optional Messenger name."""
    fields = qj.identity_fields(tournament.game, None, tournament)
    cols = [{'key': EMAIL, 'label': 'Email', 'required': True}]
    cols += [{'key': f.name, 'label': f.label, 'required': f.required} for f in fields]
    cols.append({'key': MESSENGER, 'label': 'Messenger name', 'required': False})
    return cols


def guess_mapping(headers: list[str], columns: list[dict]) -> dict:
    """Best guess of which header feeds each column; the organizer can change it in the preview."""
    mapping, used = {}, set()
    normed = [_norm(h) for h in headers]
    for col in columns:
        words = [_norm(col['label']), _norm(col['key'].replace('_', ' '))] + list(HINTS.get(col['key'], ()))
        if col['key'] not in (EMAIL, MESSENGER) and any(h in col['key'] for h in ('name', 'ign')):
            words += list(HINTS['ign'])
        for word in words:
            hit = next((i for i, h in enumerate(normed) if i not in used and word and word in h
                        and not (col['key'] != EMAIL and 'email' in h)
                        and not (col['key'] != MESSENGER and any(m in h for m in ('messenger', 'facebook')))), None)
            if hit is not None:
                mapping[col['key']] = hit
                used.add(hit)
                break
    return mapping


def preview(tournament, rows: list[list[str]], mapping: dict) -> list[dict]:
    """One entry per response with what importing it would do. Writes nothing."""
    from apps.user_profile.models import GameProfile
    from apps.user_profile.views.game_passports_api import derive_identity_key
    User = get_user_model()
    game = tournament.game
    fields = qj.identity_fields(game, None, tournament)
    fixed = qj.fixed_values(tournament)

    def cell(row, key):
        i = mapping.get(key)
        return row[i].strip() if i is not None and i < len(row) else ''

    emails = {cell(r, EMAIL).lower() for r in rows if cell(r, EMAIL)}
    users = ({u.email.lower(): u for u in User.objects.annotate(email_l=Lower('email')).filter(email_l__in=emails)}
             if emails else {})
    seen_email, seen_id, out = {}, {}, []
    for n, row in enumerate(rows, start=2):  # row 1 is the header, as in the sheet
        email = cell(row, EMAIL).lower()
        raw = {f.name: cell(row, f.name) for f in fields}
        entry = {'row': n, 'email': email, 'values': raw, 'messenger': cell(row, MESSENGER)[:80],
                 'username': '', 'status': NEW, 'note': ''}
        out.append(entry)
        try:
            validate_email(email)
        except ValidationError:
            entry.update(status=INVALID, note='Email missing or not valid')
            continue
        if email in seen_email:
            entry.update(status=DUPLICATE, note=f'Same email as row {seen_email[email]}')
            continue
        seen_email[email] = n
        user = users.get(email)
        if user:
            entry['username'] = user.username
            if qj.existing_registration(tournament, user):
                entry.update(status=REGISTERED, note='Already registered')
                continue
            if qj.existing_passport(user, game):
                entry.update(status=EXISTING, note='Uses their Game Passport')
                continue
        try:
            values = qj.clean_identity(fields, raw)
        except qj.QuickJoinError as exc:
            name, problem = next(iter(exc.field_errors.items()))
            label = next((f.label for f in fields if f.name == name), name)
            entry.update(status=INVALID, note=f'{label}: {"missing" if problem == "field_required" else problem}')
            continue
        entry['values'] = values
        try:
            key, _ = derive_identity_key(game, {**fixed, **values})
        except ValidationError:
            key = ''
        if key:
            if key in seen_id:
                entry.update(status=DUPLICATE, note=f'Same game ID as row {seen_id[key]}')
                continue
            seen_id[key] = n
            owners = GameProfile.objects.filter(game=game, identity_key=key)
            if (owners.exclude(user=user) if user else owners).exists():
                entry.update(status=ID_TAKEN, note='Game ID belongs to another account')
                continue
        entry['status'] = EXISTING if user else NEW
    return out


def run_import(actor, tournament, entries: list[dict], selected_rows: set[int], *, confirm: bool) -> dict:
    """Enroll the selected importable rows. Returns counts and per-row problems."""
    from apps.accounts.views import unique_username_from
    added, skipped, problems = 0, 0, []
    for entry in entries:
        if entry['row'] not in selected_rows or entry['status'] not in IMPORTABLE:
            continue
        try:
            with transaction.atomic():
                # Email match wins; a new account is named after the player, never after the email.
                user, _ = pe.find_or_create_player(unique_username_from(_name(entry) or 'player'), entry['email'])
                passport = qj.ensure_passport(user, tournament.game, {**qj.fixed_values(tournament), **entry['values']})
                extra = {'messenger_name': entry['messenger']} if entry['messenger'] else {}
                registration = pe.register(
                    actor, user, tournament, confirm=confirm, source='import', extra=extra,
                    game_id=qj._registration_game_id(passport, entry['values']),
                    ign=qj._display_name(passport.metadata or {}) or passport.in_game_name or passport.ign,
                )
        except (pe.EnrollError, qj.QuickJoinError) as exc:
            problems.append({'row': entry['row'], 'email': entry['email'],
                             'note': str(exc) if isinstance(exc, pe.EnrollError) else 'Game ID problem'})
            continue
        if registration is None:
            skipped += 1
        else:
            added += 1
    return {'added': added, 'skipped': skipped, 'problems': problems}


def _name(entry) -> str:
    return next((v for k, v in entry['values'].items() if k in qj.IGN_FIELDS and v), '')
