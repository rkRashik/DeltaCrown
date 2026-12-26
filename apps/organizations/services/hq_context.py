"""Context for the Team HQ page: who is on the roster, how ready the team is, and what the viewer may do.

Permissions are decided by team_authority and enforced again by the API; this only decides what to draw.
"""
from __future__ import annotations

import json

ROLE_LABELS = {
    'OWNER': 'Owner', 'MANAGER': 'Manager', 'COACH': 'Coach', 'PLAYER': 'Player',
    'SUBSTITUTE': 'Substitute', 'ANALYST': 'Analyst', 'SCOUT': 'Scout',
}
STAFF_ROLES = {'MANAGER', 'COACH', 'ANALYST', 'SCOUT'}


def _avatar(user) -> str:
    try:
        return user.profile.avatar.url if user.profile.avatar else ''
    except Exception:
        return ''


def _ign_map(team, user_ids) -> dict:
    if not team.game_id or not user_ids:
        return {}
    try:
        from apps.user_profile.models import GameProfile
        rows = GameProfile.objects.filter(
            user_id__in=user_ids, game_id=team.game_id, status=GameProfile.STATUS_ACTIVE,
        ).values_list('user_id', 'in_game_name', 'ign')
        return {uid: (name or ign or '') for uid, name, ign in rows}
    except Exception:
        return {}


def _photo(m) -> str:
    try:
        return m.roster_image.url if m.roster_image else _avatar(m.user)
    except Exception:
        return ''


def slot_of(m) -> str:
    if m.role in STAFF_ROLES:
        return 'STAFF'
    return 'SUBSTITUTE' if (m.roster_slot == 'SUBSTITUTE' or m.role == 'SUBSTITUTE') else 'STARTER'


def build_hq_context(*, team, members, viewer, actor_flags, roster_config, join_requests, game=None, game_roles=None) -> dict:
    """members: active TeamMembership rows. actor_flags: dict with is_owner, is_admin, can_manage_roster, can_assign_managers."""
    igns = _ign_map(team, [m.user_id for m in members])
    can_manage = bool(actor_flags.get('can_manage_roster'))
    owner_level = bool(actor_flags.get('can_assign_managers'))
    rows = {'STARTER': [], 'SUBSTITUTE': [], 'STAFF': []}
    for m in members:
        slot = slot_of(m)
        is_me = m.user_id == viewer.pk
        # What the viewer may change, as the API allows it: everything, only the lineup fields, or only their own details.
        if can_manage and not is_me and (m.role not in ('OWNER', 'MANAGER') or (owner_level and m.role == 'MANAGER')):
            edit = 'full'
        elif can_manage and (is_me or owner_level):
            edit = 'lineup'
        else:
            edit = 'self' if is_me else ''
        row = {
            'id': m.pk, 'user_id': m.user_id,
            'name': m.display_name or getattr(getattr(m.user, 'profile', None), 'display_name', '') or m.user.username,
            'handle': m.user.username, 'avatar': _photo(m),
            'role': m.role, 'role_label': ROLE_LABELS.get(m.role, m.role.title()),
            'slot': slot, 'player_role': m.player_role or '', 'captain': bool(m.is_tournament_captain),
            'ign': igns.get(m.user_id, ''), 'is_me': is_me, 'editable': bool(edit),
            'hide_ownership': m.hide_ownership,
        }
        row['data'] = json.dumps({
            **{k: row[k] for k in ('id', 'name', 'role', 'slot', 'captain', 'player_role')}, 'edit': edit, 'display_name': m.display_name or '',
            'sub': ' · '.join(filter(None, [row['role_label'], row['ign']])),
        })
        rows[slot].append(row)

    need = (roster_config.min_team_size if roster_config else 1) or 1
    cap = (roster_config.max_roster_size if roster_config else 0) or 0
    have = len(rows['STARTER'])
    missing_ign = sum(1 for r in rows['STARTER'] + rows['SUBSTITUTE'] if not r['ign'])
    has_captain = any(r['captain'] for r in rows['STARTER'] + rows['SUBSTITUTE'])
    checks = [
        {'key': 'lineup', 'ok': have >= need, 'text': f'{have} starters' if have > need else f'{have} of {need} starters'},
        {'key': 'captain', 'ok': has_captain, 'text': 'Captain picked' if has_captain else 'No captain yet'},
        {'key': 'ign', 'ok': missing_ign == 0, 'text': 'In-game names set' if missing_ign == 0 else f'{missing_ign} missing an in-game name'},
    ]
    # Lineup board: filled spots first, then open spots up to what the game asks for.
    starter_slots = rows['STARTER'] + [None] * max(need - have, 0)
    sub_room = min((roster_config.max_substitutes if roster_config else 0) or 0, 5)
    sub_slots = rows['SUBSTITUTE'] + [None] * max(sub_room - len(rows['SUBSTITUTE']), 0)
    playing = rows['STARTER'] + rows['SUBSTITUTE']
    coverage = []
    for gr in (game_roles or [])[:8]:
        names = {str(gr.get('role_name') or '').lower(), str(gr.get('role_code') or '').lower()} - {''}
        coverage.append({'name': gr.get('role_name') or '',
                         'members': [r for r in playing if r['player_role'].lower() in names]})
    game_info = None
    if game is not None:
        try:
            icon = game.icon.url if getattr(game, 'icon', None) else ''
        except Exception:
            icon = ''
        game_info = {'name': game.name, 'rgb': ' '.join((getattr(game, 'primary_color_rgb', '') or '104, 73, 229').replace(',', ' ').split()), 'icon': icon,
                     'id_label': getattr(game, 'game_id_label', '') or 'In-game name'}
    everyone = rows['STARTER'] + rows['SUBSTITUTE'] + rows['STAFF']
    me = next((r for r in everyone if r['is_me']), None)
    # What the page leads with: managers run the team, coaching staff run training, players see their own spot.
    if can_manage:
        persona = 'manage'
    elif me and me['role'] in STAFF_ROLES:
        persona = 'coach'
    elif me:
        persona = 'player'
    else:
        persona = 'viewer'
    assignable = ['PLAYER', 'SUBSTITUTE', 'COACH', 'ANALYST']
    if actor_flags.get('can_assign_managers'):
        assignable.insert(0, 'MANAGER')
    return {
        'rows': rows,
        'starter_slots': starter_slots, 'sub_slots': sub_slots, 'coverage': coverage, 'game': game_info,
        'count': len(members),
        'requests': join_requests,
        'gauge': {
            'have': have, 'need': need, 'cap': cap if len(members) <= cap else 0, 'pct': round(100 * sum(c['ok'] for c in checks) / len(checks)),
            'ready': all(c['ok'] for c in checks), 'checks': checks,
        },
        'assignable_roles': [(r, ROLE_LABELS[r]) for r in assignable],
        'persona': persona, 'me': me,
        'captain': next((r['name'] for r in playing if r['captain']), ''),
        'counts': {'starters': len(rows['STARTER']), 'subs': len(rows['SUBSTITUTE']), 'staff': len(rows['STAFF'])},
        'can_manage': can_manage, 'owner_level': owner_level,
        'game_roles': [gr['role_name'] for gr in (game_roles or []) if gr.get('role_name')],
    }
