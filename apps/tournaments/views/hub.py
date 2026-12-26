"""
Tournament Hub — Participant Dashboard & Match Lobby.

The Hub is the player's unified "Mission Control" combining:
- Command Center (overview, countdown, announcements)
- Match Lobby (check-in, veto, result submission)
- Squad Management (roster, diagnostics)
- Tournament Intel (bracket, standings, schedule)

This replaces the Sprint 5 lobby (checkin.py) and Sprint 10 lobby (lobby.py)
with a single, SPA-style page driven by JSON API endpoints for real-time data.
"""

import json
import logging
from datetime import timedelta
from urllib.parse import urlencode

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.cache import cache
from django.contrib.auth import get_user_model
from django.db import models
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.dateparse import parse_datetime
from django.utils.decorators import method_decorator
from django.utils import timezone
from django.views import View
from django.views.decorators.csrf import csrf_protect
from django.contrib import messages

from apps.tournaments.models import (
    Tournament,
    Registration,
    TournamentLobby,
    CheckIn,
    TournamentAnnouncement,
    TournamentSponsor,
    PrizeClaim,
    HubSupportTicket,
    RescheduleRequest,
)
from apps.tournaments.models.staffing import TournamentStaffAssignment
from apps.notifications.models import Notification
from apps.tournaments.models.bracket import Bracket, BracketNode
from apps.tournaments.models.group import Group, GroupStanding
from apps.tournaments.models.match import Match
from apps.tournaments.models.prize import PrizeTransaction
from apps.tournaments.services.lobby_service import LobbyService
from apps.tournaments.views.detail import participant_checkin
from apps.tournaments.services.rich_text import render_rich_text
from apps.tournaments.services.match_lobby_service import ensure_match_lobby_info, hydrate_match_lobby_info, public_lobby_info
from apps.tournaments.services.match_read_model import shootout_score
from apps.common.display_time import format_local

logger = logging.getLogger(__name__)


# ────────────────────────────────────────────────────────────
# Presence helper (sync Redis check for hub API)
# ────────────────────────────────────────────────────────────
_sync_redis_presence = None


def _get_sync_redis_presence():
    """Return a sync Redis client pointing at presence DB 2, or None."""
    import os
    global _sync_redis_presence  # noqa: PLW0603
    if _sync_redis_presence is not None:
        return _sync_redis_presence
    try:
        import redis as sync_redis
        base_url = os.getenv("REDIS_URL", "")
        if not base_url:
            return None
        from deltacrown.settings import _redis_url_with_db
        url = _redis_url_with_db(base_url, 2)
        _sync_redis_presence = sync_redis.Redis.from_url(url, decode_responses=True, socket_timeout=1)
        return _sync_redis_presence
    except Exception:
        return None


def match_next_step(state, *, opponent_known, has_time, lobby_open, submission_status='', i_submitted=False, opponent_submitted=False):
    """What the viewer has to do (or wait for) in one of their matches. One decision for every hub surface.

    Returns ``(code, tone)``; the client turns the code into words with the local kick-off time. Tones: ``wait`` (nothing to
    do yet), ``action`` (the viewer must act), ``live``, ``alert`` (needs staff or attention) and ``done``. Both sides report
    their own score in the match room (blind until both are in), so the viewer either still has to report or waits for the other side.
    """
    state = str(state or '')
    if state == 'completed':
        return 'completed', 'done'
    if state in ('forfeit', 'cancelled'):
        return state, 'done'
    if state == 'disputed' or submission_status in ('disputed', 'under_review'):
        return 'disputed', 'alert'
    if not opponent_known:
        return 'opponent_pending', 'wait'
    if i_submitted:
        return 'awaiting_opponent_report', 'wait'
    if state == 'pending_result' or opponent_submitted:
        return 'report_result', 'action'
    if state == 'live':
        return 'in_progress', 'live'
    if state == 'ready' or lobby_open:
        return 'enter_room', 'action'
    if state == 'check_in':
        return 'check_in', 'action'
    return ('scheduled', 'wait') if has_time else ('awaiting_schedule', 'wait')


def _next_step_payload(match, viewer_is_player, lobby_open, submission, user, my_ids):
    submissions = submission or []
    mine = [x for x in submissions if x.submitted_by_user_id == getattr(user, 'id', None)
            or (x.submitted_by_team_id and x.submitted_by_team_id in (my_ids or ()))]
    theirs = [x for x in submissions if x not in mine]
    flagged = next((x.status for x in submissions if x.status in ('disputed', 'under_review')), '')
    code, tone = match_next_step(
        match.state, opponent_known=bool(match.participant1_id and match.participant2_id), has_time=bool(match.scheduled_time),
        lobby_open=bool(lobby_open), submission_status=flagged, i_submitted=bool(mine), opponent_submitted=bool(theirs))
    # Only the players act; staff and spectators just read the state.
    return {'code': code, 'tone': tone if viewer_is_player else ('done' if tone == 'done' else 'wait'),
            'viewer_is_player': bool(viewer_is_player), 'opponent_submitted': bool(theirs)}


def _bulk_match_presence(match_ids):
    """
    For a list of match IDs, return {match_id: set_of_user_ids_online}.
    Falls back to in-memory presence when Redis is unavailable.
    """
    result = {mid: set() for mid in match_ids}
    if not match_ids:
        return result

    rds = _get_sync_redis_presence()
    if rds:
        try:
            for mid in match_ids:
                pattern = f"presence:match:{mid}:user:*"
                cursor = 0
                while True:
                    cursor, keys = rds.scan(cursor=cursor, match=pattern, count=50)
                    for k in keys:
                        parts = k.rsplit(":", 1)
                        if len(parts) == 2:
                            try:
                                result[mid].add(int(parts[1]))
                            except (ValueError, TypeError):
                                pass
                    if cursor == 0:
                        break
            return result
        except Exception:
            pass

    # Fallback: in-memory presence
    try:
        from apps.match_engine.consumers import _memory_presence_scan
        for mid in match_ids:
            for key, _val in _memory_presence_scan(f"presence:match:{mid}:user:*"):
                parts = key.rsplit(":", 1)
                if len(parts) == 2:
                    try:
                        result[mid].add(int(parts[1]))
                    except (ValueError, TypeError):
                        pass
    except Exception:
        pass
    return result


def _is_mobile_hub_request(request):
    ua = str(request.META.get('HTTP_USER_AGENT') or '').lower()
    if not ua:
        return False
    mobile_tokens = ('android', 'iphone', 'ipad', 'ipod', 'mobile', 'opera mini', 'iemobile')
    return any(token in ua for token in mobile_tokens)


# ────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────

def _is_tournament_staff_or_organizer(user, tournament):
    """Check if user is the organizer, a site admin, or assigned tournament staff."""
    if not user or not user.is_authenticated:
        return False
    # Organizer / superuser / site staff
    if user == tournament.organizer or user.is_staff or user.is_superuser:
        return True
    # Phase 7 StaffAssignment (canonical)
    if TournamentStaffAssignment.objects.filter(
        tournament=tournament,
        user=user,
        is_active=True,
    ).exists():
        return True
    return False


def _hub_lobby(tournament):
    """The event's lobby row; when none exists (nothing creates one), an unsaved one
    built from the event's own check-in settings so the Hub can offer check-in."""
    lobby = getattr(tournament, 'lobby', None)
    start = tournament.tournament_start
    if lobby or not (tournament.enable_check_in and start):
        return lobby
    return TournamentLobby(
        check_in_required=True,
        check_in_opens_at=start - timedelta(minutes=tournament.check_in_minutes_before or 60),
        check_in_closes_at=start - timedelta(minutes=tournament.check_in_closes_minutes_before or 0),
    )


def _hub_check_in_record(tournament, registration, user):
    """The viewer's check-in; without a lobby row it lives on the registration."""
    if not getattr(tournament, 'lobby', None):
        return CheckIn(is_checked_in=registration.checked_in) if registration else None
    if tournament.participation_type == 'team' and registration and registration.team_id:
        return CheckIn.objects.filter(tournament=tournament, team_id=registration.team_id, is_deleted=False).first()
    return CheckIn.objects.filter(tournament=tournament, user=user, is_deleted=False).first()


def _get_user_registration(user, tournament):
    """Return the user's active Registration for this tournament (individual or team)."""
    from apps.organizations.models import TeamMembership

    reg = Registration.objects.filter(
        user=user,
        tournament=tournament,
        is_deleted=False,
        status__in=[
            Registration.PENDING,
            Registration.PAYMENT_SUBMITTED,
            Registration.CONFIRMED,
            Registration.AUTO_APPROVED,
            Registration.NEEDS_REVIEW,
            Registration.WAITLISTED,
        ],
    ).first()
    if reg:
        return reg

    # Check team registrations
    user_team_ids = TeamMembership.objects.filter(
        user=user,
        status=TeamMembership.Status.ACTIVE,
    ).values_list('team_id', flat=True)

    return Registration.objects.filter(
        tournament=tournament,
        team_id__in=user_team_ids,
        is_deleted=False,
        status__in=[
            Registration.PENDING,
            Registration.PAYMENT_SUBMITTED,
            Registration.CONFIRMED,
            Registration.AUTO_APPROVED,
            Registration.NEEDS_REVIEW,
            Registration.WAITLISTED,
        ],
    ).first()


def _resolve_hub_view_mode(request, tournament, registration):
    """Resolve whether this Hub request should render as staff or participant view."""
    is_staff_or_organizer = _is_tournament_staff_or_organizer(request.user, tournament)
    # Participant view requires a confirmed/auto-approved registration — prevent
    # privilege escalation via view_as=participant for unconfirmed or waitlisted users.
    has_confirmed_registration = bool(
        registration
        and registration.status in (Registration.CONFIRMED, Registration.AUTO_APPROVED)
    )
    can_toggle_view_mode = bool(is_staff_or_organizer and has_confirmed_registration)
    view_as = (request.GET.get('view_as') or '').strip().lower()

    # Dual-role users default to participant view on mobile unless they explicitly request staff view.
    if can_toggle_view_mode and not view_as and _is_mobile_hub_request(request):
        view_as = 'participant'

    is_participant_view = can_toggle_view_mode and view_as == 'participant'
    is_staff_view = bool(is_staff_or_organizer and not is_participant_view)

    query_suffix = ''
    if is_participant_view:
        query_suffix = '?' + urlencode({'view_as': 'participant'})

    return {
        'is_staff_or_organizer': is_staff_or_organizer,
        'is_staff_view': is_staff_view,
        'is_participant_view': is_participant_view,
        'can_toggle_view_mode': can_toggle_view_mode,
        'query_suffix': query_suffix,
    }


def _get_verification_policy(tournament):
    config = tournament.config if isinstance(tournament.config, dict) else {}
    return config.get('verification_policy') if isinstance(config.get('verification_policy'), dict) else {}


def _free_entry_requires_team_verification(tournament):
    policy = _get_verification_policy(tournament)
    return bool(policy.get('free_entry_requires_team_verification', False))


def _resolve_solo_ready_state(tournament, registration):
    if not registration:
        return False

    reg_data = registration.registration_data or {}
    custom_fields = reg_data.get('custom_fields') if isinstance(reg_data.get('custom_fields'), dict) else {}
    game_id = (
        reg_data.get('game_id')
        or reg_data.get('in_game_id')
        or custom_fields.get('in_game_id')
        or custom_fields.get('game_id')
        or ''
    )
    if str(game_id).strip():
        return True

    user = getattr(registration, 'user', None)
    if user and tournament.game:
        try:
            from apps.user_profile.services.game_passport_service import GamePassportService

            passport = GamePassportService.get_passport(user, tournament.game.slug)
            return bool(passport and passport.ign)
        except Exception:
            return False

    return False


def _resolve_team_ready_state(tournament, registration):
    if not registration:
        return False

    try:
        from apps.games.services import game_service

        rl = game_service.get_roster_limits(tournament.game)
        min_roster = rl.get('min_team_size', 1)
    except Exception:
        min_roster = 1

    snapshot = registration.lineup_snapshot or []
    if isinstance(snapshot, list) and snapshot:
        user_ids = [e.get('user_id') for e in snapshot if e.get('user_id')]
        passport_map = {}
        if tournament.game and user_ids:
            try:
                from apps.user_profile.services.game_passport_service import GamePassportService

                passport_map = GamePassportService.get_passports_bulk(user_ids, tournament.game.slug)
            except Exception:
                passport_map = {}

        starters = 0
        missing_game = False
        for entry in snapshot:
            slot = str(entry.get('roster_slot') or 'STARTER').upper()
            if slot in ('STARTER', ''):
                starters += 1
            elif slot != 'SUBSTITUTE':
                continue

            game_id = (entry.get('game_id') or entry.get('ign') or '').strip()
            if not game_id:
                uid = entry.get('user_id')
                passport = passport_map.get(uid) if uid else None
                if passport and passport.ign:
                    game_id = passport.ign
            if slot in ('STARTER', 'SUBSTITUTE') and not game_id:
                missing_game = True

        if starters < min_roster:
            return False
        if missing_game:
            return False
        return True

    if not registration.team_id:
        return False

    from apps.organizations.models import TeamMembership

    members = TeamMembership.objects.filter(
        team_id=registration.team_id,
        status=TeamMembership.Status.ACTIVE,
    )
    user_ids = [m.user_id for m in members]
    passport_map = {}
    if tournament.game and user_ids:
        try:
            from apps.user_profile.services.game_passport_service import GamePassportService

            passport_map = GamePassportService.get_passports_bulk(user_ids, tournament.game.slug)
        except Exception:
            passport_map = {}

    starters = 0
    missing_game = False
    for m in members:
        slot = m.roster_slot or 'STARTER'
        if m.role in ('HEAD_COACH', 'COACH'):
            slot = 'COACH'
        elif m.role == 'MANAGER' and m.roster_slot:
            slot = m.roster_slot
        slot = str(slot or '').upper()

        if slot in ('STARTER', ''):
            starters += 1
        if slot in ('STARTER', 'SUBSTITUTE'):
            passport = passport_map.get(m.user_id)
            if not (passport and passport.ign):
                missing_game = True

    if starters < min_roster:
        return False
    if missing_game:
        return False
    return True


def _resolve_free_entry_ready_state(tournament, registration, roster_ready=None, solo_ready=None):
    if not _free_entry_requires_team_verification(tournament):
        return True

    is_team = tournament.participation_type == Tournament.TEAM
    if is_team:
        if roster_ready is None:
            roster_ready = _resolve_team_ready_state(tournament, registration)
        return bool(roster_ready)

    if solo_ready is None:
        solo_ready = _resolve_solo_ready_state(tournament, registration)
    return bool(solo_ready)


def _resolve_squad_comms_link(registration, team=None):
    reg_data = registration.registration_data if registration else {}

    def _clean(value):
        return str(value or '').strip()

    url = _clean(reg_data.get('discord_url'))
    if url:
        return url, 'Discord'

    url = _clean(reg_data.get('comms_url'))
    if url:
        return url, 'Comms'

    channels = reg_data.get('communication_channels')
    if isinstance(channels, dict):
        for key, value in channels.items():
            url = _clean(value)
            if url:
                label = str(key or 'Comms').replace('_', ' ').title()
                return url, label
    if isinstance(channels, list):
        for entry in channels:
            if not isinstance(entry, dict):
                continue
            url = _clean(entry.get('url') or entry.get('link'))
            if url:
                label = entry.get('label') or entry.get('platform') or 'Comms'
                return url, str(label)

    if team:
        url = _clean(getattr(team, 'discord_url', '') or getattr(team, 'comms_url', ''))
        if url:
            label = 'Discord' if _clean(getattr(team, 'discord_url', '')) else 'Comms'
            return url, label

    return '', ''


def _build_missing_id_reminder(display_name, tournament_name, settings_url, hub_url, profile_url=''):
    safe_name = str(display_name or 'player').strip()
    safe_tournament = str(tournament_name or 'the tournament').strip()
    lines = [
        f"Hey {safe_name}, your Game ID is missing for {safe_tournament}.",
        f"Please add your Game Passport here: {settings_url}.",
    ]
    if profile_url:
        lines.append(f"Public passport page: {profile_url}.")
    if hub_url:
        lines.append(f"Return to the Hub to confirm: {hub_url}.")
    lines.append("Let the captain know once it is updated.")
    return " ".join(lines)


def _is_registration_verified_for_critical_actions(registration, tournament, *, roster_ready=None, solo_ready=None):
    """Return True if critical Hub actions should be unlocked for this registration."""
    if not registration:
        return False

    if registration.status in (Registration.CONFIRMED, Registration.AUTO_APPROVED):
        return True

    if registration.status in (Registration.WAITLISTED, Registration.DRAFT):
        return False

    if not tournament.has_entry_fee:
        return _resolve_free_entry_ready_state(
            tournament,
            registration,
            roster_ready=roster_ready,
            solo_ready=solo_ready,
        )

    return False


def _critical_lock_reason(registration, tournament, *, roster_ready=None, solo_ready=None):
    if not registration:
        return 'Registration required before critical actions are available.'

    payment = getattr(registration, 'payment', None)

    if registration.status == Registration.WAITLISTED:
        return 'You are currently on the waitlist. Full Hub actions unlock after call-up.'

    if not tournament.has_entry_fee:
        if _free_entry_requires_team_verification(tournament):
            is_team = tournament.participation_type == Tournament.TEAM
            if is_team:
                if roster_ready is None:
                    roster_ready = _resolve_team_ready_state(tournament, registration)
                if not roster_ready:
                    return 'Roster verification required. Add starters and complete missing Game IDs to unlock Hub actions.'
            else:
                if solo_ready is None:
                    solo_ready = _resolve_solo_ready_state(tournament, registration)
                if not solo_ready:
                    return 'Game ID verification required. Add your game passport to unlock Hub actions.'

        status_map = {
            Registration.NEEDS_REVIEW: 'Your registration is under manual review. Critical actions are locked for now.',
            Registration.SUBMITTED: 'Your registration submission is still processing. Critical actions are locked.',
            Registration.DRAFT: 'Complete your registration first. Critical actions are locked.',
        }
        return status_map.get(registration.status, 'Registration is pending review. Critical actions are locked for now.')

    if registration.status == Registration.PENDING:
        if payment and payment.status == 'rejected':
            return 'Your payment was rejected. Please resubmit payment from Quick Actions to unlock Hub actions.'
        if payment and payment.status in ('pending', 'submitted'):
            return 'Payment verification is pending. Critical actions are locked until verification completes.'
        return 'Complete your tournament payment from Quick Actions to unlock critical Hub actions.'

    status_map = {
        Registration.PAYMENT_SUBMITTED: 'Payment verification is pending. Critical actions are locked until verification completes.',
        Registration.NEEDS_REVIEW: 'Your registration is under manual review. Critical actions are locked for now.',
        Registration.SUBMITTED: 'Your registration submission is still processing. Critical actions are locked.',
        Registration.DRAFT: 'Complete your registration first. Critical actions are locked.',
    }
    return status_map.get(registration.status, 'Critical actions are currently locked for this registration state.')


def _critical_actions_locked(user, tournament, registration, *, roster_ready=None, solo_ready=None):
    if _is_tournament_staff_or_organizer(user, tournament):
        return False
    return not _is_registration_verified_for_critical_actions(
        registration,
        tournament,
        roster_ready=roster_ready,
        solo_ready=solo_ready,
    )


def _forbidden_if_critical_locked(request, tournament, registration, *, roster_ready=None, solo_ready=None):
    if _critical_actions_locked(
        request.user,
        tournament,
        registration,
        roster_ready=roster_ready,
        solo_ready=solo_ready,
    ):
        return JsonResponse({
            'error': 'critical_actions_locked',
            'reason': _critical_lock_reason(
                registration,
                tournament,
                roster_ready=roster_ready,
                solo_ready=solo_ready,
            ),
        }, status=403)
    return None


def _announcement_visuals_from_text(title, message, is_important=False):
    text = f"{title or ''} {message or ''}".lower()
    if is_important or any(k in text for k in ('urgent', 'immediate', 'asap', 'critical', 'now')):
        return {'type': 'urgent', 'icon': 'siren', 'symbol': '🚨'}
    if any(k in text for k in ('draw', 'group draw', 'bracket', 'seed', 'schedule', 'time')):
        return {'type': 'warning', 'icon': 'calendar-clock', 'symbol': '📅'}
    if any(k in text for k in ('live', 'stream', 'broadcast', 'watch')):
        return {'type': 'info', 'icon': 'radio', 'symbol': '📡'}
    if any(k in text for k in ('result', 'winner', 'qualified', 'complete', 'final')):
        return {'type': 'success', 'icon': 'trophy', 'symbol': '🏆'}
    if any(k in text for k in ('check-in', 'check in', 'attendance', 'confirm')):
        return {'type': 'warning', 'icon': 'user-check', 'symbol': '✅'}
    return {'type': 'info', 'icon': 'megaphone', 'symbol': '📣'}


def _announcement_numeric_id(raw_id):
    token = str(raw_id or '').strip()
    if not token:
        return 0

    tail = token.rsplit('-', 1)[-1]
    try:
        return int(tail)
    except (TypeError, ValueError):
        return 0


def _announcement_sort_tuple(entry):
    return (
        float(entry.get('sort_ts') or 0),
        _announcement_numeric_id(entry.get('id')),
        str(entry.get('id') or ''),
    )


def _build_hub_announcements(
    tournament,
    now=None,
    limit=20,
    offset=0,
    user=None,
    registration=None,
    include_derived=True,
):
    now = now or timezone.now()
    items = []
    limit = max(1, int(limit or 20))
    offset = max(0, int(offset or 0))

    fetch_limit = max(1, limit + offset)
    toc_rows = TournamentAnnouncement.objects.filter(
        tournament=tournament,
    ).select_related('created_by').order_by('-created_at', '-id')[:fetch_limit]

    for row in toc_rows:
        visuals = _announcement_visuals_from_text(row.title, row.message, row.is_important)
        items.append({
            'id': f'toc-{row.id}',
            'title': row.title,
            'message': row.message,
            'type': visuals['type'],
            'icon': visuals['icon'],
            'symbol': visuals['symbol'],
            'is_pinned': bool(row.is_pinned),
            'is_important': bool(row.is_important),
            'posted_by': row.created_by.username if row.created_by else 'Organizer',
            'created_at': row.created_at.isoformat() if row.created_at else None,
            'sort_ts': (row.created_at.timestamp() if row.created_at else 0),
            'time_ago': _time_ago(row.created_at, now) if row.created_at else '',
        })

    if user and getattr(user, 'is_authenticated', False):
        alert_qs = Notification.objects.filter(
            recipient=user,
            tournament_id=tournament.id,
            event='toc_alert',
        ).order_by('-created_at')[:10]

        for alert in alert_qs:
            title_text = (getattr(alert, 'title', '') or 'TOC Alert').strip()
            body_text = (
                (getattr(alert, 'body', '') or '').strip()
                or (getattr(alert, 'message', '') or '').strip()
            )
            is_important = str(getattr(alert, 'priority', '')).upper() in ('HIGH', 'CRITICAL')
            visuals = _announcement_visuals_from_text(title_text, body_text, is_important)
            items.append({
                'id': f'alert-{alert.id}',
                'title': title_text,
                'message': body_text,
                'type': visuals['type'],
                'icon': visuals['icon'],
                'symbol': visuals['symbol'],
                'is_pinned': False,
                'is_important': is_important,
                'posted_by': 'Organizer',
                'created_at': alert.created_at.isoformat() if alert.created_at else None,
                'sort_ts': (alert.created_at.timestamp() if alert.created_at else 0),
                'time_ago': _time_ago(alert.created_at, now) if alert.created_at else '',
                'scope': 'personal',
            })

    # Append derived lifecycle events (global + personal) only for SSR strips.
    if include_derived:
        try:
            from apps.tournaments.services.lifecycle_announcements import (
                derive_participant_events,
                derive_tournament_events,
            )
            color_to_type = {'emerald': 'success', 'amber': 'warning', 'red': 'urgent', 'cyan': 'info'}
            color_to_symbol = {'emerald': '✓', 'amber': '⚡', 'red': '⚠', 'cyan': 'ℹ'}

            # Respect organizer automation config
            auto_config = (getattr(tournament, 'config', None) or {}).get('announcement_automation', {})

            def _is_enabled(evt_type):
                return auto_config.get(evt_type, {}).get('enabled', True)

            def _custom_msg(evt):
                custom = auto_config.get(evt['event_type'], {}).get('custom_message')
                return custom if custom else evt['message']

            for evt in derive_tournament_events(tournament, now=now):
                if not _is_enabled(evt['event_type']):
                    continue
                items.append({
                    'id': f'lifecycle-{evt["event_type"]}',
                    'title': evt['title'],
                    'message': _custom_msg(evt),
                    'type': color_to_type.get(evt.get('color'), 'info'),
                    'icon': evt.get('icon', 'info'),
                    'symbol': color_to_symbol.get(evt.get('color'), 'ℹ'),
                    'is_pinned': False,
                    'is_important': evt.get('urgent', False),
                    'posted_by': 'System',
                    'created_at': evt['timestamp'].isoformat() if evt.get('timestamp') else None,
                    'sort_ts': evt['timestamp'].timestamp() if evt.get('timestamp') else 0,
                    'time_ago': _time_ago(evt['timestamp'], now) if evt.get('timestamp') else '',
                    'is_derived': True,
                    'scope': evt.get('scope', 'global'),
                })

            if user or registration:
                for evt in derive_participant_events(tournament, user=user, registration=registration, now=now):
                    if not _is_enabled(evt['event_type']):
                        continue
                    items.append({
                        'id': f'personal-{evt["event_type"]}',
                        'title': evt['title'],
                        'message': _custom_msg(evt),
                        'type': color_to_type.get(evt.get('color'), 'info'),
                        'icon': evt.get('icon', 'info'),
                        'symbol': color_to_symbol.get(evt.get('color'), 'ℹ'),
                        'is_pinned': False,
                        'is_important': evt.get('urgent', False),
                        'posted_by': 'System',
                        'created_at': evt['timestamp'].isoformat() if evt.get('timestamp') else None,
                        'sort_ts': evt['timestamp'].timestamp() if evt.get('timestamp') else 0,
                        'time_ago': _time_ago(evt['timestamp'], now) if evt.get('timestamp') else '',
                        'is_derived': True,
                        'scope': 'personal',
                    })
        except Exception:
            logger.warning("Failed to derive lifecycle events for HUB announcements", exc_info=True)

    deduped_by_id = {}
    for entry in items:
        key = str(entry.get('id') or '')
        if not key:
            continue

        existing = deduped_by_id.get(key)
        if existing is None or _announcement_sort_tuple(entry) > _announcement_sort_tuple(existing):
            deduped_by_id[key] = entry

    items = list(deduped_by_id.values())

    # Canonical order: strict newest-first by persisted/derived timestamp with deterministic id tiebreak.
    items.sort(key=_announcement_sort_tuple, reverse=True)

    if include_derived:
        return items[offset:offset + limit + 20]  # allow extra rows for lifecycle strips
    return items[offset:offset + limit]


def _format_currency_amount(value):
    if value is None or value == '':
        return ''
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return str(value)


def _resolve_hub_participant_ids(tournament, registration, user):
    """Ids on this tournament's matches that name the viewer (see result_identity.viewer_participant_ids)."""
    from apps.tournaments.services.result_identity import viewer_participant_ids
    return viewer_participant_ids(tournament, registration, user)


def _resolve_hub_participant_id(tournament, registration, user):
    ids = _resolve_hub_participant_ids(tournament, registration, user)
    if len(ids) > 1:
        ids = {registration.id} & ids or ids
    return next(iter(sorted(ids)), None)


def _resolve_lifecycle_outcome_signal(tournament, registration, user, now):
    try:
        from apps.tournaments.services.lifecycle_announcements import (
            EVENT_ADVANCED,
            EVENT_ELIMINATED,
            derive_participant_events,
        )

        participant_events = derive_participant_events(
            tournament,
            user=user,
            registration=registration,
            now=now,
        )
    except Exception:
        return None

    if not participant_events:
        return None

    eliminated = next(
        (evt for evt in participant_events if evt.get('event_type') == EVENT_ELIMINATED),
        None,
    )
    if eliminated:
        return {
            'state': 'eliminated',
            'title': eliminated.get('title') or 'Eliminated',
            'message': eliminated.get('message') or 'Your tournament run has ended.',
            'source': 'announcement_signal',
            'event_type': eliminated.get('event_type') or EVENT_ELIMINATED,
        }

    advanced = next(
        (evt for evt in participant_events if evt.get('event_type') == EVENT_ADVANCED),
        None,
    )
    if advanced:
        return {
            'state': 'advanced',
            'title': advanced.get('title') or 'Advanced in Bracket',
            'message': advanced.get('message') or 'You advanced to the next round.',
            'source': 'announcement_signal',
            'event_type': advanced.get('event_type') or EVENT_ADVANCED,
        }

    return None


def _build_hub_outcome_experience(
    tournament,
    *,
    outcome_state,
    match_id=None,
    opponent_name='',
    round_name='',
    next_round_name='',
    source='terminal_match',
):
    safe_opponent = str(opponent_name or 'your opponent').strip()
    safe_round = str(round_name or '').strip()
    safe_next_round = str(next_round_name or '').strip()

    key_seed = f'match-{match_id}' if match_id else f'signal-{outcome_state}'
    experience_key = f'{tournament.id}:{outcome_state}:{key_seed}'

    if outcome_state == 'advanced':
        round_fragment = f' in {safe_round}' if safe_round else ''
        if safe_next_round:
            spotlight_body = f'You defeated {safe_opponent}{round_fragment} and advanced to {safe_next_round}.'
            persistent_body = f'Advanced to {safe_next_round}. Track bracket movement and prep your next assignment.'
            community_draft = (
                f'Just advanced in {tournament.name} to {safe_next_round}. '
                'Appreciate the support and locked in for the next one.'
            )
        else:
            spotlight_body = f'You defeated {safe_opponent}{round_fragment} and moved forward in the bracket.'
            persistent_body = 'Victory secured. Keep momentum and watch for your next assignment update.'
            community_draft = (
                f'Big win in {tournament.name} today. '
                'Grateful for the support and ready for the next challenge.'
            )

        return {
            'enabled': True,
            'key': experience_key,
            'state': 'advanced',
            'source': source,
            'spotlight': {
                'enabled': True,
                'title': 'Victory Confirmed',
                'body': spotlight_body,
                'dismiss_label': 'Continue',
            },
            'persistent': {
                'title': 'Journey Update',
                'body': persistent_body,
            },
            'ctas': [
                {'action': 'open_bracket', 'label': 'Open Bracket'},
                {'action': 'open_matches', 'label': 'View Next Assignment'},
                {'action': 'open_announcements', 'label': 'Announcements'},
            ],
            'community_post_suggestion': community_draft,
        }

    round_fragment = f' in {safe_round}' if safe_round else ''
    spotlight_body = f'You were eliminated by {safe_opponent}{round_fragment}. Respect the run and reload for the next tournament.'
    persistent_body = 'Tournament run ended. Review bracket outcomes, standings, and support paths if you need follow-up.'
    community_draft = (
        f'Tough loss in {tournament.name}, but respect to {safe_opponent}. '
        'Appreciate everyone following the run. I will be back stronger next time.'
    )

    return {
        'enabled': True,
        'key': experience_key,
        'state': 'eliminated',
        'source': source,
        'spotlight': {
            'enabled': True,
            'title': 'Run Complete',
            'body': spotlight_body,
            'dismiss_label': 'Got It',
        },
        'persistent': {
            'title': 'Result Summary',
            'body': persistent_body,
        },
        'ctas': [
            {'action': 'open_bracket', 'label': 'Open Bracket'},
            {'action': 'open_standings', 'label': 'Standings'},
            {'action': 'open_support', 'label': 'Support'},
        ],
        'community_post_suggestion': community_draft,
    }


def _is_tournament_post_completion(tournament):
    """
    Single source of truth for HUB post-completion gating.

    Returns True when:
      * Tournament.status is COMPLETED or ARCHIVED, OR
      * a non-deleted TournamentResult with a winner exists (auto-finalize
        may not have fired yet, but the event is over).

    Mirrors the rule used by ``Tournament.get_effective_status``.
    """
    raw_status = (getattr(tournament, 'status', '') or '').lower()
    if raw_status in ('completed', 'archived'):
        return True
    try:
        from apps.tournaments.models.result import TournamentResult as _TR
        return _TR.objects.filter(
            tournament_id=tournament.pk, is_deleted=False,
        ).exclude(winner_id__isnull=True).exists()
    except Exception:
        return False


def _build_hub_completed_command_center(
    tournament, registration, participant_ids, *, is_staff_view=False,
):
    """
    Build the Command Center payload for a COMPLETED tournament.

    Replaces the legacy "Awaiting opponent assignment" / "Live phase" output
    with an authoritative Champion card. Idempotent + safe to call when no
    TournamentResult exists yet (returns a generic "Tournament Completed"
    payload).
    """
    from apps.tournaments.services.placement_service import PlacementService

    snapshot = PlacementService.standings_payload(tournament) or {}
    finalized = bool(snapshot.get('finalized'))
    winner = snapshot.get('winner') or {}
    runner_up = snapshot.get('runner_up') or {}
    third = snapshot.get('third_place') or {}

    winner_name = (winner.get('team_name') or '').strip()
    winner_reg_id = winner.get('registration_id')

    is_my_win = bool(
        winner_reg_id and participant_ids and winner_reg_id in participant_ids
    )
    is_runner_up = bool(
        runner_up.get('registration_id')
        and participant_ids
        and runner_up.get('registration_id') in participant_ids
    )
    is_third = bool(
        third.get('registration_id')
        and participant_ids
        and third.get('registration_id') in participant_ids
    )

    if is_my_win:
        badge_label = 'Champion'
        badge_tone = 'success'
        title = 'Tournament champion'
        subtitle = f'You won {tournament.name}. Final standings are now available.'
        outcome_state = 'champion'
    elif is_runner_up:
        badge_label = 'Runner-Up'
        badge_tone = 'success'
        title = 'Runner-up finish'
        subtitle = f'Top-2 finish in {tournament.name}. Strong run — review the final standings below.'
        outcome_state = 'runner_up'
    elif is_third:
        badge_label = 'Third Place'
        badge_tone = 'success'
        title = 'Third-place finish'
        subtitle = f'Bronze medal in {tournament.name}. Review your placement and prizes below.'
        outcome_state = 'third_place'
    elif finalized and winner_name:
        badge_label = 'Completed'
        badge_tone = 'info'
        title = f'Champion: {winner_name}'
        subtitle = (
            f'{tournament.name} is over. Final standings, prizes, and achievements '
            f'are now available on the Hub.'
        )
        outcome_state = 'completed'
    else:
        badge_label = 'Completed'
        badge_tone = 'info'
        title = 'Tournament complete'
        subtitle = (
            f'{tournament.name} has concluded. Final standings and rewards are being finalized.'
        )
        outcome_state = 'completed'

    standings_url = reverse(
        'tournaments:bracket', kwargs={'slug': tournament.slug},
    )

    return {
        'show': True,
        'badge_label': badge_label,
        'badge_tone': badge_tone,
        'title': title,
        'subtitle': subtitle,
        'countdown_label': 'Status',
        'countdown_target': '',
        'countdown_mode': 'static',
        'countdown_text': 'COMPLETED',
        'hint': 'View final standings and prizes for this tournament.',
        'cta_label': 'View results',
        'cta_action': 'open_results',
        'cta_url': standings_url,
        'cta_disabled': False,
        'match_id': None,
        'match_number': None,
        'match_round_name': '',
        'match_stage_label': '',
        'match_room_url': '',
        'opponent_name': '',
        'match_state': '',
        'scheduled_at': None,
        'lobby_window_open': False,
        'lobby_state': 'completed',
        'outcome_state': outcome_state,
        'outcome_experience': {},
        'within_priority_window': False,
        'champion_name': winner_name,
        'champion_registration_id': winner_reg_id,
        'runner_up_name': (runner_up.get('team_name') or '').strip() if runner_up else '',
        'third_place_name': (third.get('team_name') or '').strip() if third else '',
        'finalized': finalized,
    }


def _build_hub_operations_command_center(tournament, payload):
    """Staff and organizers run the event: they get its open work, never a personal opponent, entry or progress."""
    matches = Match.objects.filter(tournament=tournament, is_deleted=False)
    states = list(matches.values_list('state', flat=True))
    total = len(states)
    finished = sum(1 for s in states if s in (Match.COMPLETED, Match.FORFEIT, Match.CANCELLED))
    disputed = states.count(Match.DISPUTED)
    waiting = states.count(Match.PENDING_RESULT)
    unscheduled = matches.filter(
        state=Match.SCHEDULED, scheduled_time__isnull=True,
        participant1_id__isnull=False, participant2_id__isnull=False,
    ).count()

    def count(n, one, many):
        return f'{n} {one if n == 1 else many}'

    tone = 'info'
    if disputed:
        title, tone = count(disputed, 'disputed result to review', 'disputed results to review'), 'warning'
    elif waiting:
        title, tone = count(waiting, 'result waiting for confirmation', 'results waiting for confirmation'), 'warning'
    elif unscheduled:
        title = count(unscheduled, 'match needs a kick-off time', 'matches need a kick-off time')
    elif total - finished:
        title = count(total - finished, 'match still to play', 'matches still to play')
    elif total:
        title = 'Every match is finished'
    else:
        title = 'No matches drawn yet'
    payload.update({
        'show': True,
        'state_key': 'operations',
        'badge_label': 'Organizer view',
        'badge_tone': tone,
        'title': title,
        'subtitle': f'{finished} of {total} matches finished.' if total else 'Matches appear once the draw is made.',
        'countdown_label': 'Live now',
        'countdown_mode': 'static',
        'countdown_text': count(states.count(Match.LIVE), 'match', 'matches'),
        'hint': 'Results, schedules and disputes are managed in the organizer tools.',
        'cta_label': 'Open organizer tools',
        'cta_action': 'open_organizer',
        'cta_url': reverse('toc:hub', kwargs={'slug': tournament.slug}),
    })
    return payload


def _resolve_hub_command_center_core(
    tournament,
    registration,
    user,
    *,
    now=None,
    check_in=None,
    check_in_status='not_configured',
    hub_critical_locked=False,
    is_staff_view=False,
):
    now = now or timezone.now()

    payload = {
        'show': False,
        'badge_label': 'Standby',
        'badge_tone': 'info',
        'title': 'No match yet',
        'subtitle': 'Matches are created after the draw. Your next step will appear here.',
        'opponent_known': False,
        'countdown_label': 'Next Update',
        'countdown_target': '',
        'countdown_mode': 'static',
        'countdown_text': 'Awaiting schedule',
        'hint': 'The organizer publishes the schedule here.',
        'cta_label': 'View Schedule',
        'cta_action': 'view_schedule',
        'cta_url': '',
        'cta_disabled': False,
        'match_id': None,
        'match_room_url': '',
        'opponent_name': '',
        'match_state': '',
        'scheduled_at': None,
        'lobby_window_open': False,
        'lobby_state': '',
        'outcome_state': '',
        'outcome_experience': {},
        'within_priority_window': False,
    }

    participant_ids = _resolve_hub_participant_ids(tournament, registration, user)

    # Post-completion short-circuit: once the tournament is done, the Command
    # Center must render the Champion / Standings card — never an opponent
    # assignment or "Live phase" prompt. This catches the case where the
    # persisted status hasn't synced yet (TournamentResult exists but
    # auto-finalize hasn't fired this request cycle).
    if _is_tournament_post_completion(tournament):
        return _build_hub_completed_command_center(
            tournament,
            registration,
            participant_ids,
            is_staff_view=is_staff_view,
        )

    if is_staff_view:
        return _build_hub_operations_command_center(tournament, payload)
    if (tournament.status == Tournament.CANCELLED or not participant_ids
            or getattr(registration, 'status', None) not in (Registration.CONFIRMED, Registration.AUTO_APPROVED)):
        return payload

    terminal_states = {
        Match.COMPLETED,
        Match.FORFEIT,
        Match.CANCELLED,
        Match.DISPUTED,
    }
    active_states = {
        Match.CHECK_IN,
        Match.READY,
        Match.LIVE,
        Match.PENDING_RESULT,
    }

    participant_scope_q = models.Q()
    if not is_staff_view:
        participant_scope_q = models.Q(participant1_id__in=participant_ids) | models.Q(participant2_id__in=participant_ids)

    match_qs = Match.objects.filter(
        tournament=tournament,
        is_deleted=False,
    ).exclude(
        state__in=terminal_states,
    )
    if not is_staff_view:
        match_qs = match_qs.filter(participant_scope_q)

    match_rows = list(
        match_qs.only(
            'id',
            'round_number',
            'match_number',
            'state',
            'scheduled_time',
            'participant1_id',
            'participant2_id',
            'participant1_name',
            'participant2_name',
            'bracket_id',
        ).order_by('scheduled_time', 'round_number', 'match_number', 'id')[:30]
    )
    if not match_rows:
        if not is_staff_view:
            latest_terminal = (
                Match.objects.filter(
                    tournament=tournament,
                    is_deleted=False,
                )
                .filter(participant_scope_q)
                .filter(state__in=terminal_states)
                .only(
                    'id',
                    'round_number',
                    'match_number',
                    'state',
                    'winner_id',
                    'loser_id',
                    'participant1_id',
                    'participant2_id',
                    'participant1_name',
                    'participant2_name',
                    'bracket_id',
                )
                .order_by('-completed_at', '-updated_at', '-id')
                .first()
            )
            if latest_terminal and latest_terminal.state == Match.DISPUTED:
                payload.update({
                    'show': True,
                    'state_key': 'disputed',
                    'badge_label': 'Under review',
                    'badge_tone': 'warning',
                    'title': 'Result under review',
                    'subtitle': 'This match result is disputed. An organizer will review it and update the result.',
                    'countdown_label': 'Status',
                    'countdown_mode': 'static',
                    'countdown_text': 'Under review',
                    'hint': 'Add evidence or follow the case in Support.',
                    'cta_label': 'Open support',
                    'cta_action': 'open_support',
                    'match_id': latest_terminal.id,
                    'match_number': latest_terminal.match_number,
                    'match_state': latest_terminal.state,
                    'opponent_known': True,
                })
                return payload
            # A fixture result alone cannot settle advancement in league, group or
            # double-elimination play. Those formats publish progression separately.
            is_knockout_result = latest_terminal and (
                tournament.format == Tournament.SINGLE_ELIMINATION
                or (tournament.format == Tournament.GROUP_PLAYOFF and latest_terminal.bracket_id)
            )
            terminal_eliminated = bool(
                is_knockout_result
                and (
                    (latest_terminal.winner_id and latest_terminal.winner_id not in participant_ids)
                    or (latest_terminal.loser_id and latest_terminal.loser_id in participant_ids)
                )
            )
            terminal_advanced = bool(
                is_knockout_result
                and latest_terminal.winner_id
                and latest_terminal.winner_id in participant_ids
            )
            if terminal_advanced or terminal_eliminated:
                is_p1 = latest_terminal.participant1_id in participant_ids
                opponent_name = latest_terminal.participant2_name if is_p1 else latest_terminal.participant1_name
                round_name = f'Round {latest_terminal.round_number}' if latest_terminal.round_number else 'Knockout Match'
                stage_label = 'Knockout Stage' if latest_terminal.bracket_id else 'Match Stage'

                next_round_name = ''
                if latest_terminal.bracket_id:
                    try:
                        _bracket = Bracket.objects.only('id', 'total_rounds', 'bracket_structure').get(id=latest_terminal.bracket_id)
                        round_name = _bracket.get_round_name(latest_terminal.round_number) or round_name
                        if terminal_advanced and latest_terminal.round_number:
                            candidate_round = int(latest_terminal.round_number) + 1
                            total_rounds = int(getattr(_bracket, 'total_rounds', 0) or 0)
                            if total_rounds and candidate_round <= total_rounds:
                                next_round_name = _bracket.get_round_name(candidate_round) or f'Round {candidate_round}'
                    except Bracket.DoesNotExist:
                        pass

                if terminal_advanced:
                    subtitle = 'You won your latest bracket match and advanced.'
                    if next_round_name:
                        subtitle = f'Victory secured. You advanced to {next_round_name}.'

                    payload.update({
                        'show': True,
                        'badge_label': 'Victory',
                        'badge_tone': 'success',
                        'title': f'Advanced: VS {opponent_name or "Opponent"}',
                        'subtitle': subtitle,
                        'countdown_label': 'Status',
                        'countdown_target': '',
                        'countdown_mode': 'static',
                        'countdown_text': 'ADVANCED',
                        'hint': 'Open bracket progression, check your next assignment window, and monitor announcements.',
                        'cta_label': 'Open Bracket',
                        'cta_action': 'open_bracket',
                        'cta_url': reverse('tournaments:bracket', kwargs={'slug': tournament.slug}),
                        'cta_disabled': False,
                        'match_id': latest_terminal.id,
                        'match_number': latest_terminal.match_number,
                        'match_round_name': round_name,
                        'match_stage_label': stage_label,
                        'match_room_url': '',
                        'opponent_name': opponent_name or 'Opponent',
                        'match_state': latest_terminal.state,
                        'scheduled_at': None,
                        'lobby_window_open': False,
                        'lobby_state': 'completed',
                        'outcome_state': 'advanced',
                        'outcome_experience': _build_hub_outcome_experience(
                            tournament,
                            outcome_state='advanced',
                            match_id=latest_terminal.id,
                            opponent_name=opponent_name,
                            round_name=round_name,
                            next_round_name=next_round_name,
                            source='terminal_match',
                        ),
                        'within_priority_window': False,
                    })
                    return payload

            if terminal_eliminated:
                payload.update({
                    'show': True,
                    'badge_label': 'Outcome',
                    'badge_tone': 'warning',
                    'title': f'Eliminated: VS {opponent_name or "Opponent"}',
                    'subtitle': 'Your run has ended for this tournament. Strong effort - review the bracket and standings for next opportunities.',
                    'countdown_label': 'Status',
                    'countdown_target': '',
                    'countdown_mode': 'static',
                    'countdown_text': 'ELIMINATED',
                    'hint': 'Keep momentum: review bracket progression, check final standings, and open support if you need result review help.',
                    'cta_label': 'View Bracket',
                    'cta_action': 'open_bracket',
                    'cta_url': reverse('tournaments:bracket', kwargs={'slug': tournament.slug}),
                    'cta_disabled': False,
                    'match_id': latest_terminal.id,
                    'match_number': latest_terminal.match_number,
                    'match_round_name': round_name,
                    'match_stage_label': stage_label,
                    'match_room_url': '',
                    'opponent_name': opponent_name or 'Opponent',
                    'match_state': latest_terminal.state,
                    'scheduled_at': None,
                    'lobby_window_open': False,
                    'lobby_state': 'completed',
                    'outcome_state': 'eliminated',
                    'outcome_experience': _build_hub_outcome_experience(
                        tournament,
                        outcome_state='eliminated',
                        match_id=latest_terminal.id,
                        opponent_name=opponent_name,
                        round_name=round_name,
                        source='terminal_match',
                    ),
                    'within_priority_window': False,
                })
                return payload

            lifecycle_outcome = _resolve_lifecycle_outcome_signal(
                tournament,
                registration,
                user,
                now,
            )
            if lifecycle_outcome:
                state = str(lifecycle_outcome.get('state') or '').lower()
                if state == 'advanced':
                    payload.update({
                        'show': True,
                        'badge_label': 'Victory',
                        'badge_tone': 'success',
                        'title': lifecycle_outcome.get('title') or 'Advanced in Bracket',
                        'subtitle': lifecycle_outcome.get('message') or 'You advanced to the next round.',
                        'countdown_label': 'Status',
                        'countdown_target': '',
                        'countdown_mode': 'static',
                        'countdown_text': 'ADVANCED',
                        'hint': 'Open bracket progression, check your next assignment window, and monitor announcements.',
                        'cta_label': 'Open Bracket',
                        'cta_action': 'open_bracket',
                        'cta_url': reverse('tournaments:bracket', kwargs={'slug': tournament.slug}),
                        'cta_disabled': False,
                        'lobby_state': 'completed',
                        'outcome_state': 'advanced',
                        'outcome_experience': _build_hub_outcome_experience(
                            tournament,
                            outcome_state='advanced',
                            source='announcement_signal',
                        ),
                        'within_priority_window': False,
                    })
                    return payload

                if state == 'eliminated':
                    payload.update({
                        'show': True,
                        'badge_label': 'Outcome',
                        'badge_tone': 'warning',
                        'title': lifecycle_outcome.get('title') or 'Eliminated',
                        'subtitle': lifecycle_outcome.get('message') or 'Your run has ended for this tournament.',
                        'countdown_label': 'Status',
                        'countdown_target': '',
                        'countdown_mode': 'static',
                        'countdown_text': 'ELIMINATED',
                        'hint': 'Keep momentum: review bracket progression, check final standings, and open support if you need result review help.',
                        'cta_label': 'View Bracket',
                        'cta_action': 'open_bracket',
                        'cta_url': reverse('tournaments:bracket', kwargs={'slug': tournament.slug}),
                        'cta_disabled': False,
                        'lobby_state': 'completed',
                        'outcome_state': 'eliminated',
                        'outcome_experience': _build_hub_outcome_experience(
                            tournament,
                            outcome_state='eliminated',
                            source='announcement_signal',
                        ),
                        'within_priority_window': False,
                    })
                    return payload
        return payload

    match_by_id = {m.id: m for m in match_rows}
    target_reschedule = None
    reschedule_match = None
    if not is_staff_view and participant_ids:
        pending_requests = RescheduleRequest.objects.filter(
            match_id__in=match_by_id.keys(),
            status=RescheduleRequest.PENDING,
        ).order_by('-created_at')
        for req in pending_requests:
            match_obj = match_by_id.get(req.match_id)
            if not match_obj:
                continue
            is_p1 = match_obj.participant1_id in participant_ids
            if not is_p1 and match_obj.participant2_id not in participant_ids:
                continue
            my_side = 1 if is_p1 else 2
            if int(req.proposer_side) != int(my_side):
                target_reschedule = req
                reschedule_match = match_obj
                break

    state_priority = {
        Match.LIVE: 0,
        Match.PENDING_RESULT: 1,
        Match.READY: 2,
        Match.CHECK_IN: 3,
        Match.SCHEDULED: 4,
    }

    def _match_rank(match_obj):
        state_weight = state_priority.get(match_obj.state, 9)
        ts_weight = match_obj.scheduled_time or (now + timedelta(days=3650))
        return state_weight, ts_weight, match_obj.id

    target = reschedule_match or sorted(match_rows, key=_match_rank)[0]
    scheduled_at = target.scheduled_time
    seconds_to_match = None
    if scheduled_at:
        seconds_to_match = int((scheduled_at - now).total_seconds())

    within_priority_window = bool(
        seconds_to_match is not None and 0 <= seconds_to_match <= 30 * 60
    )
    from apps.tournaments.services.match_lobby_service import resolve_lobby_state as _rls
    _lobby_cmd = _rls(target, now=now)
    lobby_window_open = _lobby_cmd['is_open']
    lobby_window_opens_at = _lobby_cmd['opens_at']
    lobby_state_canonical = _lobby_cmd['state']
    lobby_can_reschedule = _lobby_cmd['can_reschedule']
    lobby_closes_at = _lobby_cmd['closes_at']

    if target.participant1_id in participant_ids:
        other_id, other_name = target.participant2_id, target.participant2_name
    else:
        other_id, other_name = target.participant1_id, target.participant1_name
    opponent_known = bool(other_id or other_name)
    opponent_name = other_name or ''
    title_vs = f'You vs {opponent_name}' if opponent_known else 'Opponent not decided yet'

    show_command = bool(
        target.state in active_states
        or within_priority_window
        or lobby_window_open
        or target.state == Match.SCHEDULED  # Always show card for scheduled matches
    )
    if tournament.status in {Tournament.DRAFT, Tournament.REGISTRATION_OPEN}:
        show_command = bool(target.state in active_states)
    if target_reschedule:
        show_command = True

    cta_action = 'view_schedule'
    cta_label = 'View schedule'
    cta_url = ''
    badge_label = 'Up next'
    badge_tone = 'info'
    title = title_vs
    state_key = 'scheduled' if opponent_known else 'opponent_pending'
    subtitle = (
        'Your next match is scheduled.' if opponent_known
        else 'We will show your opponent as soon as it is decided.'
    )
    hint = (
        'The match room opens shortly before the start time.' if opponent_known
        else 'Your opponent is decided when the earlier match finishes.'
    )
    countdown_label = 'Match Starts In'
    countdown_target = scheduled_at.isoformat() if scheduled_at else ''
    countdown_mode = 'countdown' if countdown_target else 'static'
    countdown_text = '--:--' if countdown_target else 'Awaiting schedule'
    if opponent_known and not scheduled_at:  # "scheduled" is only true once there is a kick-off time
        state_key = 'awaiting_schedule'
        subtitle = 'Your opponent is set. The organizer has not set a kick-off time yet.'
        hint = 'The time appears here as soon as the organizer sets it.'
        countdown_label = 'Kick-off'
        countdown_text = 'Not set yet'

    if target_reschedule:
        # Dynamic Action Card for reschedule response
        badge_label = 'Response Required'
        badge_tone = 'warning'
        state_key = 'reschedule_response'
        title = f"Response required: {title_vs}"
        subtitle = f"{opponent_name or 'Your opponent'} proposed a new time for match {target.match_number or ''}."
        hint = 'Accept or counter-propose to confirm the match schedule.'
        cta_action = 'respond_reschedule'
        cta_label = 'Review Proposal'
        countdown_label = 'Status'
        countdown_mode = 'static'
        countdown_text = 'Pending Review'
        cta_url = ''
    elif target.state == Match.LIVE:
        state_key = 'live'
        badge_label = 'Live Match'
        badge_tone = 'danger'
        cta_action = 'enter_lobby'
        cta_label = 'Enter match room'
        cta_url = reverse('tournaments:match_room', kwargs={'slug': tournament.slug, 'match_id': target.id})
        subtitle = 'Your match is live. Enter the match room to play and report the result.'
        hint = 'Submit the result from the match room when you finish.'
        countdown_label = 'Status'
        countdown_mode = 'live'
        countdown_text = 'LIVE NOW'
        countdown_target = ''
    elif target.state == Match.PENDING_RESULT:
        state_key = 'result_pending'
        badge_label = 'Result submitted'
        badge_tone = 'warning'
        cta_action = 'enter_lobby'
        cta_label = 'Open match room'
        cta_url = reverse('tournaments:match_room', kwargs={'slug': tournament.slug, 'match_id': target.id})
        title = 'Result waiting for confirmation'
        subtitle = 'A result has been submitted for this match. Open the match room to confirm or dispute it.'
        hint = 'If the result is wrong, dispute it from the match room.'
    elif lobby_window_open:
        state_key = 'ready'
        badge_label = 'Match room open'
        badge_tone = 'success'
        cta_action = 'enter_lobby'
        cta_label = 'Enter match room'
        cta_url = reverse('tournaments:match_room', kwargs={'slug': tournament.slug, 'match_id': target.id})
        subtitle = 'The match room is open. Enter now to get ready.'
        hint = 'Check the rules and confirm you are ready before the start.'
        countdown_label = 'Match Starts In'
        countdown_target = scheduled_at.isoformat() if scheduled_at else ''
        countdown_mode = 'countdown' if countdown_target else 'static'
        if seconds_to_match is not None and 0 <= seconds_to_match <= 30 * 60:
            badge_label = 'Starting soon'
            title = f"Starting soon: {title_vs}"
    elif lobby_state_canonical in ('lobby_closed', 'forfeit_review'):
        state_key = 'lobby_expired'
        badge_label = 'Match room closed'
        badge_tone = 'danger'
        title = f"Match room closed: {title_vs}"
        subtitle = 'The match window has passed. Request a reschedule or check the match status.'
        hint = 'If both players missed the window, request a reschedule. If opponent was absent, forfeit may apply.'
        countdown_label = 'Status'
        countdown_mode = 'static'
        countdown_text = 'EXPIRED'
        countdown_target = ''
        if lobby_can_reschedule:
            cta_action = 'request_reschedule'
            cta_label = 'Request Reschedule'
        else:
            cta_action = 'open_matches'
            cta_label = 'View Match Status'
    elif target.state == Match.CHECK_IN or (check_in_status == 'open' and not (check_in and check_in.is_checked_in)):
        state_key = 'check_in'
        badge_label = 'Check-in required'
        badge_tone = 'warning'
        cta_action = 'check_in'
        cta_label = 'Check in now'
        subtitle = 'Check in now to avoid no-show forfeit risk.'
        hint = 'Check-in confirms your presence for this match window.'
        if lobby_window_opens_at and not lobby_window_open:
            countdown_label = 'Lobby Opens In'
            countdown_target = lobby_window_opens_at.isoformat()
            countdown_mode = 'countdown'
    elif target.state == Match.READY:
        state_key = 'ready'
        badge_label = 'Match ready'
        badge_tone = 'success'
        cta_action = 'enter_lobby'
        cta_label = 'Open match room'
        cta_url = reverse('tournaments:match_room', kwargs={'slug': tournament.slug, 'match_id': target.id})
        subtitle = 'Your match is ready. Continue in the match room.'
        hint = 'Report the result from the match room when you finish.'

    cta_disabled = bool(hub_critical_locked and cta_action in {'check_in', 'enter_lobby'})
    if cta_disabled:
        cta_action = 'open_support'
        cta_label = 'Contact Support'
        cta_url = ''
        hint = _critical_lock_reason(registration)
        cta_disabled = False

    # Derive round name for the target match
    match_round_name = ''
    match_stage_label = ''
    if target.bracket_id:
        match_stage_label = 'Knockout Stage'
        try:
            bracket = Bracket.objects.get(id=target.bracket_id)
            match_round_name = bracket.get_round_name(target.round_number) or f'Round {target.round_number}'
        except Bracket.DoesNotExist:
            match_round_name = f'Round {target.round_number}'
    else:
        # Bracket-less matches are only a group stage when the format has groups; name the group when known.
        lobby = target.lobby_info if isinstance(target.lobby_info, dict) else {}
        group_name = str(lobby.get('group_label') or lobby.get('group_name') or '').strip()
        match_stage_label = (group_name or 'Group Stage') if tournament.format == Tournament.GROUP_PLAYOFF else ''
        match_round_name = f'Round {target.round_number}' if target.round_number else ''

    payload_match_id = target.id if target else None

    payload.update({
        'show': show_command,
        'badge_label': badge_label,
        'badge_tone': badge_tone,
        'title': title,
        'subtitle': subtitle,
        'countdown_label': countdown_label,
        'countdown_target': countdown_target,
        'countdown_mode': countdown_mode,
        'countdown_text': countdown_text,
        'hint': hint,
        'cta_label': cta_label,
        'cta_action': cta_action,
        'cta_url': cta_url,
        'cta_disabled': cta_disabled,
        'match_id': payload_match_id,
        'match_number': target.match_number,
        'match_round_name': match_round_name,
        'match_stage_label': match_stage_label,
        'match_room_url': reverse('tournaments:match_room', kwargs={'slug': tournament.slug, 'match_id': target.id}) if (show_command and cta_action == 'enter_lobby') else '',
        'opponent_name': opponent_name,
        'opponent_known': opponent_known,
        'state_key': state_key,
        'match_state': target.state,
        'scheduled_at': scheduled_at.isoformat() if scheduled_at else None,
        'lobby_window_open': bool(lobby_window_open),
        'lobby_state': lobby_state_canonical,
        'within_priority_window': bool(within_priority_window),
    })
    return payload


# Match-day tracker: which of Check in / Room / Play / Result the participant is on, by command state.
_MATCH_DAY_STEPS = (
    ('check_in', 'Check in', 'shield-check'),
    ('room', 'Room', 'door-open'),
    ('play', 'Play', 'swords'),
    ('result', 'Result', 'flag'),
)
_MATCH_DAY_STEP_AT = {
    'scheduled': 0, 'awaiting_schedule': 0, 'opponent_pending': 0, 'check_in': 0,
    'ready': 1, 'live': 2, 'result_pending': 3, 'disputed': 3, 'lobby_expired': 1,
}


# Words the Hub uses for the same thing in each family of game (tab names in the dock and sidebar).
_HUB_TERMS = {
    'efootball': {'fixtures': 'Fixtures', 'table': 'Table'},
    'br': {'fixtures': 'Lobbies', 'table': 'Standings'},
    'vs': {'fixtures': 'Matches', 'table': 'Standings'},
}


def hub_terms(game):
    from apps.tournaments.views.live import _detect_game_family
    return _HUB_TERMS[_detect_game_family(game)]


def _match_day_steps(state_key):
    """Four-step tracker for the match pass; empty when the state has no match-day journey."""
    at = _MATCH_DAY_STEP_AT.get(state_key)
    if at is None:
        return []
    return [
        {'key': key, 'label': label, 'icon': icon,
         'status': 'done' if idx < at else 'now' if idx == at else 'todo'}
        for idx, (key, label, icon) in enumerate(_MATCH_DAY_STEPS)
    ]


def _resolve_hub_command_center(*args, **kwargs):
    """Persisted-state presentation of the participant's situation, with an explicit `state_key`.

    state_key is one of: no_match, operations (staff view), opponent_pending, awaiting_schedule, scheduled, check_in,
    ready, live, result_pending, disputed, lobby_expired, reschedule_response, advanced, eliminated, tournament_complete.
    """
    payload = _resolve_hub_command_center_core(*args, **kwargs)
    if not payload.get('state_key'):
        outcome = payload.get('outcome_state')
        if outcome in ('advanced', 'eliminated'):
            payload['state_key'] = outcome
        elif payload.get('lobby_state') == 'completed' and payload.get('show'):
            payload['state_key'] = 'tournament_complete'
        else:
            payload['state_key'] = 'no_match'
    payload.setdefault('opponent_known', False)
    payload['steps'] = _match_day_steps(payload['state_key']) if payload.get('show') else []

    # Attendance check-in usually opens before any match exists; it is then the player's next step.
    registration = args[1] if len(args) > 1 else kwargs.get('registration')
    record = kwargs.get('check_in')
    if (payload['state_key'] == 'no_match' and kwargs.get('check_in_status') == 'open'
            and not kwargs.get('is_staff_view')
            and getattr(registration, 'status', '') in (Registration.CONFIRMED, Registration.AUTO_APPROVED)
            and not (record and record.is_checked_in)):
        payload.update(
            show=True, state_key='check_in', badge_label='Check-in open', badge_tone='warning',
            title='Check in now', subtitle='Confirm that you are playing before check-in closes.',
            countdown_label='Check-in', countdown_text='Open',
            cta_label='Check in now', cta_action='check_in', cta_url='',
            cta_disabled=bool(kwargs.get('hub_critical_locked')),
            steps=_match_day_steps('check_in'),
        )
    return payload


def _build_hub_lifecycle_pipeline(tournament, *, command_center=None, completion_payload=None, participant_ids=None):
    has_draw_signal = Bracket.objects.filter(tournament=tournament).exists() or GroupStanding.objects.filter(
        group__tournament=tournament,
        group__is_deleted=False,
        is_deleted=False,
    ).exists()
    has_matches = Match.objects.filter(
        tournament=tournament,
        is_deleted=False,
    ).exists()

    # Single source of truth: a winner exists OR status is COMPLETED/ARCHIVED.
    is_completed = bool(completion_payload and completion_payload.get('completed'))
    if not is_completed:
        try:
            from apps.tournaments.services.completion_truth import (
                is_tournament_effectively_completed,
            )
            is_completed = is_tournament_effectively_completed(tournament)
        except Exception:
            is_completed = False

    status = str(
        (tournament.get_effective_status() if hasattr(tournament, 'get_effective_status') else tournament.status)
        or ''
    ).lower()
    if is_completed:
        status = 'completed'
    active_key = 'registered'

    if status == Tournament.COMPLETED:
        active_key = 'rewards'
    elif status == Tournament.LIVE:
        active_key = 'live_ops' if (command_center and command_center.get('show')) else 'scheduled'
    elif status in {'check_in', Tournament.REGISTRATION_CLOSED}:
        if has_matches:
            active_key = 'scheduled'
        elif has_draw_signal:
            active_key = 'drawn'
        else:
            active_key = 'registered'
    elif status in {Tournament.DRAFT, Tournament.REGISTRATION_OPEN}:
        active_key = 'registered'
    else:
        if has_matches:
            active_key = 'scheduled'
        elif has_draw_signal:
            active_key = 'drawn'
        else:
            active_key = 'registered'

    # A registrant who is in no drawn match has not been drawn yet, whatever the field looks like.
    if participant_ids and has_matches and not is_completed and active_key in {'drawn', 'scheduled'}:
        in_draw = Match.objects.filter(tournament=tournament, is_deleted=False).filter(
            Q(participant1_id__in=participant_ids) | Q(participant2_id__in=participant_ids)
        ).exists()
        if not in_draw:
            active_key = 'registered'

    # A visible command only means "playing" once the event is live; a scheduled match is "scheduled".
    if command_center and command_center.get('show') and status == Tournament.LIVE and active_key in {'drawn', 'scheduled'}:
        active_key = 'live_ops'

    # An unscheduled next match leaves "Scheduled" as the current step, not a finished one.
    if command_center and command_center.get('state_key') == 'awaiting_schedule':
        active_key = 'scheduled'

    # When the tournament is over, command center always shows the Champion
    # card — but mission progress must read 'rewards', not 'live_ops'.
    if is_completed:
        active_key = 'rewards'

    steps = [
        {'key': 'registered', 'label': 'Entry', 'icon': 'check'},
        {'key': 'drawn', 'label': 'Drawn', 'icon': 'shuffle'},
        {'key': 'scheduled', 'label': 'Scheduled', 'icon': 'calendar-check'},
        {'key': 'live_ops', 'label': 'Playing', 'icon': 'swords'},
        {'key': 'rewards', 'label': 'Rewards', 'icon': 'trophy'},
    ]
    if command_center and command_center.get('state_key') == 'awaiting_schedule' and not is_completed:
        steps[2]['label'] = 'Scheduling'  # nothing is scheduled yet
    step_index = {step['key']: idx for idx, step in enumerate(steps)}
    active_idx = step_index.get(active_key, 0)

    for idx, step in enumerate(steps):
        # When completed, every step before Rewards reads as done and Rewards
        # itself shows as the terminal active node.
        if is_completed:
            step['completed'] = idx < active_idx
            step['active'] = idx == active_idx
        else:
            step['completed'] = idx < active_idx
            step['active'] = idx == active_idx

    progress_percent = int((active_idx / max(len(steps) - 1, 1)) * 100)
    return {
        'steps': steps,
        'active_key': active_key,
        'active_index': active_idx,
        'phase_label': f'Step {active_idx + 1} of {len(steps)}',
        'progress_percent': progress_percent,
        'completed': is_completed,
    }


def _battle_royale_lobbies_payload(tournament, registration):
    """Battle Royale has no bracket: show each lobby with its persisted placements and kills (never TBD-vs-TBD cards)."""
    from apps.organizations.models import Team

    lobbies = [m for m in Match.objects.filter(tournament=tournament, is_deleted=False).order_by('match_number', 'id')
               if (m.lobby_info or {}).get('br_session')]
    rows_by_lobby = {m.id: sorted(((m.game_scores or {}).get('br_results') or []), key=lambda r: int(r.get('placement') or 99))
                     for m in lobbies}
    team_ids = {int(r['participant_id']) for rows in rows_by_lobby.values() for r in rows if r.get('participant_id')}
    names = dict(Team.objects.filter(id__in=team_ids).values_list('id', 'name')) if team_ids else {}
    my_id = getattr(registration, 'team_id', None) or getattr(registration, 'user_id', None)
    return {
        'generated': True, 'generated_mode': 'lobbies', 'format': tournament.format,
        'format_display': tournament.get_format_display(), 'rounds': [], 'my_participant_id': my_id,
        'lobbies': [{
            'id': m.id, 'name': f"Lobby {(m.lobby_info or {}).get('session_number') or m.match_number}",
            'map_name': (m.lobby_info or {}).get('map_name') or '', 'state': m.state, 'state_display': m.get_state_display(),
            'completed': m.state in (Match.COMPLETED, Match.FORFEIT),
            'scheduled_at': m.scheduled_time.isoformat() if m.scheduled_time else None,
            'results': [{'placement': int(r.get('placement') or 0), 'kills': int(r.get('kills') or 0),
                         'name': names.get(int(r['participant_id']), f"Squad {r['participant_id']}"),
                         'is_mine': bool(my_id and int(r['participant_id']) == my_id)}
                        for r in rows_by_lobby[m.id] if r.get('participant_id')],
        } for m in lobbies],
    }


def _double_elimination_rounds(bracket, media_map):
    """Winners, losers and grand-final rounds as separate lanes (the same round number exists in several lanes)."""
    from apps.brackets.models import BracketNode

    named = {(r.get('bracket_type'), int(r.get('round_number') or 0)): r.get('round_name')
             for r in ((bracket.bracket_structure or {}).get('rounds') or [])}
    winners_rounds = {rn for (kind, rn) in named if kind == 'main'}
    lanes, order = {}, {'winners': 0, 'losers': 1, 'grand_final': 2}

    def side(node, match, n):
        pid = getattr(match, f'participant{n}_id', None) if match else getattr(node, f'participant{n}_id')
        name = (getattr(match, f'participant{n}_name', '') if match else getattr(node, f'participant{n}_name')) or ''
        winner = getattr(match, 'winner_id', None) if match else node.winner_id
        return {'id': pid, 'name': name or 'TBD', 'score': getattr(match, f'participant{n}_score', 0) if match else 0,
                'is_winner': bool(winner and pid and winner == pid), 'logo_url': media_map.get(pid, '') if pid else ''}

    for node in BracketNode.objects.filter(bracket=bracket).select_related('match').order_by('round_number', 'match_number_in_round'):
        rn = node.round_number
        if node.bracket_type == BracketNode.LOSERS:
            lane, label = 'losers', named.get(('losers', rn))
        elif rn in winners_rounds:
            lane, label = 'winners', named.get(('main', rn))
        else:
            lane, label = 'grand_final', named.get(('grand_final', rn)) or named.get(('grand_final_reset', rn))
            if 'reset' in str(label or '').lower() and not (node.participant1_id or node.participant2_id):
                continue  # a reset only exists if the lower-bracket finalist wins the first grand final
        match = node.match
        entry = lanes.setdefault((lane, rn), {
            'round_number': rn, 'round_name': label or f'Round {rn}', 'lane': lane,
            'group_id': None, 'group_name': None, 'matches': []})
        entry['matches'].append({
            'id': match.id if match else None, 'match_number': node.match_number_in_round,
            'state': match.state if match else 'pending', 'state_display': match.get_state_display() if match else 'TBD',
            'bracket_type': node.bracket_type, 'lane': lane, 'phase': 'knockout_stage', 'is_third_place_match': False,
            'participant1': side(node, match, 1), 'participant2': side(node, match, 2),
            'scheduled_at': match.scheduled_time.isoformat() if match and match.scheduled_time else None,
            'lobby_state': 'completed' if match and match.state in ('completed', 'forfeit') else 'upcoming_not_open'})
    return [lanes[key] for key in sorted(lanes, key=lambda k: (order[k[0]], k[1]))]


def _build_hub_official_pass(user, tournament, registration, *, team_name='', is_team=False, is_captain=False, hub_critical_locked=False):
    username = user.username if user and user.is_authenticated else 'Participant'
    display_name = (user.get_full_name() or username) if user and user.is_authenticated else 'Participant'
    initials = ''.join(part[0] for part in display_name.split()[:2]).upper() or username[:2].upper()

    participant_label = 'Solo Participant'
    if is_team and team_name:
        participant_label = team_name
        if is_captain:
            participant_label = f'{team_name} (C)'

    reg_status = registration.status if registration else ''
    is_verified = bool(
        registration and reg_status in {Registration.CONFIRMED, Registration.AUTO_APPROVED} and not hub_critical_locked
    )

    pass_id = ''
    if registration:
        pass_id = str(
            getattr(registration, 'registration_id', '')
            or getattr(registration, 'registration_number', '')
            or registration.id
        )
    if not pass_id:
        pass_id = str(user.id if user and user.is_authenticated else 'N/A')

    if tournament.has_entry_fee and tournament.entry_fee_amount:
        fee_text = f"{_format_currency_amount(tournament.entry_fee_amount)} {tournament.entry_fee_currency}"
    else:
        fee_text = 'Free Entry'

    return {
        'display_name': display_name,
        'username': username,
        'initials': initials[:2],
        'participant_label': participant_label,
        'pass_id': pass_id,
        'entry_verified': is_verified,
        'entry_status_label': 'Verified' if is_verified else 'Pending',
        'fee_text': fee_text,
    }


def _build_hub_context(request, tournament, registration, query_suffix='', is_staff_view=False):
    """Build the full context dict for the hub template."""
    from apps.organizations.models import TeamMembership
    from apps.games.services import game_service

    user = request.user
    now = timezone.now()
    is_team = tournament.participation_type == 'team'

    # ── Auto-converge to completed state ────────────────
    # If TournamentResult winner exists but tournament.status is still LIVE,
    # synchronously run the post-finalization pipeline so the rest of the
    # context build (lifecycle pipeline, command center, mission progress)
    # sees the converged state. The helper is idempotent and never raises —
    # page renders even if a downstream step errors.
    try:
        from apps.tournaments.services.completion_truth import (
            ensure_post_finalization,
        )
        hub_completion_payload = ensure_post_finalization(tournament)
    except Exception:
        hub_completion_payload = {'completed': False}

    # ── Lobby & Check-in ────────────────────────────────
    lobby = _hub_lobby(tournament)
    check_in = None
    check_in_status = 'not_configured'
    check_in_countdown = 0

    if lobby:
        check_in_status = lobby.check_in_status
        check_in_countdown = lobby.check_in_countdown_seconds
        check_in = _hub_check_in_record(tournament, registration, user)

    # ── Phase Countdown ─────────────────────────────────
    phase_event = _get_next_phase_event(tournament, lobby, now, completed=hub_completion_payload.get('completed'))

    # ── Roster / Squad ──────────────────────────────────
    squad = []
    squad_warnings = []
    squad_missing_members = []
    squad_missing_user_ids = set()
    igl_user_id = None
    settings_url = request.build_absolute_uri('/me/settings/#passports')
    hub_url = request.build_absolute_uri(
        reverse('tournaments:tournament_hub', kwargs={'slug': tournament.slug})
    )

    def _append_missing_warning(member_data):
        user_id = member_data.get('user_id')
        if not user_id:
            return

        roster_slot = str(member_data.get('roster_slot') or '').upper()
        if roster_slot not in ('STARTER', 'SUBSTITUTE'):
            return

        display_name = member_data.get('display_name') or member_data.get('username') or 'Player'
        username = member_data.get('username') or ''
        passport_url = f"/@{username}/#passports" if username else ''
        reminder_text = _build_missing_id_reminder(
            display_name,
            tournament.name,
            settings_url,
            hub_url,
            request.build_absolute_uri(passport_url) if passport_url else '',
        )

        warning = {
            'message': 'Missing Game ID',
            'user_id': user_id,
            'membership_id': member_data.get('id') or 0,
            'username': username,
            'display_name': display_name,
            'roster_slot': roster_slot,
            'passport_url': passport_url,
            'reminder_text': reminder_text,
        }

        squad_warnings.append(warning)
        if user_id not in squad_missing_user_ids:
            squad_missing_user_ids.add(user_id)
            squad_missing_members.append(warning)
    if is_team and registration and registration.team_id:
        # Prefer lineup_snapshot from registration (frozen at registration time)
        from apps.common.media.snapshots import lineup_with_current_avatars
        lineup_snapshot = lineup_with_current_avatars(getattr(registration, 'lineup_snapshot', None) or [])

        # Build lookup of active team members for fresh avatar/passport data
        members = TeamMembership.objects.filter(
            team_id=registration.team_id,
            status=TeamMembership.Status.ACTIVE,
        ).select_related('user', 'user__profile')
        member_by_user_id = {m.user_id: m for m in members}

        # Bulk-fetch passports for all team members (single query instead of N*2)
        _passport_map = {}
        if tournament.game:
            try:
                from apps.user_profile.services.game_passport_service import GamePassportService
                all_user_ids = [e.get('user_id') for e in (lineup_snapshot or [])] or [m.user_id for m in members]
                all_user_ids = [uid for uid in all_user_ids if uid]
                _passport_map = GamePassportService.get_passports_bulk(all_user_ids, tournament.game.slug)
            except Exception:
                pass

        if lineup_snapshot and isinstance(lineup_snapshot, list) and len(lineup_snapshot) > 0:
            # ── Use lineup_snapshot as source of truth ──
            for entry in lineup_snapshot:
                user_id = entry.get('user_id')
                tm = member_by_user_id.get(user_id)
                user_obj = tm.user if tm else None

                # Fresh passport lookup (from bulk-fetched map)
                has_passport = True
                game_id = entry.get('game_id', '')
                if user_obj and tournament.game:
                    passport = _passport_map.get(user_id)
                    if passport and passport.ign:
                        game_id = passport.ign
                        if passport.discriminator:
                            d = passport.discriminator
                            if not d.startswith('#') and not d.startswith('-'):
                                d = f'#{d}'
                            game_id = f"{passport.ign}{d}"
                    else:
                        has_passport = False
                elif not game_id:
                    has_passport = False

                is_igl = entry.get('is_igl', False)
                if is_igl:
                    igl_user_id = user_id

                member_data = {
                    'id': tm.id if tm else 0,
                    'user_id': user_id,
                    'username': entry.get('username', '') or (user_obj.username if user_obj else ''),
                    'display_name': entry.get('display_name', '') or entry.get('username', '') or (user_obj.username if user_obj else 'Unknown'),
                    'role': entry.get('role', 'PLAYER'),
                    'player_role': entry.get('player_role', ''),
                    'roster_slot': entry.get('roster_slot', 'STARTER'),
                    'is_captain_igl': is_igl,  # Unified: set from snapshot first, refined below
                    'game_id': game_id,
                    'has_passport': has_passport,
                    'avatar_url': _get_avatar_url(user_obj) if user_obj else entry.get('avatar', ''),
                }
                squad.append(member_data)

                if not has_passport:
                    _append_missing_warning(member_data)
        else:
            # ── Fallback: live TeamMembership (no snapshot) ──
            for m in members:
                has_passport = True
                game_id = ''
                passport = _passport_map.get(m.user_id)
                if passport and passport.ign:
                    game_id = passport.ign
                    if passport.discriminator:
                        d = passport.discriminator
                        if not d.startswith('#') and not d.startswith('-'):
                            d = f'#{d}'
                        game_id = f"{passport.ign}{d}"
                else:
                    has_passport = False

                # Properly determine roster_slot from TeamMembership role
                if m.role in ('HEAD_COACH', 'COACH'):
                    effective_roster_slot = 'COACH'
                elif m.role == 'MANAGER':
                    effective_roster_slot = m.roster_slot or 'SUBSTITUTE'
                else:
                    effective_roster_slot = m.roster_slot or 'STARTER'

                member_data = {
                    'id': m.id,
                    'user_id': m.user_id,
                    'username': m.user.username,
                    'display_name': m.display_name or m.user.get_full_name() or m.user.username,
                    'role': m.role,
                    'player_role': m.player_role or '',
                    'roster_slot': effective_roster_slot,
                    'is_captain_igl': m.is_tournament_captain,  # Unified flag
                    '_tm_is_captain': m.is_tournament_captain,
                    'game_id': game_id,
                    'has_passport': has_passport,
                    'avatar_url': _get_avatar_url(m.user),
                }
                squad.append(member_data)

                if not has_passport:
                    _append_missing_warning(member_data)

    # ── Game info ────────────────────────────────────────
    game_spec = None
    try:
        canonical = game_service.normalize_slug(tournament.game.slug)
        game_spec = game_service.get_game(canonical)
    except Exception:
        pass

    # ── Roster limits ────────────────────────────────────
    try:
        rl = game_service.get_roster_limits(tournament.game)
        min_roster = rl.get('min_team_size', 1)
        max_roster = rl.get('max_roster_size', 20)
    except Exception:
        min_roster = 1
        max_roster = 20

    starters = [s for s in squad if s['roster_slot'] in ('STARTER', None, '')]
    subs = [s for s in squad if s['roster_slot'] == 'SUBSTITUTE']
    coaches = [s for s in squad if s['roster_slot'] == 'COACH']

    # ── Unified Captain/IGL resolution ────────────────────
    # Captain and IGL are the SAME role on this platform.
    # Priority: 1) lineup_snapshot is_igl, 2) registration coordinator_role, 3) TeamMembership is_tournament_captain
    igl_info = None
    captain_igl_user_id = igl_user_id  # From lineup_snapshot is_igl

    # Fallback: detect from registration_data coordinator_role
    if not captain_igl_user_id and registration:
        reg_data = registration.registration_data or {}
        coord_role = reg_data.get('coordinator_role', '')
        if 'captain' in coord_role.lower() or 'igl' in coord_role.lower():
            coord_is_self = reg_data.get('coordinator_is_self', True)
            coord_member_id = reg_data.get('coordinator_member_id')
            if coord_is_self and user:
                captain_igl_user_id = user.id
            elif not coord_is_self and coord_member_id:
                coord_m = next((m for m in squad if m['id'] == coord_member_id), None)
                if coord_m:
                    captain_igl_user_id = coord_m['user_id']

    # Fallback: TeamMembership is_tournament_captain (only if nothing from registration)
    if not captain_igl_user_id:
        tc_member = next((m for m in squad if m.get('_tm_is_captain')), None)
        if tc_member:
            captain_igl_user_id = tc_member['user_id']

    # Apply unified flag only when a canonical captain/IGL could be resolved.
    # If not resolved, preserve existing flags from snapshot/team membership.
    if captain_igl_user_id:
        for m in squad:
            m['is_captain_igl'] = (m['user_id'] == captain_igl_user_id)

    if captain_igl_user_id:
        captain_member = next((m for m in squad if m['user_id'] == captain_igl_user_id), None)
        if captain_member:
            igl_info = {'name': captain_member['display_name'], 'user_id': captain_igl_user_id}

    squad_ready = len(starters) >= min_roster and not squad_warnings
    solo_ready = None
    if registration and not is_team:
        solo_ready = _resolve_solo_ready_state(tournament, registration)

    # ── Announcements ────────────────────────────────────
    announcements_with_lifecycle = _build_hub_announcements(
        tournament,
        now=now,
        limit=20,
        user=user,
        registration=registration,
        include_derived=True,
    )
    hub_lifecycle_events = [a for a in announcements_with_lifecycle if a.get('is_derived')]
    hub_manual_announcements = [a for a in announcements_with_lifecycle if not a.get('is_derived')]
    announcements = hub_manual_announcements

    # ── Registration count ───────────────────────────────
    reg_count = Registration.objects.filter(
        tournament=tournament,
        is_deleted=False,
        status__in=[Registration.CONFIRMED, Registration.AUTO_APPROVED],
    ).count()

    # ── User status label ────────────────────────────────
    user_status = _registration_status_label(registration, check_in)

    hub_critical_locked = _critical_actions_locked(
        request.user,
        tournament,
        registration,
        roster_ready=squad_ready if is_team else None,
        solo_ready=solo_ready,
    )
    hub_payment_verified = (
        _is_registration_verified_for_critical_actions(
            registration,
            tournament,
            roster_ready=squad_ready if is_team else None,
            solo_ready=solo_ready,
        )
        if registration else False
    )
    hub_lock_reason = (
        _critical_lock_reason(
            registration,
            tournament,
            roster_ready=squad_ready if is_team else None,
            solo_ready=solo_ready,
        )
        if hub_critical_locked else ''
    )

    # ── Status detail for modal ──────────────────────────
    status_detail = _build_status_detail(registration, check_in, tournament, now)

    payment = getattr(registration, 'payment', None) if registration else None

    hub_payment_action_url = ''
    hub_payment_action_label = ''
    hub_payment_action_hint = ''
    hub_payment_action_variant = ''
    hub_payment_action_enabled = False
    if registration and tournament.has_entry_fee:
        if registration.status == Registration.WAITLISTED:
            hub_payment_action_hint = 'Payment opens only after you are called up from the waitlist.'
            hub_payment_action_variant = 'info'
        elif registration.status in (Registration.PENDING, Registration.NEEDS_REVIEW):
            if payment and payment.status in ('submitted', 'pending'):
                hub_payment_action_hint = 'Payment is under verification. You will be notified after review.'
                hub_payment_action_variant = 'info'
            else:
                hub_payment_action_url = reverse('tournaments:payment_complete', kwargs={'registration_id': registration.id})
                hub_payment_action_enabled = True
                if payment and payment.status == 'rejected':
                    hub_payment_action_label = 'Retry Payment'
                    hub_payment_action_hint = 'Your previous proof was rejected. Resubmit now to regain eligibility.'
                    hub_payment_action_variant = 'danger'
                else:
                    hub_payment_action_label = 'Complete Payment'
                    hub_payment_action_hint = 'Submit payment now to unlock match lobby and other critical actions.'
                    hub_payment_action_variant = 'warning'
        elif registration.status == Registration.PAYMENT_SUBMITTED:
            hub_payment_action_hint = 'Payment submitted. Verification is in progress.'
            hub_payment_action_variant = 'info'

    hub_recent_alerts = []
    if user and user.is_authenticated:
        payment_status = ((getattr(payment, 'status', '') if registration else '') or '').strip().lower()
        requires_payment_now = bool(
            registration
            and tournament.has_entry_fee
            and registration.status in (Registration.PENDING, Registration.NEEDS_REVIEW, Registration.SUBMITTED)
            and payment_status not in {'submitted', 'verified', 'waived'}
        )

        alert_qs = Notification.objects.filter(
            recipient=user,
            tournament_id=tournament.id,
        ).order_by('-created_at')[:20]
        seen_alert_keys = set()
        for alert in alert_qs:
            target_url = (
                (getattr(alert, 'action_url', '') or '').strip()
                or (getattr(alert, 'url', '') or '').strip()
                or f'/tournaments/{tournament.slug}/hub/'
            )
            body_text = (
                (getattr(alert, 'message', '') or '').strip()
                or (getattr(alert, 'body', '') or '').strip()
            )
            title_text = (getattr(alert, 'title', '') or 'Tournament Alert').strip()
            action_label = (getattr(alert, 'action_label', '') or '').strip() or 'Open'
            text_for_classification = f"{title_text} {body_text}".lower()
            is_waitlist_update = any(token in text_for_classification for token in ('waitlist', 'called up', 'promotion', 'promoted'))

            alert_icon = 'bell-ring'
            alert_tone = 'info'
            alert_type_label = 'Update'
            if any(token in text_for_classification for token in ('reject', 'declin', 'failed', 'invalid')):
                alert_icon = 'shield-alert'
                alert_tone = 'danger'
                alert_type_label = 'Action Required'
            elif any(token in text_for_classification for token in ('verified', 'confirm', 'approved', 'success')):
                alert_icon = 'badge-check'
                alert_tone = 'success'
                alert_type_label = 'Resolved'
            elif any(token in text_for_classification for token in ('waitlist', 'called up', 'promotion')):
                alert_icon = 'users-round'
                alert_tone = 'warning'
                alert_type_label = 'Queue Update'
            elif any(token in text_for_classification for token in ('payment', 'proof', 'verification', 'receipt')):
                alert_icon = 'receipt-text'
                alert_tone = 'warning'
                alert_type_label = 'Payment'

            if action_label.lower() in {'open', 'view', 'details', 'see details'}:
                if is_waitlist_update and requires_payment_now:
                    action_label = 'Complete Payment'
                    target_url = reverse('tournaments:payment_complete', kwargs={'registration_id': registration.id})
                elif 'payment' in text_for_classification and any(token in text_for_classification for token in ('reject', 'failed', 'invalid', 'resubmit', 'retry')):
                    action_label = 'Retry Payment'
                elif alert_tone == 'success':
                    action_label = 'View Confirmation'
                elif is_waitlist_update:
                    action_label = 'Check Status'
                else:
                    action_label = 'Open Hub'

            # Hide stale success confirmations that conflict with current registration/payment state.
            is_stale_success = (
                alert_tone == 'success'
                and any(token in text_for_classification for token in ('payment', 'verified', 'registration', 'confirmed', 'all set'))
            )
            if registration and registration.status == Registration.WAITLISTED and is_stale_success and not is_waitlist_update:
                continue
            if registration and requires_payment_now and is_stale_success and not is_waitlist_update:
                continue

            dedupe_key = (
                title_text.lower(),
                body_text.lower(),
                target_url,
                action_label.lower(),
            )
            if dedupe_key in seen_alert_keys:
                continue
            seen_alert_keys.add(dedupe_key)
            hub_recent_alerts.append({
                'id': alert.id,
                'title': title_text,
                'body': body_text,
                'target_url': target_url,
                'action_label': action_label,
                'icon': alert_icon,
                'tone': alert_tone,
                'type_label': alert_type_label,
                'time_ago': _time_ago(alert.created_at, now),
                'created_at_display': timezone.localtime(alert.created_at).strftime('%d %b %Y, %I:%M %p'),
                'is_read': bool(getattr(alert, 'is_read', False)),
            })
            if len(hub_recent_alerts) >= 5:
                break

    hub_primary_alert = hub_recent_alerts[0] if hub_recent_alerts else None
    if hub_primary_alert:
        from django.utils.http import url_has_allowed_host_and_scheme

        if not url_has_allowed_host_and_scheme(
            hub_primary_alert['target_url'], {request.get_host()}, require_https=request.is_secure()
        ):
            hub_primary_alert = {**hub_primary_alert, 'target_url': ''}

    # ── Team info ────────────────────────────────────────
    team = None
    team_name = ''
    team_tag = ''
    team_logo_url = ''
    team_detail_url = ''
    is_captain = False
    roster_locked = False
    if is_team and registration and registration.team_id:
        from apps.organizations.models import Team
        try:
            team = Team.objects.get(id=registration.team_id)
            team_name = team.name
            team_tag = team.tag or team.name[:3].upper()
            if hasattr(team, 'logo') and team.logo:
                team_logo_url = _normalize_media_url(team.logo.url)
            roster_locked = getattr(team, 'roster_locked', False)
            team_detail_url = f'/teams/{team.slug}/' if hasattr(team, 'slug') and team.slug else ''
        except Exception:
            pass

        # Check if current user is captain/IGL
        is_captain = any(m['user_id'] == user.id and m['is_captain_igl'] for m in squad)

    squad_comms_link, squad_comms_label = _resolve_squad_comms_link(registration, team=team)

    # ── Registration metadata (IGL / Coordinator) ─────
    registered_by_name = ''
    coordinator_info = {}
    if registration:
        # Who registered this entry
        if registration.user:
            registered_by_name = registration.user.get_full_name() or registration.user.username
        # Coordinator / IGL from registration_data
        reg_data = registration.registration_data or {}
        coord_role = reg_data.get('coordinator_role', '')
        coord_is_self = reg_data.get('coordinator_is_self', True)
        coord_member_id = reg_data.get('coordinator_member_id')
        if coord_role:
            coord_name = registered_by_name
            if not coord_is_self and coord_member_id:
                coord_member = next((m for m in squad if m['id'] == coord_member_id), None)
                if coord_member:
                    coord_name = coord_member['display_name']
            coordinator_info = {
                'role': coord_role,
                'name': coord_name,
            }

    platform_display_text = _platform_display_text(tournament)
    hub_command_center = _resolve_hub_command_center(
        tournament,
        registration,
        user,
        now=now,
        check_in=check_in,
        check_in_status=check_in_status,
        hub_critical_locked=hub_critical_locked,
        is_staff_view=is_staff_view,
    )
    hub_lifecycle_pipeline = _build_hub_lifecycle_pipeline(
        tournament,
        command_center=hub_command_center,
        completion_payload=hub_completion_payload,
        participant_ids=_resolve_hub_participant_ids(tournament, registration, user),
    )
    hub_official_pass = _build_hub_official_pass(
        user,
        tournament,
        registration,
        team_name=team_name,
        is_team=is_team,
        is_captain=is_captain,
        hub_critical_locked=hub_critical_locked,
    )
    hub_has_claimable_prize = False
    if registration and hub_completion_payload.get('completed'):
        try:
            from apps.tournaments.services.rewards_read_model import TournamentRewardsReadModel

            hub_rewards_preview = TournamentRewardsReadModel.hub_payload(
                tournament,
                user=user,
                registration=registration,
            )
            hub_has_claimable_prize = any(
                bool(item.get('claimable'))
                for item in (hub_rewards_preview.get('your_prizes') or [])
            ) or bool((hub_rewards_preview.get('your_result') or {}).get('claimable'))
        except Exception:
            hub_has_claimable_prize = False

    # Derive effective status so SSR templates show stage-aware truth.
    # TournamentResult with winner is authoritative: even if persisted status
    # is still LIVE, the event is complete.
    effective_status = getattr(tournament, 'get_effective_status', lambda: tournament.status)()
    # Authoritative completion override — same rule as the rest of the HUB
    # surfaces. Picks up post-finalization signals even when the model status
    # is still drifting.
    if (
        hub_completion_payload.get('completed')
        and effective_status not in ('completed', 'archived', 'cancelled')
    ):
        effective_status = 'completed'
    effective_status_display = dict(Tournament.STATUS_CHOICES).get(
        effective_status, tournament.get_status_display()
    )

    # T2-1: Stage-specific badge text for GROUP_PLAYOFF tournaments
    from apps.tournaments.services.play_in_stage_service import (
        PlayInStageService,
        get_play_in_config,
    )
    from apps.tournaments.services.round_naming import is_playoff_cross_group_mode
    playoff_cross_group = is_playoff_cross_group_mode(tournament)
    current_stage = getattr(tournament, 'get_current_stage', lambda: None)()
    play_in_cfg = get_play_in_config(tournament)
    stage_display = None
    if current_stage == 'group_stage':
        stage_display = 'Group Stage'
    elif current_stage == 'play_in_stage':
        stage_display = play_in_cfg.get('name') or 'Second Chance Group'
    elif current_stage == 'knockout_stage':
        stage_display = 'Knockout Stage'

    # T2-2: Participant progression messaging for multi-stage GROUP_PLAYOFF tournaments
    participant_progression = None
    if current_stage in ('play_in_stage', 'knockout_stage') and request.user.is_authenticated:
        try:
            pid = (registration.team_id if (is_team and registration) else request.user.id)
            stage_status = PlayInStageService.get_participant_stage_status(tournament, pid)
            if stage_status:
                participant_progression = {
                    'advanced': stage_status['code'] in ('direct_knockout_waiting', 'direct_qf_waiting', 'playoff_round_waiting', 'knockout_active', 'second_chance', 'champion', 'runner_up'),
                    'code': stage_status['code'],
                    'tone': stage_status.get('tone', 'info'),
                    'label': stage_status.get('label', ''),
                    'message': f"{stage_status.get('label', '')} — {stage_status.get('detail', '')}".strip(' —'),
                    'group_name': stage_status.get('group_name', ''),
                    'rank': stage_status.get('rank'),
                }
        except Exception:
            pass

    from apps.tournaments.security.visibility import can_view_tournament

    share_path = reverse('tournaments:detail', kwargs={'slug': tournament.slug})
    can_share = can_view_tournament(None, tournament)
    context = {
        'tournament': tournament,
        'registration': registration,
        'lobby': lobby,
        'is_team': is_team,

        # Effective status (stage-aware, not raw DB field)
        'effective_status': effective_status,
        'effective_status_display': effective_status_display,
        'current_stage': current_stage,
        'stage_display': stage_display,
        'playoff_cross_group': playoff_cross_group,
        'participant_progression': participant_progression,
        'hub_completion_payload': hub_completion_payload,
        'is_post_completion': bool(hub_completion_payload.get('completed')),

        # Status
        'user_status': user_status,
        'status_detail': status_detail,
        'check_in': check_in,
        'check_in_status': check_in_status,
        'check_in_countdown': check_in_countdown,
        'is_checked_in': check_in.is_checked_in if check_in else False,

        # Phase
        'phase_event': phase_event,
        'hub_share_url': request.build_absolute_uri(share_path) if can_share else '',
        'hub_invite_url': request.build_absolute_uri(reverse('tournaments:register', kwargs={'slug': tournament.slug})) if can_share else '',
        'hub_registration_open': effective_status == Tournament.REGISTRATION_OPEN and tournament.is_registration_open(),
        'hub_show_capacity': tournament.max_participants > 0 and effective_status in (Tournament.REGISTRATION_OPEN, Tournament.PUBLISHED),
        'hub_command_center': hub_command_center,
        'hub_has_bracket': Bracket.objects.filter(tournament=tournament).exists(),
        'hub_participation': _build_hub_participation(tournament, registration, request.user, check_in=check_in) if registration else None,
        'hub_lifecycle_pipeline': hub_lifecycle_pipeline,
        'hub_terms': hub_terms(tournament.game),
        'hub_official_pass': hub_official_pass,
        'hub_has_claimable_prize': hub_has_claimable_prize,

        # Squad
        'team': team,
        'team_name': team_name,
        'team_tag': team_tag,
        'team_logo_url': team_logo_url,
        'team_detail_url': team_detail_url,
        'is_captain': is_captain,
        'roster_locked': roster_locked,
        'registered_by_name': registered_by_name,
        'coordinator_info': coordinator_info,
        'igl_info': igl_info,
        'squad': squad,
        'starters': starters,
        'subs': subs,
        'coaches': coaches,
        'squad_warnings': squad_warnings,
        'squad_missing_members': squad_missing_members,
        'squad_comms_link': squad_comms_link,
        'squad_comms_label': squad_comms_label,
        'squad_ready': squad_ready,
        'min_roster': min_roster,
        'max_roster': max_roster,
        'squad_slots_needed': max(0, min_roster - len(starters)),

        # Announcements
        'announcements': announcements,
        'hub_lifecycle_events': hub_lifecycle_events,
        'hub_manual_announcements': hub_manual_announcements,

        # Tournament meta
        'reg_count': reg_count,
        'game_name': tournament.game.name if tournament.game else '',
        'game_spec': game_spec,
        'platform_display_text': platform_display_text,

        # Game theme (for per-game visual styling)
        'game_slug': tournament.game.slug if tournament.game else '',
        'game_primary_color': tournament.game.primary_color if tournament.game else '#00F0FF',
        'game_secondary_color': tournament.game.secondary_color if tournament.game else '#0C0C10',
        'game_accent_color': (tournament.game.accent_color or '#FFFFFF') if tournament.game else '#FFFFFF',
        'game_icon_url': _normalize_media_url(tournament.game.icon.url) if tournament.game and tournament.game.icon else '',
        'game_logo_url': _normalize_media_url(tournament.game.logo.url) if tournament.game and hasattr(tournament.game, 'logo') and tournament.game.logo else '',
        'game_card_url': _normalize_media_url(tournament.game.card_image.url) if tournament.game and hasattr(tournament.game, 'card_image') and tournament.game.card_image else '',

        # API endpoints (JS will poll these)
        'api_state_url': f'/tournaments/{tournament.slug}/hub/api/state/{query_suffix}',
        'api_checkin_url': f'/tournaments/{tournament.slug}/hub/api/check-in/{query_suffix}',
        'api_announcements_url': f'/tournaments/{tournament.slug}/hub/api/announcements/{query_suffix}',
        'api_roster_url': f'/tournaments/{tournament.slug}/hub/api/roster/{query_suffix}',
        'api_squad_url': f'/tournaments/{tournament.slug}/hub/api/squad/{query_suffix}',
        'api_squad_ping_url': f'/tournaments/{tournament.slug}/hub/api/squad/ping-missing/{query_suffix}',
        'api_squad_set_captain_url': f'/tournaments/{tournament.slug}/hub/api/squad/set-captain/{query_suffix}',
        'api_resources_url': f'/tournaments/{tournament.slug}/hub/api/resources/{query_suffix}',
        'api_prize_claim_url': f'/tournaments/{tournament.slug}/hub/api/prize-claim/{query_suffix}',
        'api_bracket_url': f'/tournaments/{tournament.slug}/hub/api/bracket/{query_suffix}',
        'api_standings_url': f'/tournaments/{tournament.slug}/hub/api/standings/{query_suffix}',
        'api_matches_url': f'/tournaments/{tournament.slug}/hub/api/matches/{query_suffix}',
        'api_participants_url': f'/tournaments/{tournament.slug}/hub/api/participants/{query_suffix}',
        'api_reschedule_settings_url': f'/tournaments/{tournament.slug}/hub/api/reschedule/settings/{query_suffix}',

        # Social / Contact
        'discord_url': tournament.social_discord or (lobby.discord_server_url if lobby else ''),
        'contact_email': tournament.contact_email or '',
        'contact_phone': getattr(tournament, 'contact_phone', '') or '',
        'organizer_name': tournament.organizer.get_full_name() or tournament.organizer.username if tournament.organizer else 'Organizer',
        'social_twitter': tournament.social_twitter or '',
        'social_instagram': tournament.social_instagram or '',
        'social_youtube': tournament.social_youtube or '',
        'social_website': tournament.social_website or '',
        'social_facebook': getattr(tournament, 'social_facebook', '') or '',
        'social_tiktok': getattr(tournament, 'social_tiktok', '') or '',
        'support_info': getattr(tournament, 'support_info', '') or '',

        # Streaming URLs
        'stream_twitch_url': getattr(tournament, 'stream_twitch_url', '') or '',
        'stream_youtube_url': getattr(tournament, 'stream_youtube_url', '') or '',

        # Support system API
        'api_support_url': f'/tournaments/{tournament.slug}/hub/api/support/{query_suffix}',

        # Registration/payment lock state
        'hub_critical_locked': hub_critical_locked,
        'hub_payment_verified': hub_payment_verified,
        'hub_lock_reason': hub_lock_reason,
        'hub_payment_action_url': hub_payment_action_url,
        'hub_payment_action_label': hub_payment_action_label,
        'hub_payment_action_hint': hub_payment_action_hint,
        'hub_payment_action_variant': hub_payment_action_variant,
        'hub_payment_action_enabled': hub_payment_action_enabled,
        'hub_recent_alerts': hub_recent_alerts,
        'hub_primary_alert': hub_primary_alert,
    }

    # Share Clips configuration for Hub tab & match history actions
    try:
        from apps.tournaments.models.clip import ClipSubmission
        from apps.tournaments.services import clip_submission_service as clip_svc
        from apps.tournaments.views.clips import build_clips_client_config

        clip_settings = clip_svc.get_or_create_clip_settings(tournament)
        drive_ready = clip_svc.drive_ready(clip_settings, tournament)
        clips_enabled = bool(clip_settings.enabled and drive_ready)
        if clip_settings.access_policy == clip_settings.ACCESS_MEMBERS_ONLY and not registration:
            clips_enabled = False
        participant_matches = clip_svc.get_participant_matches(tournament, user)
        clips_config = build_clips_client_config(
            tournament=tournament,
            clip_settings=clip_settings,
            source=ClipSubmission.SOURCE_HUB,
            matches=participant_matches,
        )
        clips_config['enabled'] = clips_enabled
        clips_config['csrfToken'] = ''  # populated client-side from #hub-shell data-csrf-token
        context.update({
            'clips_enabled': clips_enabled,
            'clips_config': clips_config,
            'clips_config_json': json.dumps(clips_config),
            'participant_matches': participant_matches,
            'clips_publication_notice': clip_settings.effective_publication_notice,
            'clips_max_file_size_mb': clip_settings.max_file_size_mb,
            'clips_max_files_per_session': clip_settings.max_files_per_session,
        })
    except Exception:
        context.update({
            'clips_enabled': False,
            'clips_config': {'enabled': False},
            'clips_config_json': '{"enabled":false}',
            'participant_matches': [],
            'clips_publication_notice': '',
            'clips_max_file_size_mb': 500,
            'clips_max_files_per_session': 10,
        })

    return context


def _build_status_detail(registration, check_in, tournament, now):
    """Build detailed status info for the status modal."""
    if not registration:
        return {
            'raw_status': 'staff',
            'label': 'Staff / Organizer',
            'registered_at': '',
            'registered_at_display': '',
            'tournament_name': tournament.name,
            'steps': [{'label': 'Organizer Access', 'done': True, 'icon': 'shield-check'}],
            'steps_json': json.dumps([{'label': 'Organizer Access', 'done': True, 'icon': 'shield-check'}]),
        }

    status = registration.status
    detail = {
        'raw_status': status,
        'label': _registration_status_label(registration, check_in),
        'registered_at': registration.created_at.isoformat() if registration.created_at else '',
        'registered_at_display': format_local(registration.created_at, '%b %d, %Y at %I:%M %p', label=False) if registration.created_at else '',
        'tournament_name': tournament.name,
        'steps': [],
    }

    # Build status timeline steps
    steps = [
        {
            'label': 'Registration Submitted',
            'done': True,
            'icon': 'check-circle',
        },
    ]

    if status in ('confirmed', 'auto_approved'):
        steps.append({'label': 'Registration Confirmed', 'done': True, 'icon': 'check-circle'})
    elif status == 'waitlisted':
        steps.append({'label': 'On Waitlist Queue', 'done': False, 'icon': 'hourglass', 'active': True})
    elif status == 'pending':
        payment = getattr(registration, 'payment', None)
        if payment and payment.status == 'rejected':
            steps.append({'label': 'Payment Rejected — Retry Required', 'done': False, 'icon': 'alert-triangle', 'active': True, 'error': True})
        elif payment and payment.status in ('pending', 'submitted'):
            steps.append({'label': 'Payment Under Review', 'done': False, 'icon': 'credit-card', 'active': True})
        elif tournament.has_entry_fee:
            steps.append({'label': 'Payment Required', 'done': False, 'icon': 'wallet', 'active': True})
        else:
            steps.append({'label': 'Awaiting Organizer Approval', 'done': False, 'icon': 'clock', 'active': True})
    elif status == 'payment_submitted':
        steps.append({'label': 'Payment Under Review', 'done': False, 'icon': 'credit-card', 'active': True})
    elif status == 'needs_review':
        steps.append({'label': 'Under Manual Review', 'done': False, 'icon': 'eye', 'active': True})

    # Check-in step
    if check_in and check_in.is_checked_in:
        steps.append({'label': 'Checked In', 'done': True, 'icon': 'check-circle'})
    elif check_in and check_in.is_forfeited:
        steps.append({'label': 'Eliminated', 'done': True, 'icon': 'x-circle', 'error': True})
    else:
        lobby = getattr(tournament, 'lobby', None)
        if lobby and lobby.check_in_opens_at:
            if now < lobby.check_in_opens_at:
                steps.append({'label': 'Check-In Not Yet Open', 'done': False, 'icon': 'clock'})
            elif lobby.check_in_closes_at and now < lobby.check_in_closes_at:
                steps.append({'label': 'Check-In Open — Action Required', 'done': False, 'icon': 'alert-circle', 'active': True})
            else:
                steps.append({'label': 'Check-In Window Closed', 'done': False, 'icon': 'lock'})
        else:
            steps.append({'label': 'Check-In', 'done': False, 'icon': 'clock'})

    # Tournament start
    eff_status = (
        tournament.get_effective_status()
        if hasattr(tournament, 'get_effective_status')
        else tournament.status
    )
    if eff_status == 'live':
        steps.append({'label': 'Tournament In Progress', 'done': True, 'icon': 'zap', 'active': True})
    elif eff_status == 'completed':
        steps.append({'label': 'Tournament Completed', 'done': True, 'icon': 'flag'})
    else:
        steps.append({'label': 'Tournament Starts', 'done': False, 'icon': 'play'})

    detail['steps'] = steps
    detail['steps_json'] = json.dumps(steps)
    return detail


def _get_next_phase_event(tournament, lobby, now, *, completed=False):
    """Determine the next critical event for the countdown."""
    events = []

    status = Tournament.COMPLETED if completed else tournament.status
    has_drawn_groups = Group.objects.filter(tournament=tournament, is_deleted=False).exists()
    reg_closed_by_capacity = bool(
        tournament.max_participants
        and Registration.objects.filter(
            tournament=tournament,
            status__in=[Registration.CONFIRMED, Registration.AUTO_APPROVED],
            is_deleted=False,
        ).count() >= tournament.max_participants
    )
    can_open_entries = (
        status in (Tournament.PUBLISHED, Tournament.REGISTRATION_OPEN)
        and not has_drawn_groups
        and not reg_closed_by_capacity
    )
    event_upcoming = status in (Tournament.PUBLISHED, Tournament.REGISTRATION_OPEN, Tournament.REGISTRATION_CLOSED)
    if can_open_entries and tournament.registration_start and now < tournament.registration_start:
        events.append({
            'label': 'Registration Opens',
            'target': tournament.registration_start.isoformat(),
            '_target_dt': tournament.registration_start,
            'type': 'info',
        })

    if can_open_entries and tournament.registration_end and now < tournament.registration_end:
        events.append({
            'label': 'Registration Closes',
            'target': tournament.registration_end.isoformat(),
            '_target_dt': tournament.registration_end,
            'type': 'warning',
        })

    if event_upcoming and lobby and lobby.check_in_required and lobby.check_in_opens_at and now < lobby.check_in_opens_at:
        events.append({
            'label': 'Check-In Opens',
            'target': lobby.check_in_opens_at.isoformat(),
            '_target_dt': lobby.check_in_opens_at,
            'type': 'info',
        })

    if (event_upcoming or status == Tournament.LIVE) and lobby and lobby.check_in_required and lobby.check_in_closes_at and now < lobby.check_in_closes_at:
        events.append({
            'label': 'Check-In Closes',
            'target': lobby.check_in_closes_at.isoformat(),
            '_target_dt': lobby.check_in_closes_at,
            'type': 'danger',
        })

    if event_upcoming and tournament.tournament_start and now < tournament.tournament_start:
        events.append({
            'label': 'Tournament Starts',
            'target': tournament.tournament_start.isoformat(),
            '_target_dt': tournament.tournament_start,
            'type': 'info',
        })

    # Return earliest upcoming event
    if events:
        events.sort(key=lambda e: e['_target_dt'])
        event, *later = events
        event.pop('_target_dt')
        try:
            event_zone = ZoneInfo(tournament.timezone_name or 'Asia/Dhaka')
        except (ZoneInfoNotFoundError, ValueError):
            event_zone = timezone.get_current_timezone()
        event['upcoming'] = [
            {'label': item['label'], 'target': item['target'],
             'display': timezone.localtime(item['_target_dt'], event_zone).strftime('%d %b, %I:%M %p %Z')}
            for item in later
        ]
        return event
    return {
        'label': '',
        'target': None,
        'type': 'success',
        'upcoming': [],
    }


def _registration_status_label(registration, check_in):
    """Human-readable status for the top bar."""
    if check_in and check_in.is_forfeited:
        return 'Eliminated'
    if check_in and check_in.is_checked_in:
        return 'Checked In'
    if not registration:
        return 'Staff / Organizer'
    status_map = {
        'confirmed': 'Confirmed',
        'auto_approved': 'Confirmed',
        'pending': 'Pending Approval',
        'payment_submitted': 'Payment Under Review',
        'needs_review': 'Under Review',
        'waitlisted': 'Waitlisted',
    }
    return status_map.get(registration.status, 'Entry received')


def _build_hub_participation(tournament, registration, user, *, check_in=None):
    """Where the player's entry stands and what happens next, from persisted state only.

    Shown on the Overview whenever there is no match to act on.
    """
    def when(value):
        if not value:
            return ''
        try:
            local = timezone.localtime(value, ZoneInfo(tournament.timezone_name or 'Asia/Dhaka'))
        except (ZoneInfoNotFoundError, ValueError):
            local = timezone.localtime(value)
        return f"{local.day} {local:%b}, {local:%I:%M %p}".replace(', 0', ', ')

    def state(key, tone, label, title, message, next_step, action=None, *, action_url=''):
        return {'key': key, 'tone': tone, 'label': label, 'title': title, 'message': message, 'next_step': next_step,
                'action_label': action[0] if action else '', 'action_tab': action[1] if action else '',
                'action_url': action_url}

    status = getattr(registration, 'status', '')
    preparation = ('Read the rules', 'rulebook') if (tournament.rules_text or tournament.rules_pdf) else ('View resources', 'resources')
    has_groups = tournament.format == Tournament.GROUP_PLAYOFF
    draw_word = 'group draw' if has_groups else 'draw'

    if _is_tournament_post_completion(tournament):
        return state('completed', 'info', 'Finished', 'Tournament complete', 'See the results and rewards available for this event.', '',
                     ('See results', 'results-achievements'))
    if tournament.status == Tournament.CANCELLED:
        return state('cancelled', 'warning', 'Cancelled', 'Tournament cancelled',
                     'Check organizer announcements for details.', '', ('Read announcements', 'announcements'))
    if status == Registration.WAITLISTED:
        return state('waitlisted', 'warning', 'Waitlist', "You're on the waitlist",
                     'You do not have a place in the draw yet.',
                     'If a place opens, your status changes here.', preparation)
    if status == Registration.PAYMENT_SUBMITTED:
        return state('payment_review', 'warning', 'Payment review', 'Payment being checked',
                     'Your entry is not confirmed until the organizer verifies the payment.',
                     'Your status changes here once it is checked.', ('Get help', 'support'))
    if status in (Registration.PENDING, Registration.NEEDS_REVIEW):
        if tournament.has_entry_fee:
            payment_status = getattr(getattr(registration, 'payment', None), 'status', '')
            if payment_status not in ('submitted', 'pending', 'verified', 'waived'):
                rejected = payment_status == 'rejected'
                return state('payment_needed', 'warning', 'Entry pending',
                             'Payment needs attention' if rejected else 'Complete your entry',
                             'Submit your payment details for organizer verification.', '',
                             ('Retry payment' if rejected else 'Complete payment', ''),
                             action_url=reverse('tournaments:payment_complete', kwargs={'registration_id': registration.id}))
            if payment_status in ('submitted', 'pending'):
                return state('payment_review', 'warning', 'Payment review', 'Payment being checked',
                             'Your entry becomes eligible after the organizer verifies the payment.', '',
                             ('Get help', 'support'))
        return state('pending', 'warning', 'Pending approval', 'Registration received',
                     'The organizer is reviewing your entry.',
                     '',
                     preparation)
    if status not in (Registration.CONFIRMED, Registration.AUTO_APPROVED):
        return state('unconfirmed', 'info', 'Entry', 'Your entry is not confirmed', 'Contact the organizer if this looks wrong.', '',
                     ('Get help', 'support'))

    standing = None
    if has_groups:
        mine = Q(team_id=registration.team_id) if registration.team_id else Q(user=user)
        my_standings = list(
            GroupStanding.objects.filter(mine, group__tournament=tournament, group__is_deleted=False, is_deleted=False)
            .select_related('group')
            .order_by('-group__display_order', 'id')
        )
        standing = my_standings[0] if my_standings else None
    if standing:
        from apps.tournaments.services.play_in_stage_service import PlayInStageService
        pid = registration.team_id if (tournament.participation_type == Tournament.TEAM and registration.team_id) else getattr(user, 'id', None)
        p_stage = PlayInStageService.get_participant_stage_status(tournament, pid)
        if p_stage and p_stage.get('code') == 'direct_qf_waiting':
            return state('grouped', 'success', 'Directly qualified', 'Quarter-Finals',
                         p_stage.get('detail', 'You skip the Playoff Round and start in the Quarter-Finals.'), '', ('View group standings', 'standings'))
        if p_stage and p_stage.get('code') == 'playoff_round_waiting':
            return state('grouped', 'warning', 'Qualified for Playoff', 'Playoff Round',
                         p_stage.get('detail', 'Playoff Round decides who enters the Quarter-Finals.'), '', ('View group standings', 'standings'))
        if p_stage and p_stage.get('code') == 'direct_knockout_waiting':
            return state('grouped', 'success', 'Directly qualified', 'Round of 16',
                         p_stage.get('detail', 'Waiting for the Second Chance Group to finish.'), '', ('View group standings', 'standings'))
        if p_stage and p_stage.get('code') == 'second_chance':
            return state('grouped', 'warning', 'Stage 2', standing.group.name,
                         p_stage.get('detail', 'Fresh 0-point table. Top 4 qualify for Round of 16.'), '', ('View Second Chance table', 'standings'))
        if p_stage and p_stage.get('code') == 'eliminated':
            return state('grouped', 'info', 'Tournament run ended', 'Eliminated',
                         p_stage.get('detail', 'Follow the remaining stages live.'), '', ('View standings', 'standings'))
        return state('grouped', 'success', 'My group', standing.group.name,
                     (p_stage.get('detail') if p_stage else 'Your group is confirmed.'), '', ('View group standings', 'standings'))
    if has_groups:
        from django.core.cache import cache
        from apps.tournaments.services.group_draw_identity import scheduled_draw_at
        draw_time = scheduled_draw_at(tournament)
        draw_url = reverse('tournaments:group_draw_live', kwargs={'slug': tournament.slug})
        session = cache.get(f"draw_session:{tournament.id}")
        if session and not session.get('finalized'):
            return state('draw_live', 'success', 'Live draw', 'The group draw is live',
                         '', '', ('Watch full screen', ''), action_url=draw_url)
        if draw_time and draw_time > timezone.now():
            result = state('draw_scheduled', 'info', 'Upcoming draw', 'Group draw',
                           when(draw_time), '', ('View draw & reminder', ''), action_url=draw_url)
            result['draw_at'] = draw_time.isoformat()
            return result
    if tournament.status == Tournament.REGISTRATION_OPEN:
        return state('confirmed', 'success', 'Confirmed', "You're in",
                     f'The {draw_word} follows registration.', '', preparation)
    if check_in and check_in.is_checked_in:
        return state('checked_in', 'success', 'Checked in', "You're checked in",
                     'Your attendance is recorded. Your next match appears here once it is assigned.',
                     '', ('View schedule', 'schedule'))

    if tournament.status == Tournament.LIVE:
        return state('live_waiting', 'success', 'Confirmed', 'Waiting for your next assignment',
                     'Your next match or lobby appears here when the organizer assigns it.',
                     '', ('View schedule', 'schedule'))
    starts = when(tournament.tournament_start)
    return state('awaiting_draw', 'success', 'Confirmed', f'Waiting for the {draw_word}', 'Your place is confirmed.',
                 (f'The event is scheduled to start {starts}. ' if starts else '') + 'Your first match appears here once it is set.',
                 ('View schedule', 'schedule'))


def _platform_display_text(tournament):
    """Return platform labels using same normalization as smart success view."""
    platform_value = getattr(tournament, 'platform', None)
    if not platform_value:
        return ''

    platform_choice_map = {
        str(key).lower(): str(label)
        for key, label in getattr(Tournament, 'PLATFORM_CHOICES', [])
    }

    parsed_platforms = None
    if isinstance(platform_value, list):
        parsed_platforms = platform_value
    else:
        raw_platform = str(platform_value).strip()
        if raw_platform.startswith('[') and raw_platform.endswith(']'):
            try:
                maybe_list = json.loads(raw_platform)
                if isinstance(maybe_list, list):
                    parsed_platforms = maybe_list
            except (TypeError, ValueError, json.JSONDecodeError):
                parsed_platforms = None
        if parsed_platforms is None:
            if ',' in raw_platform:
                parsed_platforms = [item.strip() for item in raw_platform.split(',') if item and item.strip()]
            else:
                parsed_platforms = [raw_platform]

    labels = []
    for token in parsed_platforms or []:
        key = str(token).strip().lower()
        if not key:
            continue
        label = platform_choice_map.get(key)
        if not label:
            label = str(token).replace('_', ' ').strip().title()
        if label not in labels:
            labels.append(label)

    return ', '.join(labels)


def _time_ago(dt, now=None):
    """Return e.g. '5 min ago', '2 hours ago'."""
    now = now or timezone.now()
    diff = now - dt
    seconds = diff.total_seconds()
    if seconds < 60:
        return 'just now'
    if seconds < 3600:
        m = int(seconds // 60)
        return f'{m} min ago'
    if seconds < 86400:
        h = int(seconds // 3600)
        return f'{h} hour{"s" if h != 1 else ""} ago'
    d = int(seconds // 86400)
    return f'{d} day{"s" if d != 1 else ""} ago'


def _normalize_media_url(value):
    """Normalise a media field .url value for the browser.

    Cloudinary-backed DBs store paths with a ``media/`` prefix
    (e.g. ``media/user_avatars/3/avatar_abc``).  Locally FileSystemStorage
    prepends MEDIA_URL ``/media/`` again, giving ``/media/media/…``.  This
    double-prefix is *intentional* — the MediaProxyMiddleware strips the
    leading ``/media/`` and uses the remainder (which still contains
    ``media/…``) as the Cloudinary public-ID.  Never collapse it.
    """
    raw = str(value or '').strip()
    if not raw:
        return ''
    # Absolute URL — already a CDN link, pass through.
    if raw.startswith('http://') or raw.startswith('https://'):
        return raw
    # Already has a leading slash — treat as ready-to-use path.
    if raw.startswith('/'):
        return raw
    # Bare relative path from DB (e.g. "media/user_avatars/…" or
    # "user_avatars/…") — prepend MEDIA_URL so the browser requests
    # /media/media/… or /media/user_avatars/… correctly.
    return '/media/' + raw


def _get_avatar_url(user):
    """Return user avatar URL or generated fallback.

    Null-safe: team registrations have ``user=None``; callers pass
    ``reg.user`` directly and must not crash. Returns a generic neutral
    placeholder when the user is missing.
    """
    if not user:
        return "https://ui-avatars.com/api/?name=%3F%3F&background=0A0A0E&color=fff&size=64"
    try:
        avatar = user.profile.get_avatar_url()
        if avatar:
            return _normalize_media_url(avatar)
    except Exception:
        pass
    initials = (getattr(user, 'username', '') or '??')[:2]
    return f"https://ui-avatars.com/api/?name={initials}&background=0A0A0E&color=fff&size=64"


def _build_participant_media_map(tournament, participant_ids):
    """Return {participant_id: logo_or_avatar_url} for team or solo tournaments."""
    from apps.tournaments.services.participant_identity import ParticipantIdentityService

    identities = ParticipantIdentityService.for_match_participants(
        tournament,
        participant_ids or set(),
    )
    return {
        int(pid): (
            identity.get('logo_url')
            or identity.get('avatar_url')
            or identity.get('image_url')
            or ''
        )
        for pid, identity in identities.items()
    }


def _json_response(payload, status=200, cache_control=None):
    resp = JsonResponse(payload, status=status)
    if cache_control:
        resp['Cache-Control'] = cache_control
    return resp


def _participant_reschedule_policy(tournament):
    """Return participant-rescheduling policy from tournament config."""
    config = tournament.config if isinstance(tournament.config, dict) else {}
    policy = config.get('participant_rescheduling')
    if not isinstance(policy, dict):
        policy = {}

    allow = bool(policy.get('allow_participant_rescheduling', False))

    raw_deadline_minutes = policy.get('deadline_minutes_before')
    if raw_deadline_minutes is None:
        raw_deadline_hours = policy.get('deadline_hours_before')
        if raw_deadline_hours is None:
            deadline_minutes = 120
        else:
            try:
                deadline_minutes = int(float(raw_deadline_hours) * 60)
            except (TypeError, ValueError):
                deadline_minutes = 120
    else:
        try:
            deadline_minutes = int(raw_deadline_minutes)
        except (TypeError, ValueError):
            deadline_minutes = 120

    deadline_minutes = max(5, min(deadline_minutes, 10080))
    return {
        'allow_participant_rescheduling': allow,
        'deadline_minutes_before': deadline_minutes,
        'deadline_hours_before': round(deadline_minutes / 60, 2),
    }


def _set_participant_reschedule_policy(tournament, *, allow, deadline_minutes, updated_by_id=None):
    """Persist participant rescheduling policy in tournament config."""
    config = tournament.config if isinstance(tournament.config, dict) else {}
    policy = config.get('participant_rescheduling') if isinstance(config.get('participant_rescheduling'), dict) else {}

    policy['allow_participant_rescheduling'] = bool(allow)
    policy['deadline_minutes_before'] = int(max(5, min(int(deadline_minutes), 10080)))
    policy['updated_at'] = timezone.now().isoformat()
    policy['updated_by'] = updated_by_id

    config['participant_rescheduling'] = policy
    tournament.config = config
    tournament.save(update_fields=['config'])


def _resolve_user_match_side(user, tournament, match, registration=None):
    """Resolve whether the user is participant1 (1) or participant2 (2) for this match."""
    if not user or not user.is_authenticated:
        return None

    if tournament.participation_type == 'team':
        team_ids = set()
        if registration and registration.team_id:
            team_ids.add(registration.team_id)
        else:
            from apps.organizations.models import TeamMembership

            team_ids = set(
                TeamMembership.objects.filter(
                    user=user,
                    status=TeamMembership.Status.ACTIVE,
                ).values_list('team_id', flat=True)
            )

        if match.participant1_id in team_ids:
            return 1
        if match.participant2_id in team_ids:
            return 2
        return None

    if match.participant1_id == user.id:
        return 1
    if match.participant2_id == user.id:
        return 2
    return None


def _match_registered_user_ids(tournament, match):
    """Resolve registered user ids associated with both match participants."""
    participant_ids = [pid for pid in (match.participant1_id, match.participant2_id) if pid]
    if not participant_ids:
        return []

    regs = Registration.objects.filter(
        tournament=tournament,
        status__in=[Registration.CONFIRMED, Registration.AUTO_APPROVED],
        is_deleted=False,
        user__isnull=False,
    ).filter(
        models.Q(user_id__in=participant_ids) | models.Q(team_id__in=participant_ids)
    )
    return list(regs.values_list('user_id', flat=True).distinct())


def _participant_user_ids_for_side(tournament, participant_id):
    """Resolve registered user IDs for a specific participant id (team or solo)."""
    if not participant_id:
        return []

    regs = Registration.objects.filter(
        tournament=tournament,
        status__in=[Registration.CONFIRMED, Registration.AUTO_APPROVED],
        is_deleted=False,
        user__isnull=False,
    ).filter(
        models.Q(user_id=participant_id) | models.Q(team_id=participant_id)
    )
    return list(regs.values_list('user_id', flat=True).distinct())


def _serialize_reschedule_request(req):
    if not req:
        return None
    return {
        'id': str(req.id),
        'match_id': req.match_id,
        'status': req.status,
        'proposer_side': req.proposer_side,
        'requested_by_id': req.requested_by_id,
        'reviewed_by_id': req.reviewed_by_id,
        'old_time': req.old_time.isoformat() if req.old_time else None,
        'new_time': req.new_time.isoformat() if req.new_time else None,
        'reason': req.reason,
        'response_note': getattr(req, 'response_note', '') or '',
        'expires_at': req.expires_at.isoformat() if getattr(req, 'expires_at', None) else None,
        'reviewed_at': req.reviewed_at.isoformat() if getattr(req, 'reviewed_at', None) else None,
        'created_at': req.created_at.isoformat() if req.created_at else None,
        'updated_at': req.updated_at.isoformat() if req.updated_at else None,
    }


def _group_projection_token(group_name: str) -> str:
    """Convert group names into compact projection labels (e.g. Group A -> A)."""
    raw = str(group_name or '').strip()
    if not raw:
        return ''

    lower = raw.lower()
    if lower.startswith('group '):
        token = raw[6:].strip()
        if token:
            return token

    return raw


def _build_group_context_payload(tournament, has_groups, groups_drawn, group_status, group_message, projected_pairs):
    """Build unified group_context payload for pending / group-stage bracket responses."""
    from apps.tournaments.services.play_in_stage_service import (
        get_play_in_config as _get_pi_cfg,
        get_primary_groups as _get_prim_groups,
        is_play_in_enabled as _is_pi_on,
    )
    from apps.tournaments.services.round_naming import (
        get_playoff_cross_group_spec,
        is_playoff_cross_group_mode,
    )
    _prim_groups = _get_prim_groups(tournament)
    _pi_cfg = _get_pi_cfg(tournament)
    _pi_on = _is_pi_on(tournament)
    _po_cg_on = is_playoff_cross_group_mode(tournament)
    _num_groups = len(_prim_groups) or (4 if _po_cg_on else 6)
    _group_size = _prim_groups[0].max_participants if _prim_groups else (5 if _po_cg_on else 3)
    _po_cg_payload = {
        'enabled': _po_cg_on,
        'num_groups': _num_groups,
        'group_size': _group_size,
        'total_matches': (_num_groups * (_group_size * (_group_size - 1) // 2)) + 11 if _po_cg_on else 0,
        **(get_playoff_cross_group_spec(_prim_groups) if _po_cg_on else {}),
    }
    _proj_title = (
        'Projected Playoff & Quarter-Final Path'
        if _po_cg_on and projected_pairs
        else ('Projected Seeding (Cross-Match)' if projected_pairs else '')
    )
    return {
        'has_groups': has_groups,
        'groups_drawn': groups_drawn,
        'status': group_status,
        'message': group_message,
        'projected_seeding_pairs': [] if _pi_on else projected_pairs,
        'projected_seeding_title': '' if _pi_on else _proj_title,
        'playoff_cross_group': _po_cg_payload,
        'play_in_stage': {
            'enabled': _pi_on,
            'name': _pi_cfg.get('name', 'Second Chance Group'),
            'source_rank': _pi_cfg.get('source_rank', 3),
            'advancement_count': _pi_cfg.get('advancement_count', 4),
            'num_groups': len(_prim_groups) or 6,
            'group_size': _prim_groups[0].max_participants if _prim_groups else 3,
            'direct_per_group': _prim_groups[0].advancement_count if _prim_groups else 2,
        },
    }


def _build_projected_cross_match_pairs(groups, tournament=None) -> list[dict[str, str]]:
    """Build projected seeding placeholders for adjacent group cross-matches."""
    from apps.tournaments.services.round_naming import (
        get_playoff_cross_group_spec,
        is_playoff_cross_group_mode,
    )
    if tournament is not None and is_playoff_cross_group_mode(tournament) and groups and len(groups) >= 4:
        spec = get_playoff_cross_group_spec(groups)
        return [
            {'p1_label': p['p1'], 'p2_label': p['p2'], 'code': p['code'], 'feeds_qf': p['feeds_qf']}
            for p in spec['playoff_matches']
        ]

    pairs: list[dict[str, str]] = []
    if not groups or len(groups) < 2:
        return pairs

    ordered = sorted(groups, key=lambda group: (group.display_order, group.id))
    for idx in range(0, len(ordered), 2):
        if idx + 1 >= len(ordered):
            break

        group_a = ordered[idx]
        group_b = ordered[idx + 1]
        token_a = _group_projection_token(group_a.name)
        token_b = _group_projection_token(group_b.name)
        if not token_a or not token_b:
            continue

        pairs.append({'p1_label': f'{token_a}1', 'p2_label': f'{token_b}2'})

        # Only render runner-up cross-match when both groups advance >= 2.
        if min(int(group_a.advancement_count or 0), int(group_b.advancement_count or 0)) >= 2:
            pairs.append({'p1_label': f'{token_b}1', 'p2_label': f'{token_a}2'})

    return pairs


# ────────────────────────────────────────────────────────────
# Views
# ────────────────────────────────────────────────────────────

class TournamentHubView(LoginRequiredMixin, View):
    """
    The Hub — participant's unified Mission Control.

    GET renders the SPA shell; all subsequent data loads happen via
    the JSON API endpoints below.
    """
    template_name = 'tournaments/hub/hub.html'

    def get(self, request, slug):
        tournament = get_object_or_404(
            Tournament.objects.select_related('game', 'lobby'),
            slug=slug,
        )

        # Staff / organizer bypass — they don't need a registration
        is_staff_or_organizer = _is_tournament_staff_or_organizer(request.user, tournament)

        registration = _get_user_registration(request.user, tournament)
        if not registration and not is_staff_or_organizer:
            messages.warning(
                request,
                "You must be registered for this tournament to access The Hub."
            )
            return redirect('tournaments:detail', slug=slug)

        view_mode = _resolve_hub_view_mode(request, tournament, registration)
        context = _build_hub_context(
            request,
            tournament,
            registration,
            query_suffix=view_mode['query_suffix'],
            is_staff_view=view_mode['is_staff_view'],
        )
        context.update(view_mode)
        from apps.tournaments.services import tournament_stats
        try:  # leaders for the Stats tab (TCR-18/19), Golden Boot and Player of the Match cards; None hides the tab
            stats = tournament_stats.build(
                tournament, viewer_ids=_resolve_hub_participant_ids(tournament, registration, request.user))
            context['hub_stats'] = stats
            context['hub_stats_share'] = tournament_stats.share_payload(
                tournament, stats, url=request.build_absolute_uri(reverse('tournaments:detail', args=[tournament.slug])))
            context['hub_golden_boot'] = tournament_stats.golden_boot(tournament)  # whatever boards are switched on
            context['hub_potm'] = tournament_stats.latest_player_of_the_match(tournament)
        except Exception:
            logger.exception('Hub stats failed for tournament %s', tournament.id)
            context['hub_stats'] = context['hub_golden_boot'] = context['hub_potm'] = None
        context['hub_view_as_staff_url'] = request.path
        context['hub_view_as_participant_url'] = f"{request.path}?view_as=participant"
        return render(request, self.template_name, context)


class HubStateAPIView(LoginRequiredMixin, View):
    """
    JSON endpoint: returns current hub state for real-time polling.
    Called every 15-30s by the JS engine.
    """

    def get(self, request, slug):
        tournament = get_object_or_404(Tournament.objects.select_related('game', 'lobby'), slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return _json_response({'error': 'not_registered'}, status=403, cache_control='no-store')

        view_mode = _resolve_hub_view_mode(request, tournament, registration)
        now = timezone.now()
        lobby = _hub_lobby(tournament)
        hub_critical_locked = _critical_actions_locked(request.user, tournament, registration)
        check_in_status = lobby.check_in_status if lobby else 'not_configured'

        # Auto-converge (idempotent) so polled state reflects completed status.
        try:
            from apps.tournaments.services.completion_truth import (
                ensure_post_finalization,
            )
            api_completion_payload = ensure_post_finalization(tournament)
        except Exception:
            api_completion_payload = {'completed': False}

        # Check-in state
        check_in = _hub_check_in_record(tournament, registration, request.user) if lobby else None

        phase_event = _get_next_phase_event(tournament, lobby, now, completed=api_completion_payload.get('completed'))
        command_center = _resolve_hub_command_center(
            tournament,
            registration,
            request.user,
            now=now,
            check_in=check_in,
            check_in_status=check_in_status,
            hub_critical_locked=hub_critical_locked,
            is_staff_view=view_mode['is_staff_view'],
        )
        lifecycle_pipeline = _build_hub_lifecycle_pipeline(
            tournament,
            command_center=command_center,
            completion_payload=api_completion_payload,
        )

        data = {
            'tournament_status': getattr(tournament, 'get_effective_status', lambda: tournament.status)(),
            'current_stage': tournament.get_current_stage(),
            'participation': _build_hub_participation(tournament, registration, request.user, check_in=check_in) if registration else None,
            'user_status': _registration_status_label(registration, check_in),
            'phase_event': phase_event,
            'command_center': command_center,
            'lifecycle_pipeline': lifecycle_pipeline,
            'check_in': {
                'status': check_in_status,
                'is_open': lobby.is_check_in_open if lobby else False,
                'is_checked_in': check_in.is_checked_in if check_in else False,
                'countdown': lobby.check_in_countdown_seconds if lobby else 0,
            },
            'reg_count': Registration.objects.filter(
                tournament=tournament,
                is_deleted=False,
                status__in=[Registration.CONFIRMED, Registration.AUTO_APPROVED],
            ).count(),
            'registration_open': tournament.is_registration_open(),
            'capacity': tournament.max_participants,
            'server_time': now.isoformat(),
        }
        return _json_response(data, cache_control='no-store')


@method_decorator(csrf_protect, name='dispatch')
class HubCheckInAPIView(LoginRequiredMixin, View):
    """POST: perform check-in for the current user/team."""

    def post(self, request, slug):
        tournament = get_object_or_404(Tournament, slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return JsonResponse({'error': 'not_registered'}, status=403)

        lock_resp = _forbidden_if_critical_locked(request, tournament, registration)
        if lock_resp:
            return lock_resp

        if not getattr(tournament, 'lobby', None):
            return participant_checkin(request, slug)

        try:
            team_id = None
            if tournament.participation_type == 'team' and registration and registration.team_id:
                team_id = registration.team_id

            check_in = LobbyService.perform_check_in(
                tournament_id=tournament.id,
                user_id=request.user.id,
                team_id=team_id,
            )
            return JsonResponse({
                'success': True,
                'checked_in_at': check_in.checked_in_at.isoformat() if check_in.checked_in_at else None,
            })
        except Exception as e:
            return JsonResponse({'success': False, 'error': str(e)}, status=400)


class HubAnnouncementsAPIView(LoginRequiredMixin, View):
    """GET: poll announcements since a given timestamp."""

    def get(self, request, slug):
        tournament = get_object_or_404(Tournament, slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return _json_response({'error': 'not_registered'}, status=403, cache_control='no-store')

        try:
            limit = int(request.GET.get('limit', '20'))
        except (TypeError, ValueError):
            limit = 20
        limit = max(5, min(limit, 100))

        try:
            offset = int(request.GET.get('offset', '0'))
        except (TypeError, ValueError):
            offset = 0
        offset = max(0, offset)

        now = timezone.now()
        data_plus_one = _build_hub_announcements(
            tournament,
            now=now,
            limit=limit + 1,
            offset=offset,
            user=request.user,
            registration=registration,
            include_derived=False,
        )
        has_more = len(data_plus_one) > limit
        data = data_plus_one[:limit]

        return _json_response({
            'announcements': data,
            'meta': {
                'limit': limit,
                'offset': offset,
                'returned': len(data),
                'has_more': has_more,
                'next_offset': (offset + len(data)) if has_more else None,
            },
        }, cache_control='private, max-age=15')


class HubUnifiedAPIView(LoginRequiredMixin, View):
    """
    GET: Unified hub endpoint returning state + announcements in one request.
    Replaces separate state/announcements polling with a single call.
    Supports ETag for conditional requests (304 Not Modified).
    """

    def get(self, request, slug):
        import hashlib

        tournament = get_object_or_404(Tournament.objects.select_related('game', 'lobby'), slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return _json_response({'error': 'not_registered'}, status=403, cache_control='no-store')

        view_mode = _resolve_hub_view_mode(request, tournament, registration)
        now = timezone.now()
        lobby = _hub_lobby(tournament)
        hub_critical_locked = _critical_actions_locked(request.user, tournament, registration)
        check_in_status = lobby.check_in_status if lobby else 'not_configured'

        # Check-in state
        check_in = _hub_check_in_record(tournament, registration, request.user) if lobby else None

        # Auto-converge (idempotent) before composing unified payload.
        try:
            from apps.tournaments.services.completion_truth import (
                ensure_post_finalization,
            )
            unified_completion_payload = ensure_post_finalization(tournament)
        except Exception:
            unified_completion_payload = {'completed': False}
        phase_event = _get_next_phase_event(tournament, lobby, now, completed=unified_completion_payload.get('completed'))
        command_center = _resolve_hub_command_center(
            tournament, registration, request.user,
            now=now, check_in=check_in, check_in_status=check_in_status,
            hub_critical_locked=hub_critical_locked,
            is_staff_view=view_mode['is_staff_view'],
        )
        lifecycle_pipeline = _build_hub_lifecycle_pipeline(
            tournament,
            command_center=command_center,
            completion_payload=unified_completion_payload,
        )

        reg_count = Registration.objects.filter(
            tournament=tournament, is_deleted=False,
            status__in=[Registration.CONFIRMED, Registration.AUTO_APPROVED],
        ).count()

        # Announcements (compact: first 20)
        announcements = _build_hub_announcements(
            tournament,
            now=now,
            limit=20,
            offset=0,
            user=request.user,
            registration=registration,
            include_derived=False,
        )

        payload = {
            'state': {
                'tournament_status': getattr(tournament, 'get_effective_status', lambda: tournament.status)(),
                'participation': _build_hub_participation(tournament, registration, request.user, check_in=check_in) if registration else None,
                'user_status': _registration_status_label(registration, check_in),
                'phase_event': phase_event,
                'command_center': command_center,
                'lifecycle_pipeline': lifecycle_pipeline,
                'check_in': {
                    'status': check_in_status,
                    'is_open': lobby.is_check_in_open if lobby else False,
                    'is_checked_in': check_in.is_checked_in if check_in else False,
                    'countdown': lobby.check_in_countdown_seconds if lobby else 0,
                },
                'reg_count': reg_count,
                'registration_open': tournament.is_registration_open(),
                'capacity': tournament.max_participants,
                'server_time': now.isoformat(),
            },
            'announcements': announcements,
        }

        # ETag: hash of tournament.updated_at + status + reg_count + announcement count
        etag_source = f"{tournament.updated_at.isoformat()}:{tournament.status}:{reg_count}:{len(announcements)}"
        etag = '"' + hashlib.md5(etag_source.encode()).hexdigest() + '"'

        # Check If-None-Match
        if_none_match = request.META.get('HTTP_IF_NONE_MATCH', '')
        if if_none_match == etag:
            resp = JsonResponse({}, status=304)
            resp['ETag'] = etag
            resp['Cache-Control'] = 'private, max-age=10'
            return resp

        resp = JsonResponse(payload, status=200)
        resp['Cache-Control'] = 'private, max-age=10'
        resp['ETag'] = etag
        return resp


class HubAlertDeleteAPIView(LoginRequiredMixin, View):
    """POST: delete a single Action Center alert for the current user."""

    def post(self, request, slug, notification_id):
        tournament = get_object_or_404(Tournament, slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return JsonResponse({'success': False, 'error': 'not_registered'}, status=403)

        deleted_count, _ = Notification.objects.filter(
            id=notification_id,
            recipient=request.user,
            tournament_id=tournament.id,
        ).delete()
        return JsonResponse({'success': deleted_count > 0, 'deleted_count': deleted_count})


class HubAlertsClearAPIView(LoginRequiredMixin, View):
    """POST: clear all Action Center alerts for this tournament and user."""

    def post(self, request, slug):
        tournament = get_object_or_404(Tournament, slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return JsonResponse({'success': False, 'error': 'not_registered'}, status=403)

        deleted_count, _ = Notification.objects.filter(
            recipient=request.user,
            tournament_id=tournament.id,
        ).delete()
        return JsonResponse({'success': True, 'deleted_count': deleted_count})


class HubRosterAPIView(LoginRequiredMixin, View):
    """GET: full tournament roster with check-in status."""

    def get(self, request, slug):
        tournament = get_object_or_404(Tournament, slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return JsonResponse({'error': 'not_registered'}, status=403)

        try:
            roster_data = LobbyService.get_roster(tournament.id)
            return JsonResponse(roster_data)
        except Exception as e:
            logger.error(f"Error fetching roster for {slug}: {e}", exc_info=True)
            return JsonResponse({'error': 'Failed to load roster'}, status=500)


class HubSquadAPIView(LoginRequiredMixin, View):
    """
    POST: swap a team member's roster slot (STARTER <-> SUBSTITUTE).
    Only team captains can perform swaps, and only when roster isn't locked.
    """

    def post(self, request, slug):
        tournament = get_object_or_404(Tournament, slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return JsonResponse({'error': 'not_registered'}, status=403)

        lock_resp = _forbidden_if_critical_locked(request, tournament, registration)
        if lock_resp:
            return lock_resp

        if not registration or tournament.participation_type != 'team' or not registration.team_id:
            return JsonResponse({'error': 'Not a team tournament'}, status=400)

        from apps.organizations.models import Team, TeamMembership
        from apps.games.services import game_service

        # Verify captain
        try:
            captain_membership = TeamMembership.objects.get(
                team_id=registration.team_id,
                user=request.user,
                status=TeamMembership.Status.ACTIVE,
                is_tournament_captain=True,
            )
        except TeamMembership.DoesNotExist:
            return JsonResponse({'error': 'Only the team captain can modify the roster'}, status=403)

        # Check roster lock
        try:
            team = Team.objects.get(id=registration.team_id)
            if getattr(team, 'roster_locked', False):
                return JsonResponse({'error': 'Roster is locked. Changes are not allowed.'}, status=400)
        except Team.DoesNotExist:
            return JsonResponse({'error': 'Team not found'}, status=404)

        # Parse request
        try:
            body = json.loads(request.body)
            membership_id = body.get('membership_id')
            new_slot = body.get('new_slot', '').upper()
        except (json.JSONDecodeError, AttributeError):
            return JsonResponse({'error': 'Invalid JSON'}, status=400)

        if new_slot not in ('STARTER', 'SUBSTITUTE'):
            return JsonResponse({'error': 'Invalid slot. Must be STARTER or SUBSTITUTE.'}, status=400)

        # Get the membership
        try:
            membership = TeamMembership.objects.get(
                id=membership_id,
                team_id=registration.team_id,
                status=TeamMembership.Status.ACTIVE,
            )
        except TeamMembership.DoesNotExist:
            return JsonResponse({'error': 'Team member not found'}, status=404)

        # Don't allow moving the captain
        if membership.is_tournament_captain:
            return JsonResponse({'error': 'Cannot change the captain\'s roster slot'}, status=400)

        # Validate roster limits
        if new_slot == 'STARTER':
            try:
                rl = game_service.get_roster_limits(tournament.game)
                max_starters = rl.get('max_team_size', 99)
                current_starters = TeamMembership.objects.filter(
                    team_id=registration.team_id,
                    status=TeamMembership.Status.ACTIVE,
                    roster_slot='STARTER',
                ).count()
                if current_starters >= max_starters:
                    return JsonResponse({
                        'error': f'Maximum starters ({max_starters}) already reached'
                    }, status=400)
            except Exception:
                pass

        # Perform the swap
        old_slot = membership.roster_slot
        membership.roster_slot = new_slot
        membership.save(update_fields=['roster_slot'])

        # Keep lineup snapshot in sync when present
        try:
            snapshot = registration.lineup_snapshot if registration else None
            if isinstance(snapshot, list) and snapshot:
                updated = False
                for entry in snapshot:
                    if entry.get('user_id') == membership.user_id:
                        entry['roster_slot'] = new_slot
                        updated = True
                        break
                if not updated:
                    snapshot.append({
                        'user_id': membership.user_id,
                        'username': membership.user.username,
                        'display_name': membership.display_name or membership.user.get_full_name() or membership.user.username,
                        'role': membership.role,
                        'player_role': membership.player_role or '',
                        'roster_slot': new_slot,
                        'is_igl': bool(membership.is_tournament_captain),
                    })
                registration.lineup_snapshot = snapshot
                registration.save(update_fields=['lineup_snapshot'])
        except Exception as exc:
            logger.warning(
                "Failed to sync lineup snapshot after hub swap (reg=%s): %s",
                getattr(registration, 'id', None),
                exc,
            )

        # Invalidate TOC participant caches so the participants tab reflects the
        # new roster slot immediately rather than waiting for the cache bucket
        # rotation (~8s).
        try:
            from apps.tournaments.api.toc.cache_utils import bump_toc_scopes
            bump_toc_scopes(tournament.id, 'participants', 'participants_adv')
        except Exception:
            pass

        logger.info(
            "Hub squad swap: user=%s team=%d member=%d %s -> %s (tournament=%s)",
            request.user.username, registration.team_id, membership_id, old_slot, new_slot, slug
        )

        return JsonResponse({
            'success': True,
            'membership_id': membership_id,
            'old_slot': old_slot,
            'new_slot': new_slot,
            'display_name': membership.display_name or membership.user.get_full_name() or membership.user.username,
        })


class HubSquadSetCaptainAPIView(LoginRequiredMixin, View):
    """
    POST: change which team member is the tournament captain / IGL.

    Body: {"membership_id": <int>}

    Only the current captain or a tournament organizer/admin can perform this.
    Updates `TeamMembership.is_tournament_captain` flags (clearing the previous
    captain) and keeps `Registration.lineup_snapshot` in sync so the Hub squad
    tab and TOC participants page display the same captain/IGL.
    """

    def post(self, request, slug):
        tournament = get_object_or_404(Tournament, slug=slug)
        registration = _get_user_registration(request.user, tournament)
        is_staff = _is_tournament_staff_or_organizer(request.user, tournament)
        if not registration and not is_staff:
            return JsonResponse({'error': 'not_registered'}, status=403)

        lock_resp = _forbidden_if_critical_locked(request, tournament, registration)
        if lock_resp:
            return lock_resp

        if not registration or tournament.participation_type != 'team' or not registration.team_id:
            return JsonResponse({'error': 'Not a team tournament'}, status=400)

        from apps.organizations.models import Team, TeamMembership

        # Authorize: current captain or tournament staff/organizer
        if not is_staff:
            try:
                TeamMembership.objects.get(
                    team_id=registration.team_id,
                    user=request.user,
                    status=TeamMembership.Status.ACTIVE,
                    is_tournament_captain=True,
                )
            except TeamMembership.DoesNotExist:
                return JsonResponse({'error': 'Only the team captain can reassign Captain/IGL.'}, status=403)

        # Roster lock guard
        try:
            team = Team.objects.get(id=registration.team_id)
            if getattr(team, 'roster_locked', False):
                return JsonResponse({'error': 'Roster is locked. Changes are not allowed.'}, status=400)
        except Team.DoesNotExist:
            return JsonResponse({'error': 'Team not found'}, status=404)

        try:
            body = json.loads(request.body or '{}')
            membership_id = int(body.get('membership_id'))
        except (json.JSONDecodeError, AttributeError, TypeError, ValueError):
            return JsonResponse({'error': 'Invalid membership_id'}, status=400)

        try:
            new_captain = TeamMembership.objects.select_related('user').get(
                id=membership_id,
                team_id=registration.team_id,
                status=TeamMembership.Status.ACTIVE,
            )
        except TeamMembership.DoesNotExist:
            return JsonResponse({'error': 'Team member not found'}, status=404)

        # Only an active starter is eligible to be Captain/IGL.
        if (new_captain.roster_slot or 'STARTER') != 'STARTER':
            return JsonResponse({'error': 'Captain/IGL must be an active starter.'}, status=400)

        # Atomically swap the captain flag.
        previous_captains = TeamMembership.objects.filter(
            team_id=registration.team_id,
            is_tournament_captain=True,
        ).exclude(id=new_captain.id)

        for m in previous_captains:
            if m.is_tournament_captain:
                m.is_tournament_captain = False
                m.save(update_fields=['is_tournament_captain'])

        if not new_captain.is_tournament_captain:
            new_captain.is_tournament_captain = True
            new_captain.save(update_fields=['is_tournament_captain'])

        # Keep lineup_snapshot.is_igl in sync.
        try:
            snapshot = registration.lineup_snapshot if isinstance(registration.lineup_snapshot, list) else None
            if snapshot:
                touched = False
                for entry in snapshot:
                    if not isinstance(entry, dict):
                        continue
                    target = (entry.get('user_id') == new_captain.user_id)
                    if entry.get('is_igl') != target:
                        entry['is_igl'] = target
                        touched = True
                if touched:
                    registration.lineup_snapshot = snapshot
                    registration.save(update_fields=['lineup_snapshot'])
        except Exception as exc:
            logger.warning(
                "Failed to sync lineup snapshot after captain change (reg=%s): %s",
                getattr(registration, 'id', None), exc,
            )

        # Bump TOC participant cache so the participants tab reflects the change.
        try:
            from apps.tournaments.api.toc.cache_utils import bump_toc_scopes
            bump_toc_scopes(tournament.id, 'participants', 'participants_adv')
        except Exception:
            pass

        display_name = (
            new_captain.display_name
            or (new_captain.user.get_full_name() if new_captain.user else '')
            or (new_captain.user.username if new_captain.user else 'Unknown')
        )
        logger.info(
            "Hub squad captain change: user=%s team=%d new_captain=%d (tournament=%s)",
            request.user.username, registration.team_id, new_captain.id, slug,
        )

        return JsonResponse({
            'success': True,
            'membership_id': new_captain.id,
            'user_id': new_captain.user_id,
            'display_name': display_name,
        })


class HubSquadPingMissingAPIView(LoginRequiredMixin, View):
    """POST: notify missing Game IDs for the current squad."""

    def post(self, request, slug):
        tournament = get_object_or_404(Tournament, slug=slug)
        registration = _get_user_registration(request.user, tournament)
        is_staff = _is_tournament_staff_or_organizer(request.user, tournament)
        if not registration and not is_staff:
            return JsonResponse({'error': 'not_registered'}, status=403)

        if not registration or tournament.participation_type != 'team' or not registration.team_id:
            return JsonResponse({'error': 'Not a team tournament'}, status=400)

        if not is_staff:
            from apps.organizations.models import TeamMembership
            try:
                TeamMembership.objects.get(
                    team_id=registration.team_id,
                    user=request.user,
                    status=TeamMembership.Status.ACTIVE,
                    is_tournament_captain=True,
                )
            except TeamMembership.DoesNotExist:
                return JsonResponse({'error': 'Only the team captain can notify missing players'}, status=403)

        try:
            body = json.loads(request.body or '{}')
            if not isinstance(body, dict):
                body = {}
        except (json.JSONDecodeError, ValueError, TypeError):
            body = {}
        target_user_id = body.get('user_id')
        try:
            target_user_id = int(target_user_id)
        except (TypeError, ValueError):
            target_user_id = None

        from apps.organizations.models import TeamMembership
        members = TeamMembership.objects.filter(
            team_id=registration.team_id,
            status=TeamMembership.Status.ACTIVE,
        ).select_related('user')
        member_user_ids = [m.user_id for m in members]

        if target_user_id and target_user_id not in member_user_ids:
            return JsonResponse({'error': 'Invalid target user'}, status=404)

        lineup_snapshot = getattr(registration, 'lineup_snapshot', None) or []
        user_ids = [e.get('user_id') for e in lineup_snapshot if e.get('user_id')] or member_user_ids

        passport_map = {}
        if tournament.game and user_ids:
            try:
                from apps.user_profile.services.game_passport_service import GamePassportService

                passport_map = GamePassportService.get_passports_bulk(user_ids, tournament.game.slug)
            except Exception:
                passport_map = {}

        def _has_game_id(entry, user_id):
            game_id = str(entry.get('game_id') or entry.get('ign') or '').strip()
            if not game_id:
                passport = passport_map.get(user_id)
                if passport and passport.ign:
                    game_id = passport.ign
            return bool(game_id)

        missing_user_ids = set()

        if lineup_snapshot and isinstance(lineup_snapshot, list):
            for entry in lineup_snapshot:
                user_id = entry.get('user_id')
                if not user_id:
                    continue
                slot = str(entry.get('roster_slot') or 'STARTER').upper()
                if slot not in ('STARTER', 'SUBSTITUTE'):
                    continue
                if not _has_game_id(entry, user_id):
                    missing_user_ids.add(user_id)
        else:
            for member in members:
                slot = member.roster_slot or 'STARTER'
                if member.role in ('HEAD_COACH', 'COACH'):
                    slot = 'COACH'
                elif member.role == 'MANAGER':
                    slot = member.roster_slot or 'SUBSTITUTE'
                slot = str(slot or '').upper()
                if slot not in ('STARTER', 'SUBSTITUTE'):
                    continue
                passport = passport_map.get(member.user_id)
                if not (passport and passport.ign):
                    missing_user_ids.add(member.user_id)

        if target_user_id:
            if target_user_id not in missing_user_ids:
                return JsonResponse({
                    'success': True,
                    'sent_count': 0,
                    'missing_count': 0,
                    'message': 'Player already has a Game ID.',
                })
            missing_user_ids = {target_user_id}

        if not missing_user_ids:
            return JsonResponse({
                'success': True,
                'sent_count': 0,
                'missing_count': 0,
                'message': 'No missing Game IDs found.',
            })

        settings_url = request.build_absolute_uri('/me/settings/#passports')
        hub_url = request.build_absolute_uri(
            reverse('tournaments:tournament_hub', kwargs={'slug': tournament.slug})
        )
        subject = f"Action required: Add your Game ID for {tournament.name}"
        body = (
            f"Your Game ID is missing for {tournament.name}. "
            f"Please add your Game Passport here: {settings_url}. "
            f"Then return to the Hub to confirm: {hub_url}."
        )

        try:
            from apps.tournaments.api.toc.notifications_service import TOCNotificationsService

            TOCNotificationsService.send_notification(tournament, {
                'subject': subject,
                'body': body,
                'target': list(missing_user_ids),
                'event': 'announcement',
                'url': hub_url,
                'force_email': True,
            })
        except Exception:
            logger.warning("Failed to ping missing Game IDs", exc_info=True)
            return JsonResponse({'success': False, 'error': 'notification_failed'}, status=500)

        return JsonResponse({
            'success': True,
            'sent_count': len(missing_user_ids),
            'missing_count': len(missing_user_ids),
        })


# ────────────────────────────────────────────────────────────
# Module 3: Resources Hub API
# ────────────────────────────────────────────────────────────

class HubResourcesAPIView(LoginRequiredMixin, View):
    """
    GET: Returns tournament resources — rules, social links,
    sponsors (tiered), and contact info for the Hub Resources tab.
    """

    def get(self, request, slug):
        tournament = get_object_or_404(
            Tournament.objects.select_related('game', 'lobby'),
            slug=slug,
        )
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return _json_response({'error': 'not_registered'}, status=403, cache_control='no-store')

        lock_resp = _forbidden_if_critical_locked(request, tournament, registration)
        if lock_resp:
            return lock_resp

        # ── Rules ──────────────────────────────────────
        rules = {
            'text': tournament.rules_text or '',
            'html': render_rich_text(tournament.rules_text),
            'pdf_url': tournament.rules_pdf.url if tournament.rules_pdf else '',
            'terms': tournament.terms_and_conditions or '',
        }

        # ── Social Links ──────────────────────────────
        social_links = []
        _social_fields = [
            ('discord', 'social_discord', 'Discord'),
            ('twitter', 'social_twitter', 'Twitter / X'),
            ('instagram', 'social_instagram', 'Instagram'),
            ('youtube', 'social_youtube', 'YouTube'),
            ('facebook', 'social_facebook', 'Facebook'),
            ('tiktok', 'social_tiktok', 'TikTok'),
            ('website', 'social_website', 'Website'),
            ('twitch', 'stream_twitch_url', 'Twitch'),
            ('youtube_stream', 'stream_youtube_url', 'YouTube Stream'),
        ]
        for key, field, label in _social_fields:
            url = getattr(tournament, field, '') or ''
            if url:
                social_links.append({'key': key, 'label': label, 'url': url})

        # ── Contact ────────────────────────────────────
        contact_email = getattr(tournament, 'contact_email', '') or ''
        contact_phone = getattr(tournament, 'contact_phone', '') or ''
        support_info = getattr(tournament, 'support_info', '') or ''

        # ── Sponsors (tiered) ──────────────────────────
        sponsors_qs = TournamentSponsor.objects.filter(
            tournament=tournament,
            is_active=True,
        ).order_by('tier', 'display_order', 'name')

        sponsors = []
        for s in sponsors_qs:
            sponsors.append({
                'id': s.id,
                'name': s.name,
                'tier': s.tier,
                'tier_display': s.get_tier_display(),
                'logo_url': _normalize_media_url(s.logo.url) if s.logo else '',
                'banner_url': _normalize_media_url(s.banner_image.url) if s.banner_image else '',
                'website_url': s.website_url or '',
                'description': s.description or '',
            })

        return _json_response({
            'rules': rules,
            'social_links': social_links,
            'contact_email': contact_email,
            'contact_phone': contact_phone,
            'support_info': support_info,
            'support_html': render_rich_text(support_info),
            'sponsors': sponsors,
            'support_url': f'/support/?tournament={tournament.slug}',
            'tournament_page_url': f'/tournaments/{tournament.slug}/',
            'tournament_info': {
                'platform': tournament.get_platform_display() if tournament.platform else '',
                'mode': tournament.get_mode_display() if tournament.mode else '',
                'venue_name': tournament.venue_name or '',
                'refund_policy': tournament.get_refund_policy_display() if tournament.refund_policy else '',
                'refund_policy_text': tournament.refund_policy_text or '',
                'promo_video_url': tournament.promo_video_url or '',
                'description': tournament.description or '',
            },
        }, cache_control='private, max-age=300')


# ────────────────────────────────────────────────────────────
# Module 5: Bounty Board (Prize Claims) API
# ────────────────────────────────────────────────────────────

@method_decorator(csrf_protect, name='dispatch')
class HubPrizeClaimAPIView(LoginRequiredMixin, View):
    """
    GET:  Returns the user's prize transactions + claim status for this tournament.
    POST: Creates a PrizeClaim for an unclaimed PrizeTransaction.
    """

    def get(self, request, slug):
        tournament = get_object_or_404(Tournament, slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return _json_response({'error': 'not_registered'}, status=403, cache_control='no-store')

        from apps.tournaments.services.rewards_read_model import (
            TournamentRewardsReadModel,
        )

        payload = TournamentRewardsReadModel.hub_payload(
            tournament,
            user=request.user,
            registration=registration,
        )
        payload['claim_actions_locked'] = _critical_actions_locked(
            request.user,
            tournament,
            registration,
        )
        if payload['claim_actions_locked']:
            payload['claim_lock_reason'] = _critical_lock_reason(registration, tournament)

        return _json_response(payload, cache_control='no-store')

        # ── Prize Pool Info ────────────────────────────
        # ── User's prize transactions ─────────────────
        # ── Tournament prizes overview (all placements) ──
    def post(self, request, slug):
        tournament = get_object_or_404(Tournament, slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return JsonResponse({'error': 'not_registered'}, status=403)

        lock_resp = _forbidden_if_critical_locked(request, tournament, registration)
        if lock_resp:
            return lock_resp

        try:
            body = json.loads(request.body)
            transaction_id = body.get('transaction_id')
            payout_method = str(body.get('payout_method') or 'bkash').strip().lower()
            payout_destination = str(body.get('payout_destination') or '').strip()
            claim_details = body.get('claim_details') if isinstance(body.get('claim_details'), dict) else {}
        except (json.JSONDecodeError, AttributeError):
            return JsonResponse({'error': 'Invalid JSON'}, status=400)

        if not transaction_id:
            return JsonResponse({'error': 'transaction_id is required'}, status=400)

        from apps.tournaments.services.rewards_read_model import TournamentRewardsReadModel

        # Completed tournaments may not have historic PrizeTransaction rows.
        # The read model creates the missing manual-payout intents
        # idempotently before we validate the submitted transaction id.
        TournamentRewardsReadModel.hub_payload(
            tournament,
            user=request.user,
            registration=registration,
        )

        # Validate payout method
        valid_methods = [c[0] for c in PrizeClaim.PAYOUT_METHOD_CHOICES]
        if payout_method not in valid_methods:
            return JsonResponse({
                'error': f'Invalid payout method. Must be one of: {", ".join(valid_methods)}'
            }, status=400)

        def _clean(value, limit=240):
            return str(value or '').strip()[:limit]

        payout_number = _clean(
            claim_details.get('payout_number') or body.get('payout_number'),
            80,
        )
        account_name = _clean(
            claim_details.get('account_name') or body.get('account_name'),
            120,
        )
        payout_note = _clean(
            claim_details.get('payout_note') or body.get('payout_note'),
            500,
        )
        courier = claim_details.get('courier') if isinstance(claim_details.get('courier'), dict) else {}
        courier_details = {
            'full_name': _clean(courier.get('full_name') or body.get('courier_full_name'), 120),
            'phone': _clean(courier.get('phone') or body.get('courier_phone'), 80),
            'address': _clean(courier.get('address') or body.get('courier_address'), 500),
            'district': _clean(courier.get('district') or body.get('courier_district'), 120),
            'notes': _clean(courier.get('notes') or body.get('courier_notes'), 500),
        }
        has_courier_details = any(courier_details.values())

        if payout_method in {
            PrizeClaim.PAYOUT_BKASH,
            PrizeClaim.PAYOUT_NAGAD,
            PrizeClaim.PAYOUT_ROCKET,
        } and not payout_number:
            return JsonResponse({'error': 'Payout number is required for mobile wallet claims.'}, status=400)
        if payout_method == PrizeClaim.PAYOUT_BANK and not (payout_number and account_name):
            return JsonResponse({'error': 'Bank account number and account name are required.'}, status=400)
        if payout_method == PrizeClaim.PAYOUT_OTHER and not (payout_number or account_name or payout_note or has_courier_details):
            return JsonResponse({'error': 'Enter payout or courier details before submitting.'}, status=400)

        # Verify the PrizeTransaction belongs to this user and tournament
        try:
            pt = PrizeTransaction.objects.get(
                id=transaction_id,
                tournament=tournament,
                participant=registration,
            )
        except PrizeTransaction.DoesNotExist:
            return JsonResponse({'error': 'Prize transaction not found'}, status=404)

        # Check not already claimed
        if hasattr(pt, 'claim'):
            return JsonResponse({
                'error': 'This prize has already been claimed',
                'claim_status': pt.claim.status,
            }, status=409)

        # Check transaction is in a claimable state
        if pt.status not in ('pending', 'completed'):
            return JsonResponse({
                'error': f'Prize transaction is {pt.status} and cannot be claimed'
            }, status=400)

        method_label = dict(PrizeClaim.PAYOUT_METHOD_CHOICES).get(payout_method, payout_method.title())
        visible_tail = payout_number[-4:] if payout_number else ''
        destination_summary = (
            f'{method_label} ending {visible_tail}' if visible_tail else method_label
        )[:100]
        structured_details = {
            'payout': {
                'method': payout_method,
                'method_label': method_label,
                'payout_number': payout_number,
                'account_name': account_name,
                'note': payout_note,
            },
            'courier': courier_details,
            'submitted_from': 'hub_results_achievements',
        }

        # Create claim
        claim = PrizeClaim.objects.create(
            prize_transaction=pt,
            claimed_by=request.user,
            payout_method=payout_method,
            payout_destination=payout_destination[:100] or destination_summary,
            claim_details=structured_details,
        )

        logger.info(
            "Hub prize claim submitted: user=%s tournament=%s tx=%d method=%s courier=%s",
            request.user.username, slug, transaction_id, payout_method, has_courier_details,
        )
        cache.delete(f'public_prize_overview_v1_{tournament.id}')
        cache.delete(f'public_prize_overview_v2_{tournament.id}')

        return JsonResponse({
            'success': True,
            'claim_id': claim.id,
            'status': claim.status,
            'message': 'Prize claim submitted. Organizer review and manual payout are required.',
            'claimed_at': claim.claimed_at.isoformat() if claim.claimed_at else None,
        }, status=201)


# ────────────────────────────────────────────────────────────
# Module 6: Bracket API
# ────────────────────────────────────────────────────────────

class HubBracketAPIView(LoginRequiredMixin, View):
    """
    GET: Returns bracket structure and match data for bracket visualization.

    Endpoint: /tournaments/<slug>/hub/api/bracket/

    Purpose:
        Provides the full bracket tree for the Hub bracket tab, including
        round metadata and match details (participants, scores, state).

    Authentication:
        Requires login. User must be a registered participant or tournament
        staff/organizer.

    Response Schema:
        When bracket is NOT generated:
            {"generated": false, "format": str, "format_display": str}

        When bracket IS generated:
            {
                "generated": true,
                "format": str,              # e.g. "double_elimination"
                "format_display": str,      # e.g. "Double Elimination"
                "total_rounds": int,
                "total_matches": int,
                "is_finalized": bool,
                "rounds": [
                    {
                        "round_number": int,
                        "round_name": str,   # e.g. "UB Round 1", "LB Round 3", "Grand Final"
                        "matches": [
                            {
                                "id": int,
                                "match_number": int,
                                "state": str,        # scheduled|live|completed|forfeit|...
                                "state_display": str,
                                "participant1": {"id": int|null, "name": str, "score": int, "is_winner": bool},
                                "participant2": {"id": int|null, "name": str, "score": int, "is_winner": bool},
                                "scheduled_at": str|null  # ISO 8601
                            }
                        ]
                    }
                ]
            }

    Bracket vs Group Behavior:
        If a bracket exists, rounds are returned as bracket rounds.
        If no bracket exists (group-stage/round-robin schedules), rounds are
        grouped by group + round and include per-match group metadata.

    Double Elimination:
        For double_elimination format, round_name includes prefixes
        ("UB Round 1", "LB Round 2", "Grand Final") so the frontend can
        split rounds into Upper Bracket / Lower Bracket / Grand Final sections.
    """

    def get(self, request, slug):
        tournament = get_object_or_404(Tournament.objects.select_related('game', 'lobby'), slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return _json_response({'error': 'not_registered'}, status=403, cache_control='no-store')

        lock_resp = _forbidden_if_critical_locked(request, tournament, registration)
        if lock_resp:
            return lock_resp

        if tournament.format == Tournament.BATTLE_ROYALE:
            return _json_response(_battle_royale_lobbies_payload(tournament, registration), cache_control='private, max-age=15')

        try:
            bracket = Bracket.objects.get(tournament=tournament)
        except Bracket.DoesNotExist:
            bracket = None

        groups_qs = Group.objects.filter(tournament=tournament, is_deleted=False).order_by('display_order', 'id')
        group_rows = list(groups_qs)
        has_groups = len(group_rows) > 0
        groups_drawn = False
        if has_groups:
            groups_drawn = GroupStanding.objects.filter(
                group__tournament=tournament,
                group__is_deleted=False,
                is_deleted=False,
            ).exists()
        projected_pairs = []
        if tournament.format == Tournament.GROUP_PLAYOFF and has_groups:
            projected_pairs = _build_projected_cross_match_pairs(group_rows, tournament=tournament)

        # Build rounds data from matches.
        # When a bracket exists we want matches LINKED to it, but legacy
        # generators sometimes left bracket_id NULL for SE/DE matches. To
        # stay consistent with the TOC bracket (which iterates BracketNodes
        # and falls back to coordinate lookup), include unlinked matches in
        # the same round_numbers when the format is pure-knockout.
        fmt_initial = (getattr(tournament, 'format', '') or '').lower()
        is_pure_knockout_initial = fmt_initial in ('single_elimination', 'double_elimination')
        matches_qs = Match.objects.filter(
            tournament=tournament,
            is_deleted=False,
        )
        if bracket is not None:
            if is_pure_knockout_initial:
                matches_qs = matches_qs.filter(
                    Q(bracket=bracket) | Q(bracket__isnull=True)
                )
            else:
                matches_qs = matches_qs.filter(bracket=bracket)
        else:
            # Round-robin/group-derived schedules may not have a Bracket row.
            matches_qs = matches_qs.filter(bracket__isnull=True)

        matches = list(matches_qs.order_by('round_number', 'match_number', 'id'))

        # Canonical read model for participant/score resolution — the bracket
        # tree wins over any TBA/empty Match row.
        from apps.tournaments.services.match_read_model import MatchReadModel
        _hub_bracket_read_model = MatchReadModel.for_tournament(tournament)

        if not matches:
            if has_groups and groups_drawn:
                group_status = 'drawn_waiting_matches'
                group_message = (
                    'Group draw is complete. The organizer needs to generate group-stage matches '
                    'before the bracket can be displayed.'
                )
            elif has_groups:
                group_status = 'configured_waiting_draw'
                group_message = (
                    'Group stage is configured. Bracket data will appear after the draw and '
                    'match generation steps are completed.'
                )
            else:
                group_status = 'no_group_stage'
                group_message = (
                    'The bracket will appear here once the organizer generates matchups.'
                )

            return _json_response({
                'generated': False,
                'format': tournament.format,
                'format_display': tournament.get_format_display(),
                'has_bracket_record': bracket is not None,
                'group_context': _build_group_context_payload(
                    tournament, has_groups, groups_drawn, group_status, group_message, projected_pairs,
                ),
            }, cache_control='private, max-age=15')

        participant_ids = {
            pid
            for match in matches
            for pid in (match.participant1_id, match.participant2_id)
            if pid
        }
        participant_media_map = _build_participant_media_map(tournament, participant_ids)

        from apps.tournaments.services.match_lobby_service import resolve_lobby_state as _rls_bracket
        _bracket_now = timezone.now()

        def _coerce_group_id(raw_group_id):
            if raw_group_id in (None, ''):
                return None
            try:
                return int(raw_group_id)
            except (TypeError, ValueError):
                return None

        group_name_by_id = {}
        if bracket is None and has_groups:
            group_name_by_id = {
                group.id: group.name
                for group in groups_qs.only('id', 'name')
            }

        def _extract_group_meta(match_obj):
            lobby = match_obj.lobby_info or {}
            group_id = _coerce_group_id(lobby.get('group_id'))
            group_name = str(
                lobby.get('group_label')
                or lobby.get('group_name')
                or group_name_by_id.get(group_id)
                or ''
            ).strip()
            if not group_name and group_id in group_name_by_id:
                group_name = group_name_by_id[group_id]
            return group_id, group_name

        # Canonical round-name source — same contract as TOC matches/schedule.
        from apps.tournaments.services.round_naming import knockout_round_label
        fmt = (getattr(tournament, 'format', '') or '').lower()
        is_pure_knockout = fmt in ('single_elimination', 'double_elimination')
        bracket_total_rounds = 0
        if bracket is not None:
            bracket_total_rounds = int(getattr(bracket, 'total_rounds', 0) or 0)
        if not bracket_total_rounds:
            bracket_total_rounds = max(
                (int(m.round_number or 0) for m in matches), default=0,
            )
            if is_pure_knockout:
                from apps.tournaments.services.match_classification import tournament_total_rounds
                bracket_total_rounds = tournament_total_rounds(tournament, bracket=bracket)

        rounds = {}
        group_sections = {}
        for m in matches:
            rn = m.round_number or 0
            group_id = None
            group_name = ''

            # Treat pure-knockout formats as single bracket-keyed stream
            # even if individual matches lack bracket_id linkage — keeps
            # HUB labels aligned with TOC matches/schedule for SE/DE.
            if bracket is not None or is_pure_knockout:
                round_key = f'bracket:{rn}'
                round_name = ''
                if bracket is not None and m.bracket_id:
                    try:
                        round_name = bracket.get_round_name(rn) or ''
                    except Exception:
                        round_name = ''
                if not round_name and is_pure_knockout and rn:
                    round_name = knockout_round_label(rn, bracket_total_rounds)
                if not round_name:
                    round_name = f'Round {rn}' if rn else 'Round'
            else:
                group_id, group_name = _extract_group_meta(m)
                group_key = group_id if group_id is not None else (group_name.lower() if group_name else 'ungrouped')
                round_key = f'group:{group_key}:{rn}'
                if group_name and rn:
                    round_name = f'{group_name} - Round {rn}'
                elif group_name:
                    round_name = group_name
                else:
                    round_name = f'Round {rn}' if rn else 'Round'

            if round_key not in rounds:
                rounds[round_key] = {
                    'round_number': rn,
                    'round_name': round_name,
                    'group_id': group_id,
                    'group_name': group_name or None,
                    'matches': [],
                }

            _lobby = _rls_bracket(m, now=_bracket_now)
            # Canonical view — participants, scores, winner from read model.
            _cview = _hub_bracket_read_model.by_id(m.id) or {}
            phase_value = _cview.get('stage')
            if phase_value == 'knockout':
                phase_value = 'knockout_stage'
            elif phase_value == 'group_stage':
                phase_value = 'group_stage'
            elif phase_value == 'swiss':
                phase_value = 'swiss'
            else:
                # Fallback when read model has no entry for this match.
                if is_pure_knockout:
                    phase_value = 'knockout_stage'
                elif fmt == 'round_robin':
                    phase_value = 'group_stage'
                elif fmt == 'swiss':
                    phase_value = 'swiss'
                else:
                    phase_value = 'knockout_stage' if m.bracket_id else 'group_stage'

            c_p1_id = _cview.get('participant1_id') if _cview else m.participant1_id
            c_p1_name = _cview.get('participant1_name') if _cview else (m.participant1_name or '')
            c_p2_id = _cview.get('participant2_id') if _cview else m.participant2_id
            c_p2_name = _cview.get('participant2_name') if _cview else (m.participant2_name or '')
            c_winner_id = _cview.get('winner_id') if _cview else m.winner_id
            c_p1_logo = (
                _cview.get('participant1_logo_url')
                or _cview.get('participant1_avatar_url')
                or (participant_media_map.get(c_p1_id, '') if c_p1_id else '')
            )
            c_p2_logo = (
                _cview.get('participant2_logo_url')
                or _cview.get('participant2_avatar_url')
                or (participant_media_map.get(c_p2_id, '') if c_p2_id else '')
            )
            m_lobby_info = m.lobby_info or {}
            is_third_place_match = bool(
                (_cview.get('bracket_type') if _cview else None) == BracketNode.THIRD_PLACE or
                m_lobby_info.get('third_place_match') is True or
                m_lobby_info.get('stage') in {'third_place', 'bronze'}
            )

            serialized_match = {
                'id': m.id,
                'match_number': m.match_number,
                'state': m.state,
                'state_display': m.get_state_display(),
                'result_state_label': {
                    'pending_result': 'Awaiting Result',
                    'disputed':       'Staff Review',
                    'completed':      'Completed',
                    'forfeit':        'Forfeit',
                    'cancelled':      'Cancelled',
                    'live':           'Live',
                }.get(str(m.state or ''), m.get_state_display()),
                'phase': phase_value,
                'source': _cview.get('source', 'match'),
                'bracket_node_id': _cview.get('bracket_node_id'),
                'bracket_type': _cview.get('bracket_type') if _cview else None,
                'is_third_place_match': is_third_place_match,
                'participant1': {
                    'id': c_p1_id,
                    'name': c_p1_name or 'TBD',
                    'score': m.participant1_score,
                    'is_winner': bool(c_winner_id and c_winner_id == c_p1_id),
                    'logo_url': c_p1_logo,
                },
                'participant2': {
                    'id': c_p2_id,
                    'name': c_p2_name or 'TBD',
                    'score': m.participant2_score,
                    'is_winner': bool(c_winner_id and c_winner_id == c_p2_id),
                    'logo_url': c_p2_logo,
                },
                'scheduled_at': m.scheduled_time.isoformat() if m.scheduled_time else None,
                'lobby_state': _lobby['state'],
            }

            if bracket is None:
                serialized_match.update({
                    'group_id': group_id,
                    'group_name': group_name or None,
                })

            rounds[round_key]['matches'].append(serialized_match)

            if bracket is None:
                section_key = group_id if group_id is not None else (group_name.lower() if group_name else 'ungrouped')
                section_name = group_name or (f'Group {group_id}' if group_id is not None else 'Ungrouped')
                if section_key not in group_sections:
                    group_sections[section_key] = {
                        'group_id': group_id,
                        'group_name': section_name,
                        'rounds': {},
                    }
                if rn not in group_sections[section_key]['rounds']:
                    group_sections[section_key]['rounds'][rn] = {
                        'round_number': rn,
                        'round_name': f'Round {rn}' if rn else 'Round',
                        'matches': [],
                    }
                group_sections[section_key]['rounds'][rn]['matches'].append(serialized_match)

        rounds_payload = list(rounds.values())
        if bracket is None:
            rounds_payload = sorted(
                rounds_payload,
                key=lambda r: (
                    1 if not r.get('group_name') else 0,
                    (r.get('group_name') or '').lower(),
                    r.get('round_number') or 0,
                ),
            )
        elif bracket is not None:
            # Fill placeholder TBD entries for future bracket rounds not yet
            # created in the database, so the bracket tree renders all columns.
            bs = bracket.bracket_structure or {}
            struct_rounds = bs.get('rounds', [])
            skip_byes = bool(bs.get('skip_byes_in_display'))
            po_code_maps = {
                1: bs.get('playoff_codes') or {},
                2: bs.get('r2_match_codes') or {},
                3: bs.get('r3_match_codes') or {},
                4: bs.get('r4_match_codes') or {},
            }

            node_slots = {}
            node_parent_match = {}
            slot_participant_ids = set()
            node_rows = list(BracketNode.objects.filter(bracket=bracket).select_related('parent_node').only(
                'id',
                'round_number',
                'match_number_in_round',
                'is_bye',
                'parent_node_id',
                'parent_node__match_number_in_round',
                'participant1_id',
                'participant1_name',
                'participant2_id',
                'participant2_name',
            ))
            for node in node_rows:
                slot_key = (node.round_number or 0, node.match_number_in_round or 0)
                if node.parent_node_id and node.parent_node:
                    node_parent_match[slot_key] = node.parent_node.match_number_in_round
                if skip_byes and node.is_bye:
                    continue
                node_slots[slot_key] = {
                    'participant1_id': node.participant1_id,
                    'participant1_name': node.participant1_name or '',
                    'participant2_id': node.participant2_id,
                    'participant2_name': node.participant2_name or '',
                }
                if node.participant1_id:
                    slot_participant_ids.add(node.participant1_id)
                if node.participant2_id:
                    slot_participant_ids.add(node.participant2_id)

            slot_media_map = _build_participant_media_map(tournament, slot_participant_ids)

            def _slot_participant_payload(participant_id, participant_name):
                return {
                    'id': participant_id,
                    'name': participant_name or 'TBD',
                    'score': 0,
                    'is_winner': False,
                    'logo_url': slot_media_map.get(participant_id, '') if participant_id else '',
                }

            def _merge_slot_participant(match_payload, key, participant_id, participant_name):
                participant_payload = match_payload.get(key)
                if not isinstance(participant_payload, dict):
                    participant_payload = {}
                    match_payload[key] = participant_payload

                existing_name = str(participant_payload.get('name') or '').strip()
                if participant_payload.get('id') in (None, '') and participant_id:
                    participant_payload['id'] = participant_id
                if (not existing_name or existing_name == 'TBD') and participant_name:
                    participant_payload['name'] = participant_name

                participant_payload.setdefault('score', 0)
                participant_payload.setdefault('is_winner', False)
                if participant_id and not participant_payload.get('logo_url'):
                    participant_payload['logo_url'] = slot_media_map.get(participant_id, '')

            rounds_by_number = {r['round_number']: r for r in rounds_payload}
            for sr in struct_rounds:
                try:
                    rn = int(sr.get('round_number', 0) or 0)
                except (TypeError, ValueError):
                    rn = 0
                try:
                    match_count = max(int(sr.get('matches', 0) or 0), 0)
                except (TypeError, ValueError):
                    match_count = 0

                # Canonical labeller wins for pure-knockout — overrides any
                # stale plural names persisted in bracket_structure.
                from apps.tournaments.services.match_classification import (
                    compute_round_label as _crl,
                )
                from types import SimpleNamespace as _SN
                round_name = _crl(
                    tournament,
                    _SN(round_number=rn, bracket_id=getattr(bracket, 'id', None)),
                    bracket=bracket,
                ) or sr.get('round_name') or f'Round {rn}'
                round_payload = rounds_by_number.get(rn)
                if round_payload is None:
                    round_payload = {
                        'round_number': rn,
                        'round_name': round_name,
                        'group_id': None,
                        'group_name': None,
                        'matches': [],
                    }
                    rounds_by_number[rn] = round_payload
                    rounds_payload.append(round_payload)
                elif not round_payload.get('round_name'):
                    round_payload['round_name'] = round_name

                existing_matches = {
                    m.get('match_number'): m
                    for m in round_payload.get('matches', [])
                    if m.get('match_number') is not None
                }

                round_numbers_for_round = (
                    sorted(k[1] for k in node_slots if k[0] == rn)
                    if skip_byes and any(k[0] == rn for k in node_slots)
                    else list(range(1, match_count + 1))
                )
                code_map_for_round = po_code_maps.get(rn, {})

                placeholder_matches = []
                for mi in round_numbers_for_round:
                    slot_payload = node_slots.get((rn, mi), {})
                    existing_match = existing_matches.get(mi)
                    if existing_match is not None:
                        _merge_slot_participant(
                            existing_match,
                            'participant1',
                            slot_payload.get('participant1_id'),
                            slot_payload.get('participant1_name'),
                        )
                        _merge_slot_participant(
                            existing_match,
                            'participant2',
                            slot_payload.get('participant2_id'),
                            slot_payload.get('participant2_name'),
                        )
                        if str(mi) in code_map_for_round:
                            existing_match['card_label'] = code_map_for_round[str(mi)]
                        if (rn, mi) in node_parent_match:
                            existing_match['parent_match_number'] = node_parent_match[(rn, mi)]
                        continue

                    # Before emitting a synthetic TBD placeholder, try to
                    # resolve a real Match by coordinate. Older bracket
                    # generators sometimes leave Match.bracket_id NULL but
                    # the Match still exists with the same round / match_no.
                    resolved = None
                    try:
                        from apps.tournaments.services.match_classification import (
                            resolve_match_for_node,
                        )
                        from types import SimpleNamespace as _SN
                        resolved = resolve_match_for_node(
                            _SN(
                                match=None,
                                bracket=bracket,
                                bracket_id=getattr(bracket, 'id', None),
                                round_number=rn,
                                match_number_in_round=mi,
                            ),
                            tournament=tournament,
                        )
                    except Exception:
                        resolved = None

                    if resolved is not None:
                        winner_id = getattr(resolved, 'winner_id', None)
                        p1_id = resolved.participant1_id or slot_payload.get('participant1_id')
                        p2_id = resolved.participant2_id or slot_payload.get('participant2_id')
                        p1_name = resolved.participant1_name or slot_payload.get('participant1_name', '')
                        p2_name = resolved.participant2_name or slot_payload.get('participant2_name', '')
                        placeholder_matches.append({
                            'id': resolved.id,
                            'match_number': mi,
                            'state': resolved.state,
                            'state_display': resolved.get_state_display(),
                            'phase': 'knockout_stage',
                            'participant1': {
                                'id': p1_id,
                                'name': p1_name or 'TBD',
                                'score': resolved.participant1_score,
                                'is_winner': bool(winner_id and winner_id == p1_id),
                                'logo_url': slot_media_map.get(p1_id, '') if p1_id else '',
                            },
                            'participant2': {
                                'id': p2_id,
                                'name': p2_name or 'TBD',
                                'score': resolved.participant2_score,
                                'is_winner': bool(winner_id and winner_id == p2_id),
                                'logo_url': slot_media_map.get(p2_id, '') if p2_id else '',
                            },
                            'scheduled_at': resolved.scheduled_time.isoformat() if resolved.scheduled_time else None,
                            'lobby_state': 'completed' if resolved.state in ('completed', 'forfeit') else 'upcoming_not_open',
                        })
                        continue

                    placeholder_matches.append({
                        'id': None,
                        'match_number': mi,
                        'card_label': code_map_for_round.get(str(mi), ''),
                        'parent_match_number': node_parent_match.get((rn, mi)),
                        'state': 'pending',
                        'state_display': 'TBD',
                        'participant1': _slot_participant_payload(
                            slot_payload.get('participant1_id'),
                            slot_payload.get('participant1_name'),
                        ),
                        'participant2': _slot_participant_payload(
                            slot_payload.get('participant2_id'),
                            slot_payload.get('participant2_name'),
                        ),
                        'scheduled_at': None,
                        'lobby_state': 'upcoming_not_open',
                    })

                if placeholder_matches:
                    round_payload['matches'].extend(placeholder_matches)
                round_payload['matches'].sort(key=lambda m: m.get('match_number') or 0)

            rounds_payload.sort(key=lambda r: r.get('round_number') or 0)
            if 'double' in str(bracket.format or '').lower():
                rounds_payload = _double_elimination_rounds(bracket, slot_media_map)
        if bracket is None and is_pure_knockout and rounds_payload:
            # Rounds that follow the persisted ones: structure only, every slot "TBD" (no invented opponents).
            _tbd = lambda: {'id': None, 'name': 'TBD', 'score': 0, 'is_winner': False, 'logo_url': ''}
            _last = max(rounds_payload, key=lambda r: r.get('round_number') or 0)
            _count = len(_last['matches'])
            for _rn in range((_last.get('round_number') or 0) + 1, bracket_total_rounds + 1):
                _count = max(1, (_count + 1) // 2)
                rounds_payload.append({
                    'round_number': _rn,
                    'round_name': knockout_round_label(_rn, bracket_total_rounds),
                    'group_id': None, 'group_name': None,
                    'matches': [{
                        'id': None, 'match_number': i, 'state': 'pending', 'state_display': 'TBD', 'placeholder': True,
                        'participant1': _tbd(), 'participant2': _tbd(), 'scheduled_at': None, 'lobby_state': 'upcoming_not_open',
                    } for i in range(1, _count + 1)],
                })

        group_stage_payload = None
        group_context_payload = None
        if bracket is None:
            groups_payload = []
            for section in sorted(
                group_sections.values(),
                key=lambda g: (1 if not g.get('group_name') else 0, (g.get('group_name') or '').lower()),
            ):
                rounds_list = [
                    section['rounds'][round_number]
                    for round_number in sorted(section['rounds'].keys())
                ]
                groups_payload.append({
                    'group_id': section['group_id'],
                    'group_name': section['group_name'],
                    'rounds': rounds_list,
                })
            group_stage_payload = {
                'has_groups': has_groups,
                'groups': groups_payload,
            }

            terminal_states = {
                Match.COMPLETED,
                Match.FORFEIT,
                Match.CANCELLED,
            }
            legacy_no_show = getattr(Match, 'NO_SHOW', None)
            if legacy_no_show:
                terminal_states.add(legacy_no_show)

            all_group_matches_complete = bool(matches) and all(m.state in terminal_states for m in matches)
            if has_groups and tournament.format == Tournament.GROUP_PLAYOFF:
                group_context_payload = _build_group_context_payload(
                    tournament,
                    has_groups,
                    groups_drawn,
                    'group_stage_complete' if all_group_matches_complete else 'group_stage_active',
                    (
                        'Group stage complete. Playoff bracket generation is ready.'
                        if all_group_matches_complete
                        else 'Group stage is active. Playoff bracket slots are projected from current group ordering.'
                    ),
                    projected_pairs,
                )

        response_payload = {
            'generated': True,
            'generated_mode': 'bracket' if (bracket is not None or is_pure_knockout) else 'group_stage',
            'format': bracket.format if bracket is not None else tournament.format,
            'format_display': bracket.get_format_display() if bracket is not None else tournament.get_format_display(),
            'total_rounds': bracket.total_rounds if bracket is not None else len(rounds),
            'total_matches': bracket.total_matches if bracket is not None else len(matches),
            'is_finalized': bracket.is_finalized if bracket is not None else False,
            'rounds': rounds_payload,
            'my_participant_id': _resolve_hub_participant_id(tournament, registration, request.user),
        }
        if group_stage_payload is not None:
            response_payload['group_stage'] = group_stage_payload
        if group_context_payload is not None:
            response_payload['group_context'] = group_context_payload
        if bracket is not None:
            from apps.tournaments.services import bracket_view_model
            from apps.tournaments.templatetags.tournament_filters import configured_placement_rewards
            try:
                vm = bracket_view_model.build(tournament, viewer_ids=_resolve_hub_participant_ids(tournament, registration, request.user),
                                              prize=configured_placement_rewards(tournament))
            except Exception:  # the older renderer still draws the bracket from rounds
                logger.exception('Bracket view model failed for tournament %s', tournament.id)
                vm = None
            if vm:
                response_payload['view_model'] = vm

        return _json_response(response_payload, cache_control='private, max-age=15')


# ────────────────────────────────────────────────────────────
# Module 7: Standings API
# ────────────────────────────────────────────────────────────

class HubStandingsAPIView(LoginRequiredMixin, View):
    """
    GET: Returns tournament standings for the Hub standings tab.

    Endpoint: /tournaments/<slug>/hub/api/standings/

    Purpose:
        Provides either group-stage standings (if groups exist) or
        bracket-derived aggregate standings (W/L/map diff/round diff)
        computed from completed match results.

    Authentication:
        Requires login. User must be a registered participant or tournament
        staff/organizer.

    Response Schema:
        When no standings exist:
            {"has_standings": false, "groups": []}

        Group-stage standings:
            {
                "has_standings": true,
                "standings_type": "groups",
                "groups": [
                    {
                        "name": str,
                        "standings": [
                            {
                                "rank": int,
                                "name": str,
                                "is_you": bool,
                                "matches_played": int,
                                "won": int, "drawn": int, "lost": int,
                                "points": str,
                                "goal_difference": int,
                                "rounds_won": int, "rounds_lost": int
                            }
                        ]
                    }
                ]
            }

        Bracket-derived standings:
            {
                "has_standings": true,
                "standings_type": "bracket",
                "rows": [
                    {
                        "rank": int,
                        "participant_id": int,
                        "name": str,
                        "is_you": bool,
                        "wins": int, "losses": int,
                        "points": int,
                        "map_diff": int, "map_wins": int, "map_losses": int,
                        "round_diff": int, "round_wins": int, "round_losses": int
                    }
                ]
            }

    Bracket vs Group Behavior:
        - If Group objects exist for the tournament, returns group standings
          with per-group data from GroupStanding model.
        - If no groups exist, falls back to aggregating W/L/map/round stats
          from all completed bracket matches. Sorted by wins desc, then
          map_diff desc, then round_diff desc.
    """

    def get(self, request, slug):
        tournament = get_object_or_404(Tournament.objects.select_related('game', 'lobby'), slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return _json_response({'error': 'not_registered'}, status=403, cache_control='no-store')

        lock_resp = _forbidden_if_critical_locked(request, tournament, registration)
        if lock_resp:
            return lock_resp

        is_team = tournament.participation_type == 'team'
        groups = Group.objects.filter(
            tournament=tournament,
            is_deleted=False,
        ).order_by('display_order', 'name')

        if groups.exists():
            from apps.tournaments.services.play_in_stage_service import (
                get_play_in_config,
                is_play_in_enabled,
                is_play_in_group,
            )
            play_in_active = is_play_in_enabled(tournament)
            play_in_cfg = get_play_in_config(tournament)

            groups_data = []
            for group in groups:
                g_is_play_in = is_play_in_group(group)
                standings = GroupStanding.objects.filter(
                    group=group,
                    is_deleted=False,
                ).select_related('user', 'user__profile').order_by('rank', 'id')

                team_meta_map = {}
                if is_team:
                    team_ids = [s.team_id for s in standings if s.team_id]
                    if team_ids:
                        from apps.organizations.models import Team
                        for team in Team.objects.filter(id__in=team_ids).only('id', 'name', 'logo'):
                            logo_url = ''
                            try:
                                if hasattr(team, 'logo') and team.logo:
                                    logo_url = _normalize_media_url(team.logo.url)
                            except Exception:
                                logo_url = ''
                            team_meta_map[team.id] = {
                                'name': team.name,
                                'logo_url': logo_url,
                            }

                seen_participants = set()

                rows = []
                for s in standings:
                    participant_key = (
                        ('team', s.team_id) if s.team_id
                        else ('user', s.user_id)
                    )
                    if participant_key[1] is None or participant_key in seen_participants:
                        continue
                    seen_participants.add(participant_key)

                    name = ''
                    is_you = False
                    logo_url = ''
                    if is_team and s.team_id:
                        team_meta = team_meta_map.get(s.team_id, {})
                        name = team_meta.get('name', f'Team #{s.team_id}')
                        logo_url = team_meta.get('logo_url', '')
                        is_you = registration and s.team_id == registration.team_id
                    elif s.user_id:
                        profile = getattr(s.user, 'profile', None)
                        name = (getattr(profile, 'display_name', '') or s.user.get_full_name() or s.user.username) if s.user else f'User #{s.user_id}'
                        logo_url = _normalize_media_url(profile.get_avatar_url()) if profile else ''
                        is_you = s.user_id == request.user.id

                    # Compute recent form (last 5 match results within THIS group only)
                    pid = s.team_id if is_team and s.team_id else s.user_id
                    form = []
                    if pid:
                        recent = (
                            Match.objects.filter(
                                tournament=tournament,
                                bracket__isnull=True,
                                state='completed',
                                is_deleted=False,
                            )
                            .filter(
                                models.Q(lobby_info__group_id=group.id) | models.Q(lobby_info__group_id=str(group.id))
                            )
                            .filter(
                                models.Q(participant1_id=pid) | models.Q(participant2_id=pid)
                            )
                            .order_by('-completed_at')[:5]
                        )
                        for rm in recent:
                            if rm.winner_id == pid:
                                form.append('W')
                            elif rm.winner_id is None:
                                form.append('D')
                            else:
                                form.append('L')

                    # Format points: show integer if whole number
                    pts_val = s.points or 0
                    pts_str = str(int(pts_val)) if float(pts_val) == int(float(pts_val)) else str(pts_val)

                    from apps.tournaments.services.round_naming import is_playoff_cross_group_mode
                    _po_cg = is_playoff_cross_group_mode(tournament) and not g_is_play_in
                    if s.is_advancing:
                        if g_is_play_in:
                            q_zone = 'qualified'
                        elif _po_cg:
                            q_zone = 'direct_qf' if s.rank == 1 else 'playoff_round'
                        else:
                            q_zone = 'direct_knockout'
                    elif s.is_eliminated:
                        q_zone = 'eliminated'
                    elif (
                        play_in_active
                        and not g_is_play_in
                        and s.rank == play_in_cfg['source_rank']
                        and s.matches_played > 0
                    ):
                        q_zone = 'second_chance'
                    else:
                        q_zone = 'active'

                    rows.append({
                        'rank': s.rank,
                        'name': name,
                        'logo_url': logo_url,
                        'is_you': is_you,
                        'is_advancing': s.is_advancing,
                        'is_eliminated': s.is_eliminated,
                        'qualification_zone': q_zone,
                        'tie_pending': any(
                            pid in tie['participants']
                            for tie in (group.config or {}).get('unresolved_ties', [])
                        ),
                        'matches_played': s.matches_played,
                        'won': s.matches_won,
                        'drawn': s.matches_drawn,
                        'lost': s.matches_lost,
                        'points': pts_str,
                        'goal_difference': s.goal_difference,
                        'rounds_won': s.rounds_won,
                        'rounds_lost': s.rounds_lost,
                        'form': form,
                    })

                # GroupStageService persists the competition order after each result.
                # Before play begins retain draw order and leave ranks provisional.

                groups_data.append({
                    'name': group.name,
                    'stage_role': 'play_in' if g_is_play_in else 'primary',
                    'advancement_count': group.advancement_count,
                    'play_in_source_rank': play_in_cfg['source_rank'] if (play_in_active and not g_is_play_in) else None,
                    'standings': rows,
                })

            effective_status = getattr(tournament, 'get_effective_status', lambda: tournament.status)()
            current_stage = getattr(tournament, 'get_current_stage', lambda: None)()

            from apps.tournaments.services.round_naming import is_playoff_cross_group_mode
            playoff_cg_active = is_playoff_cross_group_mode(tournament)
            return _json_response({
                'has_standings': True,
                'standings_type': 'groups',
                'groups': groups_data,
                'playoff_cross_group': playoff_cg_active,
                'play_in_enabled': play_in_active,
                'play_in_name': play_in_cfg['name'] if play_in_active else '',
                'advancing_per_group': next((g.advancement_count for g in groups if not is_play_in_group(g)), None),
                'current_stage': current_stage,
                'effective_status': effective_status,
                'stage_label': (
                    f"{play_in_cfg['name']} & Group Stage Standings"
                    if play_in_active
                    else 'Group Stage Standings'
                ),
            }, cache_control='private, max-age=15')

        # ── Fallback: derive standings from bracket match results ──
        matches = Match.objects.filter(
            tournament=tournament,
            is_deleted=False,
            state__in=['completed', 'forfeit'],
        )
        if not matches.exists():
            return _json_response({'has_standings': False, 'groups': []}, cache_control='private, max-age=15')

        # Aggregate W/L per participant
        from collections import defaultdict
        stats = defaultdict(lambda: {
            'wins': 0, 'draws': 0, 'losses': 0, 'map_wins': 0, 'map_losses': 0,
            'round_wins': 0, 'round_losses': 0, 'name': 'TBD',
        })

        for m in matches:
            for pid, opp_pid, own_score, opp_score, pname in [
                (m.participant1_id, m.participant2_id, m.participant1_score, m.participant2_score, m.participant1_name),
                (m.participant2_id, m.participant1_id, m.participant2_score, m.participant1_score, m.participant2_name),
            ]:
                if not pid:
                    continue
                entry = stats[pid]
                if pname:
                    entry['name'] = pname
                if m.winner_id == pid:
                    entry['wins'] += 1
                elif m.winner_id is None:
                    entry['draws'] += 1
                else:
                    entry['losses'] += 1
                entry['map_wins'] += own_score or 0
                entry['map_losses'] += opp_score or 0

                # Extract round diff from game_scores JSON
                raw_gs = getattr(m, 'game_scores', None)
                if isinstance(raw_gs, str):
                    try:
                        raw_gs = json.loads(raw_gs)
                    except (ValueError, TypeError):
                        raw_gs = []
                if isinstance(raw_gs, dict) and 'maps' in raw_gs:
                    raw_gs = raw_gs.get('maps', [])
                if not isinstance(raw_gs, list):
                    raw_gs = []
                for g in raw_gs:
                    is_p1 = (pid == m.participant1_id)
                    r1, r2 = g.get('team1_rounds', g.get('p1', 0)), g.get('team2_rounds', g.get('p2', 0))
                    rw, rl = (r1, r2) if is_p1 else (r2, r1)
                    entry['round_wins'] += rw or 0
                    entry['round_losses'] += rl or 0

        participant_id = None
        if registration:
            participant_id = registration.team_id if is_team else request.user.id
        participant_media_map = _build_participant_media_map(tournament, stats.keys())

        rows = []
        for pid, s in stats.items():
            rows.append({
                'participant_id': pid,
                'name': s['name'],
                'logo_url': participant_media_map.get(pid, ''),
                'is_you': pid == participant_id if participant_id else False,
                'wins': s['wins'],
                'draws': s['draws'],
                'losses': s['losses'],
                'points': (s['wins'] * 3) + s['draws'],
                'map_diff': s['map_wins'] - s['map_losses'],
                'round_diff': s['round_wins'] - s['round_losses'],
                'map_wins': s['map_wins'],
                'map_losses': s['map_losses'],
                'round_wins': s['round_wins'],
                'round_losses': s['round_losses'],
            })

        from apps.tournaments.services.swiss_service import SwissService
        swiss = SwissService.table(tournament)
        for r in rows:
            place = swiss.get(r['participant_id'])
            if place:  # a round of rest counts as a win, and a win is one point
                r.update(wins=place['wins'], losses=place['losses'], points=place['wins'])
        rows.sort(key=lambda r: (swiss.get(r['participant_id'], {}).get('rank', 0), -r['points'], -r['wins'], -r['map_diff'], -r['round_diff']))
        for i, r in enumerate(rows, 1):
            r['rank'] = i

        return _json_response({
            'has_standings': True,
            'standings_type': 'bracket',
            'rows': rows,
            # Only a finished tournament has a champion; before that the table is results so far.
            'is_final': getattr(tournament, 'status', '') == Tournament.COMPLETED,
        }, cache_control='private, max-age=15')


# ────────────────────────────────────────────────────────────
# Module 8: Matches API
# ────────────────────────────────────────────────────────────

def _apply_hub_fixture_identity(tournament, rows):
    """Display names (not usernames) and bracket codes (P3, QF1) on Hub fixture rows."""
    pids = {r.get(k) for r in rows for k in ('p1_id', 'p2_id') if r.get(k)}
    try:
        from apps.tournaments.services.bracket_view_model import match_codes
        from apps.tournaments.services.participant_identity import ParticipantIdentityService
        idents = ParticipantIdentityService.for_match_participants(tournament, pids) if pids else {}
        codes = match_codes(tournament) if tournament.format != Tournament.BATTLE_ROYALE else {}
    except Exception:
        logger.exception("hub fixture identity failed for tournament %s", tournament.pk)
        return
    for r in rows:
        r['match_code'] = codes.get(r.get('id'), '')
        for side in ('p1', 'p2'):
            name = (idents.get(r.get(f'{side}_id')) or {}).get('name')
            if not name:
                continue
            old = r.get(f'{side}_name')
            for key in ('winner_name', 'opponent_name'):
                if old and r.get(key) == old:
                    r[key] = name
            r[f'{side}_name'] = name


def _planned_knockout_rows(tournament):
    """Bracket slots without a match yet (it is created once both feeders finish), as fixture rows."""
    try:
        from apps.tournaments.services import bracket_view_model
        vm = bracket_view_model.build(tournament)
    except Exception:
        logger.exception("planned knockout rows failed for tournament %s", tournament.pk)
        return []
    if not vm:
        return []
    items = [(r['name'], i) for r in vm['rounds'] for i in r['items']]
    if vm.get('third'):
        items.append(('Third place', vm['third']))
    rows = []
    for round_name, it in items:
        if it.get('kind') != 'match' or it.get('mid'):
            continue
        a, b = it.get('a') or {}, it.get('b') or {}
        rows.append({
            'id': f"plan-{it['id']}", 'is_planned': True, 'match_code': it.get('code') or '',
            'round_name': round_name, 'match_number': None, 'state': 'scheduled', 'state_display': 'Planned',
            'phase': 'knockout_stage', 'stage': 'knockout', 'is_knockout': True, 'group_name': '',
            'p1_id': a.get('id'), 'p2_id': b.get('id'),
            'p1_name': a.get('name') or a.get('tbd') or 'TBD', 'p2_name': b.get('name') or b.get('tbd') or 'TBD',
            'p1_logo_url': a.get('img') or '', 'p2_logo_url': b.get('img') or '',
            'opponent_name': b.get('name') or b.get('tbd') or 'TBD',
            'p1_score': None, 'p2_score': None, 'winner_side': None, 'is_my_match': False,
            'scheduled_at': it.get('at'), 'best_of': int(str(it.get('bo') or 'BO1')[2:] or 1),
            'lobby_info': {}, 'game_scores': [],
        })
    return rows


class HubMatchesAPIView(LoginRequiredMixin, View):
    """
    GET: Returns matches relevant to the current user/team.

    Endpoint: /tournaments/<slug>/hub/api/matches/

    Purpose:
        Provides the user's active matches (check-in, ready, live,
        pending_result) and completed match history with per-map
        game_scores for the Hub matches tab.

    Authentication:
        Requires login. User must be a registered participant or tournament
        staff/organizer. Staff/organizers see ALL matches.

    Response Schema:
        {
            "active_matches": [
                {
                    "id": int,
                    "round_number": int,
                    "round_name": str,
                    "match_number": int,
                    "state": str,
                    "state_display": str,
                    "p1_name": str, "p2_name": str,
                    "opponent_name": str,
                    "your_score": int, "opponent_score": int,
                    "p1_score": int, "p2_score": int,
                    "is_winner": bool|null,
                    "is_staff_view": bool,
                    "lobby_info": dict,
                    "scheduled_at": str|null,
                    "game_scores": [{"map_name": str, "p1_score": int, "p2_score": int, "winner_side": str|null}],
                    "best_of": int
                }
            ],
            "match_history": [...],  # same schema, completed/forfeit matches
            "total": int
        }

    game_scores Format:
        The backend normalizes game_scores to a flat list of dicts.
        - Array format:  [{game, p1, p2, winner_slot}]  → passed through
        - Dict-with-maps: {maps: [{map_name, team1_rounds, team2_rounds}], best_of}
          → normalized to [{map_name, p1_score, p2_score, winner_side}]

    Bracket vs Group Behavior:
        This view returns matches regardless of bracket/group format.
        Round names are resolved from the Bracket model if available.
    """

    def get(self, request, slug):
        tournament = get_object_or_404(Tournament.objects.select_related('game', 'lobby'), slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return _json_response({'error': 'not_registered'}, status=403, cache_control='no-store')

        lock_resp = _forbidden_if_critical_locked(request, tournament, registration)
        if lock_resp:
            return lock_resp

        is_team = tournament.participation_type == 'team'
        view_mode = _resolve_hub_view_mode(request, tournament, registration)
        is_staff_view = view_mode['is_staff_view']
        requested_scope = (request.GET.get('scope') or '').strip().lower()
        include_all_matches = requested_scope == 'all'
        show_full_matchup = is_staff_view or include_all_matches
        my_ids = _resolve_hub_participant_ids(tournament, registration, request.user)
        participant_id = _resolve_hub_participant_id(tournament, registration, request.user)

        if tournament.format == Tournament.BATTLE_ROYALE:
            # Every squad plays every lobby session: these are placement lobbies, not two-sided matches.
            lobbies = _battle_royale_lobbies_payload(tournament, registration)['lobbies']
            codes = {m.id: ((m.lobby_info or {}).get('lobby_code') or '') for m in Match.objects.filter(
                id__in=[l['id'] for l in lobbies])} if registration else {}
            for lobby in lobbies:
                lobby['room_code'] = codes.get(lobby['id'], '')
                lobby['my_result'] = next((r for r in lobby['results'] if r['is_mine']), None)
                lobby['room_url'] = reverse('tournaments:match_room', kwargs={'slug': tournament.slug, 'match_id': lobby['id']}) if registration or is_staff_view else ''
            return _json_response({
                'active_matches': [], 'match_history': [], 'br_lobbies': lobbies, 'total': len(lobbies),
                'tournament_format': tournament.format,
                'effective_status': tournament.get_effective_status() if hasattr(tournament, 'get_effective_status') else tournament.status,
            }, cache_control='private, max-age=10')

        # Canonical read model — one source of truth for stage/round_label.
        from apps.tournaments.services.match_read_model import MatchReadModel
        _hub_matches_read_model = MatchReadModel.for_tournament(tournament)

        # Get user's matches (staff/organizers see ALL matches)
        user_matches = Match.objects.filter(
            tournament=tournament,
            is_deleted=False,
        )
        if not is_staff_view and not include_all_matches:
            user_matches = user_matches.filter(
                models.Q(participant1_id__in=my_ids) | models.Q(participant2_id__in=my_ids)
            )
        user_matches = list(user_matches.order_by('round_number', 'match_number'))

        participant_ids = {
            pid
            for match in user_matches
            for pid in (match.participant1_id, match.participant2_id)
            if pid
        }
        participant_media_map = _build_participant_media_map(tournament, participant_ids)

        # Pre-fetch bracket once for round name lookups (avoid N+1)
        bracket = None
        try:
            bracket = Bracket.objects.get(tournament=tournament)
        except Bracket.DoesNotExist:
            pass

        reschedule_policy = _participant_reschedule_policy(tournament)
        reschedule_enabled = bool(reschedule_policy['allow_participant_rescheduling'])
        reschedule_disabled_reason = None if reschedule_enabled else 'participant_rescheduling_disabled'
        reschedule_deadline_minutes = reschedule_policy['deadline_minutes_before']
        now = timezone.now()

        from apps.tournaments.services.match_lobby_service import resolve_lobby_state, serialize_lobby_state

        pending_requests_by_match = {}
        if user_matches and reschedule_enabled:
            pending_requests = RescheduleRequest.objects.filter(
                match_id__in=[m.id for m in user_matches],
                status=RescheduleRequest.PENDING,
            ).order_by('match_id', '-created_at')
            for req in pending_requests:
                if req.match_id not in pending_requests_by_match:
                    pending_requests_by_match[req.match_id] = req

        active = []
        history = []

        # Bulk presence lookup for active matches
        active_match_ids = [
            m.id for m in user_matches
            if m.state not in (Match.COMPLETED, Match.FORFEIT, Match.CANCELLED, Match.DISPUTED)
        ]
        presence_map = _bulk_match_presence(active_match_ids)

        # Each side's result report per match decides "report", "wait for the opponent" and "confirm" for the viewer.
        from apps.tournaments.models.result_submission import MatchResultSubmission
        submissions_by_match = {}
        for sub in MatchResultSubmission.objects.filter(match_id__in=[m.id for m in user_matches]).order_by('submitted_at'):
            submissions_by_match.setdefault(sub.match_id, []).append(sub)

        # Pre-hydrate lobby_info for all matches to avoid per-match saves
        matches_needing_save = []
        lobby_info_cache = {}
        for m in user_matches:
            lobby_info, changed = hydrate_match_lobby_info(
                m, create_if_missing=True, reset_reminder_marks=False,
            )
            lobby_info_cache[m.id] = lobby_info
            if changed:
                m.lobby_info = lobby_info
                matches_needing_save.append(m)
        if matches_needing_save:
            Match.objects.bulk_update(matches_needing_save, ['lobby_info'], batch_size=50)

        # Card signals: group label, a watchable stream (Streams tab or Match Center override), published highlights.
        from apps.tournaments.models import Group, MatchCenterConfig
        from apps.tournaments.models.match_operations import MatchMedia
        listed_ids = [m.id for m in user_matches]
        group_name_by_id = dict(Group.objects.filter(tournament=tournament, is_deleted=False).values_list('id', 'name'))
        highlight_ids = set(
            MatchMedia.objects.filter(match_id__in=listed_ids, is_evidence=False)
            .exclude(media_type=MatchMedia.SCREENSHOT).values_list('match_id', flat=True)
        ) if listed_ids else set()
        mc_config = MatchCenterConfig.objects.filter(tournament=tournament).only('match_overrides').first()
        mc_overrides = mc_config.match_overrides if mc_config and isinstance(mc_config.match_overrides, dict) else {}
        stream_override_ids = {
            int(key) for key, value in mc_overrides.items()
            if str(key).isdigit() and isinstance(value, dict) and str(value.get('stream_url') or '').strip()
        }

        def _group_label(match_obj):
            info = lobby_info_cache.get(match_obj.id) or {}
            label = str(info.get('group_label') or info.get('group_name') or '').strip()
            if not label and str(info.get('group_id') or '').isdigit():
                label = group_name_by_id.get(int(info['group_id']), '')
            return label

        for m in user_matches:
            is_my_match = bool(my_ids and (m.participant1_id in my_ids or m.participant2_id in my_ids))
            my_side = None
            if my_ids:
                if m.participant1_id in my_ids:
                    my_side = 1
                elif m.participant2_id in my_ids:
                    my_side = 2

            inferred_winner_id = m.winner_id
            if not inferred_winner_id and m.state in (Match.COMPLETED, Match.FORFEIT):
                p1_score = m.participant1_score
                p2_score = m.participant2_score
                if p1_score is not None and p2_score is not None and p1_score != p2_score:
                    inferred_winner_id = m.participant1_id if p1_score > p2_score else m.participant2_id

            if is_staff_view:
                # Staff/organizer sees both sides — no "your" vs "opponent"
                is_p1 = True  # default perspective: p1 on left
                opponent_name = m.participant2_name
                your_score = m.participant1_score
                opponent_score = m.participant2_score
                is_winner = None
            elif include_all_matches and not is_my_match:
                is_p1 = False
                opponent_name = m.participant2_name or m.participant1_name
                your_score = None
                opponent_score = None
                is_winner = None
            else:
                is_p1 = m.participant1_id in my_ids
                opponent_name = m.participant2_name if is_p1 else m.participant1_name
                your_score = m.participant1_score if is_p1 else m.participant2_score
                opponent_score = m.participant2_score if is_p1 else m.participant1_score
                is_winner = (inferred_winner_id in my_ids) if inferred_winner_id else None

            # Canonical read model — bracket-node-aware stage + label.
            # Built once outside the per-match loop (see `_hub_matches_read_model`).
            _canonical_view = _hub_matches_read_model.by_id(m.id) if _hub_matches_read_model else None
            stage_value = (_canonical_view or {}).get('stage')
            if not stage_value:
                from apps.tournaments.services.match_classification import classify_stage as _classify_stage
                stage_value = _classify_stage(tournament, m)
            is_knockout_match = stage_value == 'knockout'
            round_name = (_canonical_view or {}).get('round_label') or ''
            if not round_name:
                if is_knockout_match:
                    from apps.tournaments.services.match_classification import compute_round_label as _compute_round_label
                    round_name = _compute_round_label(
                        tournament, m, bracket=bracket,
                    ) or f'Round {m.round_number}'
                elif stage_value == 'swiss':
                    round_name = f'Round {m.round_number}'
                else:
                    round_name = 'Group Stage'

            winner_name = getattr(m, 'winner_name', None)
            if not winner_name and inferred_winner_id:
                if inferred_winner_id == m.participant1_id:
                    winner_name = m.participant1_name
                elif inferred_winner_id == m.participant2_id:
                    winner_name = m.participant2_name
            winner_side = None
            if inferred_winner_id == m.participant1_id:
                winner_side = 1
            elif inferred_winner_id == m.participant2_id:
                winner_side = 2
            if not inferred_winner_id and winner_name:
                if winner_name == m.participant1_name:
                    winner_side = 1
                elif winner_name == m.participant2_name:
                    winner_side = 2

            winner_logo_url = ''
            if inferred_winner_id:
                winner_logo_url = participant_media_map.get(inferred_winner_id, '')
            elif winner_side == 1:
                winner_logo_url = participant_media_map.get(m.participant1_id, '')
            elif winner_side == 2:
                winner_logo_url = participant_media_map.get(m.participant2_id, '')

            # Normalize game_scores for JS consumption
            raw_gs = getattr(m, 'game_scores', None)
            if isinstance(raw_gs, str):
                try:
                    raw_gs = json.loads(raw_gs)
                except (json.JSONDecodeError, TypeError):
                    raw_gs = []
            # The match row is the source of truth; a hard-coded 3 labelled every BO1 fixture "Best of 3".
            best_of = int(getattr(m, 'best_of', 0) or 1)
            if isinstance(raw_gs, dict) and 'maps' in raw_gs:
                best_of = int(raw_gs.get('best_of') or best_of)
                raw_gs = [
                    {
                        'map_name': mp.get('map_name', ''),
                        'p1_score': mp.get('team1_rounds', 0),
                        'p2_score': mp.get('team2_rounds', 0),
                        'winner_side': mp.get('winner_side', None),
                    }
                    for mp in raw_gs.get('maps', [])
                ]
            if not isinstance(raw_gs, list):
                raw_gs = []

            lobby_info = lobby_info_cache.get(m.id, {})
            pending_request = pending_requests_by_match.get(m.id)
            deadline_at = (
                (m.scheduled_time - timedelta(minutes=reschedule_deadline_minutes))
                if m.scheduled_time else None
            )

            # ── Canonical lobby state (single source of truth) ─────
            # Temporarily attach lobby_info for resolve_lobby_state to inspect
            _orig_lobby = getattr(m, 'lobby_info', None)
            m.lobby_info = lobby_info
            lobby = resolve_lobby_state(m, now=now)
            m.lobby_info = _orig_lobby
            lobby_serialized = serialize_lobby_state(lobby)

            lobby_window_open = lobby['is_open']
            lobby_window_opens_at_dt = lobby['opens_at']
            lobby_closes_at_dt = lobby['closes_at']
            lobby_window_starts_in_seconds = (
                int((lobby_window_opens_at_dt - now).total_seconds())
                if lobby_window_opens_at_dt else None
            )

            # Presence: who is online in this match room?
            online_user_ids = presence_map.get(m.id, set())
            p1_online = bool(m.participant1_id and m.participant1_id in online_user_ids)
            p2_online = bool(m.participant2_id and m.participant2_id in online_user_ids)

            schedule_state_mutable = m.state in (Match.SCHEDULED, Match.CHECK_IN, Match.READY)
            within_deadline = bool(deadline_at and now <= deadline_at)
            can_propose = bool(
                reschedule_enabled
                and not is_staff_view
                and is_my_match
                and my_side in (1, 2)
                and schedule_state_mutable
                and m.scheduled_time
                and within_deadline
                and not pending_request
            )
            can_respond = bool(
                reschedule_enabled
                and not is_staff_view
                and is_my_match
                and my_side in (1, 2)
                and pending_request
                and pending_request.proposer_side in (1, 2)
                and int(pending_request.proposer_side) != int(my_side)
                and schedule_state_mutable
            )
            match_room_url = reverse('tournaments:match_room', kwargs={'slug': tournament.slug, 'match_id': m.id})
            match_detail_url = reverse('tournaments:match_detail', kwargs={'slug': tournament.slug, 'match_id': m.id})

            # Canonical participant slots — node-first via MatchReadModel.
            if _canonical_view:
                canon_p1_id = _canonical_view.get('participant1_id')
                canon_p2_id = _canonical_view.get('participant2_id')
                canon_p1_name = _canonical_view.get('participant1_name') or ''
                canon_p2_name = _canonical_view.get('participant2_name') or ''
                canon_round_number = _canonical_view.get('round_number') or m.round_number
            else:
                canon_p1_id = m.participant1_id
                canon_p2_id = m.participant2_id
                canon_p1_name = m.participant1_name or ''
                canon_p2_name = m.participant2_name or ''
                canon_round_number = m.round_number

            match_data = {
                'id': m.id,
                'round_number': canon_round_number,
                'round_name': round_name,
                'match_number': m.match_number,
                'state': m.state,
                'state_display': m.get_state_display(),
                'result_state_label': {
                    'pending_result': 'Awaiting Result',
                    'disputed':       'Staff Review',
                    'completed':      'Completed',
                    'forfeit':        'Forfeit',
                    'cancelled':      'Cancelled',
                    'live':           'Live',
                }.get(str(m.state or ''), m.get_state_display()),
                'phase': 'group_stage' if not is_knockout_match else 'knockout_stage',
                'stage': 'knockout' if is_knockout_match else 'group',
                'is_knockout': is_knockout_match,
                'group_name': '' if is_knockout_match else _group_label(m),
                'has_stream': bool((m.stream_url or '').strip()) or m.id in stream_override_ids,
                'has_highlights': m.id in highlight_ids,
                'card_url': reverse('tournaments:match_center_card', kwargs={'slug': tournament.slug, 'match_id': m.id}),
                'p1_id': canon_p1_id,
                'p2_id': canon_p2_id,
                'p1_name': canon_p1_name or 'TBD',
                'p2_name': canon_p2_name or 'TBD',
                'opponent_name': opponent_name or 'TBD',
                'your_score': your_score,
                'opponent_score': opponent_score,
                'p1_score': m.participant1_score,
                'p2_score': m.participant2_score,
                'shootout': shootout_score(lobby_info),
                'is_winner': is_winner,
                'winner_id': inferred_winner_id,
                'winner_side': winner_side,
                'winner_name': winner_name,
                'winner_logo_url': winner_logo_url,
                'is_staff_view': show_full_matchup,
                'is_my_match': is_my_match,
                'lobby_info': public_lobby_info(lobby_info),
                'match_room_url': match_room_url if (is_my_match or is_staff_view) else '',
                'match_url': match_detail_url,
                'scheduled_at': m.scheduled_time.isoformat() if m.scheduled_time else None,
                'lobby_window_opens_at': lobby_window_opens_at_dt.isoformat() if lobby_window_opens_at_dt else None,
                'lobby_window_open': bool(lobby_window_open),
                'lobby_window_minutes_before': lobby['minutes_before'],
                'lobby_window_starts_in_seconds': lobby_window_starts_in_seconds,
                'lobby_closes_at': lobby_closes_at_dt.isoformat() if lobby_closes_at_dt else None,
                'lobby_state': lobby['state'],
                'lobby_can_enter': lobby['can_enter'],
                'lobby_can_reschedule': lobby['can_reschedule'],
                'lobby_policy_summary': lobby['policy_summary'],
                'p1_online': p1_online,
                'p2_online': p2_online,
                'next_step': _next_step_payload(m, is_my_match and not is_staff_view, lobby_window_open, submissions_by_match.get(m.id), request.user, my_ids),
                'game_scores': raw_gs,
                'best_of': best_of,
                'p1_logo_url': participant_media_map.get(m.participant1_id, ''),
                'p2_logo_url': participant_media_map.get(m.participant2_id, ''),
                'reschedule': {
                    'enabled': bool(reschedule_enabled),
                    'disabled_reason': reschedule_disabled_reason,
                    'deadline_minutes_before': int(reschedule_deadline_minutes),
                    'deadline_at': deadline_at.isoformat() if deadline_at else None,
                    'my_side': my_side,
                    'can_propose': can_propose,
                    'can_respond': can_respond,
                    'pending_request': _serialize_reschedule_request(pending_request),
                    'can_counter_offer': bool(can_respond),
                },
            }

            if include_all_matches and not is_staff_view and not is_my_match:
                match_data['lobby_info'] = {}
                match_data['match_room_url'] = ''
                match_data['reschedule'] = {
                    'enabled': bool(reschedule_enabled),
                    'disabled_reason': reschedule_disabled_reason,
                    'deadline_minutes_before': int(reschedule_deadline_minutes),
                    'deadline_at': deadline_at.isoformat() if deadline_at else None,
                    'my_side': None,
                    'can_propose': False,
                    'can_respond': False,
                    'pending_request': None,
                    'can_counter_offer': False,
                }

            if is_my_match and not is_staff_view and not include_all_matches:
                opponent_pid = m.participant2_id if is_p1 else m.participant1_id
                match_data['opponent_logo_url'] = participant_media_map.get(opponent_pid, '')
            elif is_my_match:
                opponent_pid = m.participant2_id if is_p1 else m.participant1_id
                match_data['opponent_logo_url'] = participant_media_map.get(opponent_pid, '')
            else:
                match_data['opponent_logo_url'] = ''

            if m.state in ('completed', 'forfeit', 'cancelled'):
                history.append(match_data)
            else:
                active.append(match_data)

        _apply_hub_fixture_identity(tournament, active + history)
        # Sort active: knockout matches first, then by state priority
        _state_priority = {'live': 0, 'in_progress': 0, 'disputed': 1, 'pending_result': 1, 'ready': 2, 'check_in': 3, 'scheduled': 4}
        active.sort(key=lambda x: (
            0 if x.get('round_name') != 'Group Stage' else 1,
            _state_priority.get(x.get('state', ''), 9),
            x.get('id', 0),
        ))

        if show_full_matchup:  # QF/SF/Final slots that wait on earlier results, with their planned kick-off
            active.extend(_planned_knockout_rows(tournament))

        return _json_response({
            'active_matches': active,
            'match_history': history,
            'total': len(active) + len(history),
            'current_stage': getattr(tournament, 'get_current_stage', lambda: None)(),
            'tournament_format': tournament.format,
            'effective_status': (
                tournament.get_effective_status()
                if hasattr(tournament, 'get_effective_status')
                else getattr(tournament, 'status', '')
            ),
        }, cache_control='private, max-age=10')


class HubRescheduleSettingsAPIView(LoginRequiredMixin, View):
    """GET/POST participant reschedule policy for the current tournament."""

    def get(self, request, slug):
        tournament = get_object_or_404(Tournament, slug=slug)
        registration = _get_user_registration(request.user, tournament)
        is_staff = _is_tournament_staff_or_organizer(request.user, tournament)
        if not registration and not is_staff:
            return _json_response({'error': 'not_registered'}, status=403, cache_control='no-store')

        policy = _participant_reschedule_policy(tournament)
        return _json_response({
            **policy,
            'can_manage': bool(is_staff),
            'disabled_reason': None if policy['allow_participant_rescheduling'] else 'participant_rescheduling_disabled',
        }, cache_control='private, max-age=20')

    def post(self, request, slug):
        tournament = get_object_or_404(Tournament, slug=slug)
        if not _is_tournament_staff_or_organizer(request.user, tournament):
            return _json_response({'error': 'forbidden'}, status=403, cache_control='no-store')

        try:
            body = json.loads(request.body or '{}')
            if not isinstance(body, dict):
                body = {}
        except (json.JSONDecodeError, ValueError):
            return _json_response({'error': 'invalid_payload'}, status=400, cache_control='no-store')

        current_policy = _participant_reschedule_policy(tournament)
        allow = bool(body.get('allow_participant_rescheduling', current_policy['allow_participant_rescheduling']))

        deadline_minutes = current_policy['deadline_minutes_before']
        if 'deadline_minutes_before' in body:
            try:
                deadline_minutes = int(body.get('deadline_minutes_before'))
            except (TypeError, ValueError):
                return _json_response({'error': 'deadline_minutes_before must be a number.'}, status=400, cache_control='no-store')
        elif 'deadline_hours_before' in body:
            try:
                deadline_minutes = int(float(body.get('deadline_hours_before')) * 60)
            except (TypeError, ValueError):
                return _json_response({'error': 'deadline_hours_before must be a number.'}, status=400, cache_control='no-store')

        deadline_minutes = max(5, min(deadline_minutes, 10080))
        _set_participant_reschedule_policy(
            tournament,
            allow=allow,
            deadline_minutes=deadline_minutes,
            updated_by_id=request.user.id,
        )

        updated_policy = _participant_reschedule_policy(tournament)
        return _json_response({
            'success': True,
            **updated_policy,
            'can_manage': True,
        }, cache_control='no-store')


@method_decorator(csrf_protect, name='dispatch')
class HubMatchRescheduleProposalAPIView(LoginRequiredMixin, View):
    """POST participant proposal for match rescheduling negotiation."""

    def post(self, request, slug, match_id):
        tournament = get_object_or_404(Tournament.objects.select_related('game', 'lobby'), slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return _json_response({'error': 'not_registered'}, status=403, cache_control='no-store')

        lock_resp = _forbidden_if_critical_locked(request, tournament, registration)
        if lock_resp:
            return lock_resp

        policy = _participant_reschedule_policy(tournament)
        if not policy['allow_participant_rescheduling']:
            return _json_response({'error': 'participant_rescheduling_disabled'}, status=403, cache_control='no-store')

        match = get_object_or_404(
            Match,
            id=match_id,
            tournament=tournament,
            is_deleted=False,
        )

        if match.state not in (Match.SCHEDULED, Match.CHECK_IN, Match.READY):
            return _json_response({'error': f"cannot_reschedule_state:{match.state}"}, status=400, cache_control='no-store')

        if not match.scheduled_time:
            return _json_response({'error': 'match_not_scheduled'}, status=400, cache_control='no-store')

        actor_side = _resolve_user_match_side(request.user, tournament, match, registration)
        if actor_side not in (1, 2):
            return _json_response({'error': 'not_match_participant'}, status=403, cache_control='no-store')

        now = timezone.now()
        deadline_at = match.scheduled_time - timedelta(minutes=policy['deadline_minutes_before'])
        # An expired match (its time already passed) can always be re-proposed: that is the point of the request.
        expired = match.scheduled_time <= now
        if now > deadline_at and not expired:
            return _json_response({'error': 'proposal_deadline_passed', 'deadline_at': deadline_at.isoformat()}, status=400, cache_control='no-store')

        existing_pending = RescheduleRequest.objects.filter(
            match=match,
            status=RescheduleRequest.PENDING,
        ).order_by('-created_at').first()
        if existing_pending:
            return _json_response({
                'error': 'pending_request_exists',
                'pending_request': _serialize_reschedule_request(existing_pending),
            }, status=409, cache_control='no-store')

        try:
            body = json.loads(request.body or '{}')
            if not isinstance(body, dict):
                body = {}
        except (json.JSONDecodeError, ValueError):
            return _json_response({'error': 'invalid_payload'}, status=400, cache_control='no-store')

        new_time_str = body.get('new_time') or body.get('scheduled_time')
        if not new_time_str:
            return _json_response({'error': 'new_time is required.'}, status=400, cache_control='no-store')

        new_time = parse_datetime(str(new_time_str))
        if not new_time:
            return _json_response({'error': 'invalid_datetime_format'}, status=400, cache_control='no-store')
        if timezone.is_naive(new_time):
            new_time = timezone.make_aware(new_time)

        if new_time <= now + timedelta(minutes=5):
            return _json_response({'error': 'new_time_must_be_future'}, status=400, cache_control='no-store')

        if match.scheduled_time and abs((new_time - match.scheduled_time).total_seconds()) < 60:
            return _json_response({'error': 'new_time_must_differ'}, status=400, cache_control='no-store')

        reason = (body.get('reason') or '').strip()
        if len(reason) > 500:
            return _json_response({'error': 'reason_too_long'}, status=400, cache_control='no-store')

        proposal = RescheduleRequest.objects.create(
            match=match,
            requested_by_id=request.user.id,
            proposer_side=actor_side,
            old_time=match.scheduled_time,
            new_time=new_time,
            reason=reason,
            status=RescheduleRequest.PENDING,
            expires_at=(now + timedelta(hours=24)) if expired else match.scheduled_time,
        )

        target_participant_id = match.participant2_id if actor_side == 1 else match.participant1_id
        target_user_ids = _participant_user_ids_for_side(tournament, target_participant_id)

        try:
            from apps.tournaments.api.toc.notifications_service import TOCNotificationsService

            TOCNotificationsService.fire_auto_event(
                tournament,
                'match_reschedule_proposed',
                {
                    'target_user_ids': target_user_ids,
                    'match_id': match.id,
                    'round_number': match.round_number,
                    'match_number': match.match_number,
                    'participant1': match.participant1_name or 'Participant 1',
                    'participant2': match.participant2_name or 'Participant 2',
                    'proposed_time': timezone.localtime(new_time).strftime('%b %d, %Y %I:%M %p'),
                    'force_email': True,
                    'dedupe': False,
                    'url': f'/tournaments/{tournament.slug}/hub/?tab=matches',
                },
            )
        except Exception:
            pass

        return _json_response({
            'success': True,
            'request': _serialize_reschedule_request(proposal),
            'deadline_at': deadline_at.isoformat(),
        }, cache_control='no-store')


def _reschedule_match_for_player(request, slug, match_id):
    """Shared guard for the slot and organizer endpoints: returns (tournament, match, side) or a JSON error response."""
    tournament = get_object_or_404(Tournament.objects.select_related('game', 'lobby'), slug=slug)
    registration = _get_user_registration(request.user, tournament)
    match = get_object_or_404(Match, id=match_id, tournament=tournament, is_deleted=False)
    side = _resolve_user_match_side(request.user, tournament, match, registration)
    if side not in (1, 2):
        return _json_response({'error': 'not_match_participant'}, status=403, cache_control='no-store')
    return tournament, match, side


class HubMatchRescheduleSlotsAPIView(LoginRequiredMixin, View):
    """GET free kick-off times for both sides of a match, inside the next 72 hours (never past the event's end)."""

    def get(self, request, slug, match_id):
        found = _reschedule_match_for_player(request, slug, match_id)
        if not isinstance(found, tuple):
            return found
        tournament, match, _side = found
        now = timezone.now()
        start = now + timedelta(minutes=30)
        end = now + timedelta(hours=72)
        if tournament.tournament_end and tournament.tournament_end < end:
            end = tournament.tournament_end
        sides = [pid for pid in (match.participant1_id, match.participant2_id) if pid]
        busy = list(
            Match.objects.filter(
                tournament=tournament, is_deleted=False,
                state__in=[Match.SCHEDULED, Match.CHECK_IN, Match.READY, Match.LIVE],
                scheduled_time__gte=start - timedelta(hours=2), scheduled_time__lte=end + timedelta(hours=2),
            ).exclude(id=match.id).filter(
                models.Q(participant1_id__in=sides) | models.Q(participant2_id__in=sides)
            ).values_list('scheduled_time', flat=True)
        )
        slots = []
        t = timezone.localtime(start).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        while t <= end and len(slots) < 8:
            if 12 <= t.hour <= 22 and all(abs((t - b).total_seconds()) >= 90 * 60 for b in busy):
                slots.append({'at': t.isoformat(), 'label': t.strftime('%a %d %b, %I:%M %p').replace(' 0', ' ')})
            t += timedelta(hours=1)
        return _json_response({'slots': slots, 'window_end': end.isoformat()}, cache_control='no-store')


class HubMatchRescheduleAdminAPIView(LoginRequiredMixin, View):
    """POST: ask the organizer to reschedule (no shared slot worked). Notifies the organizer and staff in-app and by email."""

    def post(self, request, slug, match_id):
        found = _reschedule_match_for_player(request, slug, match_id)
        if not isinstance(found, tuple):
            return found
        tournament, match, _side = found
        try:
            body = json.loads(request.body or '{}')
        except (json.JSONDecodeError, ValueError):
            body = {}
        reason = (body.get('reason') or '').strip()[:500] if isinstance(body, dict) else ''
        staff_ids = set(TournamentStaffAssignment.objects.filter(tournament=tournament, is_active=True).values_list('user_id', flat=True))
        if tournament.organizer_id:
            staff_ids.add(tournament.organizer_id)
        recipients = list(get_user_model().objects.filter(id__in=staff_ids))
        title = f"Reschedule request: {match.participant1_name or 'Player 1'} vs {match.participant2_name or 'Player 2'}"
        text = f"{request.user.get_username()} asked for a new time for match #{match.match_number or match.id} in {tournament.name}." + (f" Reason: {reason}" if reason else '')
        url = f'/toc/{tournament.slug}/'
        try:
            from apps.notifications.services import notify
            notify(recipients, event='match_reschedule_admin_request', title=title, body=text, url=url, tournament=tournament, match=match, dedupe=False)
        except Exception:
            logger.exception('reschedule admin notify failed')
        emails = [u.email for u in recipients if u.email]
        if emails:
            try:
                from django.core.mail import send_mail
                send_mail(title, text + f"\n\nOpen the TOC: {request.build_absolute_uri(url)}", None, emails, fail_silently=True)
            except Exception:
                logger.exception('reschedule admin email failed')
        return _json_response({'success': True, 'notified': len(recipients)}, cache_control='no-store')


class HubMatchRescheduleRespondAPIView(LoginRequiredMixin, View):
    """POST accept/reject for a pending participant reschedule proposal."""

    def post(self, request, slug, match_id):
        tournament = get_object_or_404(Tournament.objects.select_related('game', 'lobby'), slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return _json_response({'error': 'not_registered'}, status=403, cache_control='no-store')

        lock_resp = _forbidden_if_critical_locked(request, tournament, registration)
        if lock_resp:
            return lock_resp

        match = get_object_or_404(
            Match,
            id=match_id,
            tournament=tournament,
            is_deleted=False,
        )

        actor_side = _resolve_user_match_side(request.user, tournament, match, registration)
        if actor_side not in (1, 2):
            return _json_response({'error': 'not_match_participant'}, status=403, cache_control='no-store')

        try:
            body = json.loads(request.body or '{}')
            if not isinstance(body, dict):
                body = {}
        except (json.JSONDecodeError, ValueError):
            return _json_response({'error': 'invalid_payload'}, status=400, cache_control='no-store')

        action = str(body.get('action') or '').strip().lower()
        if action not in {'accept', 'reject', 'counter'}:
            return _json_response({'error': 'action must be accept, reject, or counter.'}, status=400, cache_control='no-store')

        request_id = body.get('request_id')
        pending_qs = RescheduleRequest.objects.filter(
            match=match,
            status=RescheduleRequest.PENDING,
        )
        if request_id:
            pending_qs = pending_qs.filter(id=request_id)

        pending_request = pending_qs.order_by('-created_at').first()
        if not pending_request:
            return _json_response({'error': 'pending_request_not_found'}, status=404, cache_control='no-store')

        if pending_request.proposer_side in (1, 2) and int(pending_request.proposer_side) == int(actor_side):
            return _json_response({'error': 'proposer_cannot_respond'}, status=403, cache_control='no-store')

        now = timezone.now()
        if pending_request.expires_at and now > pending_request.expires_at:
            pending_request.status = RescheduleRequest.CANCELLED
            pending_request.response_note = 'Proposal expired before response.'
            pending_request.reviewed_by_id = request.user.id
            pending_request.reviewed_at = now
            pending_request.save(update_fields=['status', 'response_note', 'reviewed_by_id', 'reviewed_at', 'updated_at'])
            return _json_response({'error': 'pending_request_expired'}, status=400, cache_control='no-store')

        response_note = (body.get('response_note') or body.get('reason') or '').strip()
        if len(response_note) > 500:
            return _json_response({'error': 'response_note_too_long'}, status=400, cache_control='no-store')

        counter_time = None
        if action == 'counter':
            if not match.scheduled_time:
                return _json_response({'error': 'match_not_scheduled'}, status=400, cache_control='no-store')

            policy = _participant_reschedule_policy(tournament)
            deadline_at = match.scheduled_time - timedelta(minutes=policy['deadline_minutes_before'])
            if now > deadline_at:
                return _json_response({'error': 'proposal_deadline_passed', 'deadline_at': deadline_at.isoformat()}, status=400, cache_control='no-store')

            new_time_str = body.get('new_time') or body.get('scheduled_time')
            if not new_time_str:
                return _json_response({'error': 'new_time is required.'}, status=400, cache_control='no-store')

            counter_time = parse_datetime(str(new_time_str))
            if not counter_time:
                return _json_response({'error': 'invalid_datetime_format'}, status=400, cache_control='no-store')
            if timezone.is_naive(counter_time):
                counter_time = timezone.make_aware(counter_time)

            if counter_time <= now + timedelta(minutes=5):
                return _json_response({'error': 'new_time_must_be_future'}, status=400, cache_control='no-store')

            if match.scheduled_time and abs((counter_time - match.scheduled_time).total_seconds()) < 60:
                return _json_response({'error': 'new_time_must_differ'}, status=400, cache_control='no-store')

        pending_request.reviewed_by_id = request.user.id
        pending_request.reviewed_at = now
        pending_request.response_note = response_note

        notification_event = 'match_reschedule_rejected'
        notification_targets = []
        response_request = pending_request

        if action == 'accept':
            old_time = match.scheduled_time
            match.scheduled_time = pending_request.new_time
            lobby_info, lobby_changed = hydrate_match_lobby_info(
                match,
                create_if_missing=True,
                reset_reminder_marks=True,
            )
            update_fields = ['scheduled_time']
            if lobby_changed:
                match.lobby_info = lobby_info
                update_fields.append('lobby_info')
            match.save(update_fields=update_fields)

            pending_request.status = RescheduleRequest.APPROVED
            pending_request.old_time = old_time
            notification_event = 'match_reschedule_accepted'
            notification_targets = _match_registered_user_ids(tournament, match)

            try:
                from apps.tournaments.api.toc.notifications_service import TOCNotificationsService

                TOCNotificationsService.fire_auto_event(
                    tournament,
                    'schedule_generated',
                    {
                        'target_user_ids': notification_targets,
                        'scheduled_count': 1,
                        'round_count': 1,
                        'force_email': False,
                        'dedupe': False,
                        'reason': 'participant_reschedule_accepted',
                        'url': f'/tournaments/{tournament.slug}/hub/?tab=schedule',
                    },
                )
            except Exception:
                pass
        elif action == 'reject':
            pending_request.status = RescheduleRequest.REJECTED
            proposer_pid = match.participant1_id if pending_request.proposer_side == 1 else match.participant2_id
            notification_targets = _participant_user_ids_for_side(tournament, proposer_pid)
        else:
            pending_request.status = RescheduleRequest.REJECTED
            pending_request.response_note = response_note or 'Counter offer submitted.'
            proposer_pid = match.participant1_id if pending_request.proposer_side == 1 else match.participant2_id

            counter_request = RescheduleRequest.objects.create(
                match=match,
                requested_by_id=request.user.id,
                proposer_side=actor_side,
                old_time=match.scheduled_time,
                new_time=counter_time,
                reason=response_note,
                status=RescheduleRequest.PENDING,
                expires_at=match.scheduled_time,
            )

            response_request = counter_request
            notification_event = 'match_reschedule_proposed'
            notification_targets = _participant_user_ids_for_side(tournament, proposer_pid)

        pending_request.save(update_fields=[
            'status',
            'old_time',
            'reviewed_by_id',
            'reviewed_at',
            'response_note',
            'updated_at',
        ])

        try:
            from apps.tournaments.api.toc.notifications_service import TOCNotificationsService

            TOCNotificationsService.fire_auto_event(
                tournament,
                notification_event,
                {
                    'target_user_ids': notification_targets,
                    'match_id': match.id,
                    'round_number': match.round_number,
                    'match_number': match.match_number,
                    'participant1': match.participant1_name or 'Participant 1',
                    'participant2': match.participant2_name or 'Participant 2',
                    'proposed_time': timezone.localtime(response_request.new_time).strftime('%b %d, %Y %I:%M %p') if response_request.new_time else '',
                    'force_email': True,
                    'dedupe': False,
                    'url': f'/tournaments/{tournament.slug}/hub/?tab=matches',
                },
            )
        except Exception:
            pass

        return _json_response({
            'success': True,
            'action': action,
            'request': _serialize_reschedule_request(response_request),
            'scheduled_at': match.scheduled_time.isoformat() if match.scheduled_time else None,
        }, cache_control='no-store')


# ────────────────────────────────────────────────────────────
# Module 9: Participants Directory API
# ────────────────────────────────────────────────────────────

class HubParticipantsAPIView(LoginRequiredMixin, View):
    """GET: Returns all confirmed participants/teams + user's own if pending."""

    def get(self, request, slug):
        tournament = get_object_or_404(Tournament.objects.select_related('game', 'lobby'), slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return _json_response({'error': 'not_registered'}, status=403, cache_control='no-store')

        try:
            page = max(int(request.GET.get('page', '1')), 1)
        except (TypeError, ValueError):
            page = 1
        try:
            page_size = int(request.GET.get('page_size', '40'))
        except (TypeError, ValueError):
            page_size = 40
        page_size = max(1, min(page_size, 100))

        include_member_avatars = (request.GET.get('include_member_avatars') or '').strip().lower() in {'1', 'true', 'yes'}
        include_profile_avatars = (request.GET.get('include_profile_avatars') or '').strip().lower() in {'1', 'true', 'yes'}

        sort = (request.GET.get('sort') or 'joined_desc').strip().lower()
        allowed_sort = {'joined_desc', 'joined_asc', 'seed_asc', 'seed_desc'}
        if sort not in allowed_sort:
            sort = 'joined_desc'

        is_team = tournament.participation_type == 'team'

        # Fetch confirmed registrations (ordered base queryset)
        confirmed_regs_qs = Registration.objects.filter(
            tournament=tournament,
            is_deleted=False,
            status__in=[Registration.CONFIRMED, Registration.AUTO_APPROVED],
        ).select_related('user')

        if sort == 'joined_asc':
            confirmed_regs_qs = confirmed_regs_qs.order_by('created_at')
        elif sort == 'seed_asc':
            confirmed_regs_qs = confirmed_regs_qs.annotate(
                _seed_is_null=models.Case(
                    models.When(seed__isnull=True, then=1),
                    default=0,
                    output_field=models.IntegerField(),
                )
            ).order_by('_seed_is_null', 'seed', 'created_at')
        elif sort == 'seed_desc':
            confirmed_regs_qs = confirmed_regs_qs.annotate(
                _seed_is_null=models.Case(
                    models.When(seed__isnull=True, then=1),
                    default=0,
                    output_field=models.IntegerField(),
                )
            ).order_by('_seed_is_null', '-seed', '-created_at')
        else:
            confirmed_regs_qs = confirmed_regs_qs.order_by('-created_at')

        # Check if user's own registration is unverified (not in confirmed list)
        user_reg_confirmed = registration.status in ('confirmed', 'auto_approved') if registration else False
        include_unverified_self = bool(registration and not user_reg_confirmed)

        participants = []

        # Pagination math with optional unverified-self row pinned at the top.
        confirmed_total = confirmed_regs_qs.count()
        total_count = confirmed_total + (1 if include_unverified_self else 0)
        start = (page - 1) * page_size
        end = start + page_size

        confirmed_offset = start
        confirmed_limit = page_size

        if include_unverified_self:
            if start == 0:
                # Add self first, then fill the remaining page from confirmed rows.
                user_entry = self._build_participant(
                    registration, is_team, registration, tournament, request.user,
                    verified=False,
                    prefetch=None,
                    include_profile_avatars=include_profile_avatars,
                )
                if user_entry:
                    participants.append(user_entry)
                confirmed_limit = max(page_size - len(participants), 0)
                confirmed_offset = 0
            else:
                # Page 2+ shifts by one because page 1 included the self row.
                confirmed_offset = max(start - 1, 0)

        confirmed_page_regs = list(
            confirmed_regs_qs[confirmed_offset:confirmed_offset + confirmed_limit]
        ) if confirmed_limit > 0 else []

        regs_for_prefetch = list(confirmed_page_regs)
        if include_unverified_self and registration and start == 0:
            regs_for_prefetch.append(registration)

        prefetch = {
            'teams_by_id': {},
            'member_counts': {},
            'team_member_avatars': {},
            'checked_in_team_ids': set(),
            'checked_in_user_ids': set(),
        }

        if is_team:
            from apps.organizations.models import Team, TeamMembership as TM

            team_ids = {reg.team_id for reg in regs_for_prefetch if reg.team_id}

            if team_ids:
                prefetch['teams_by_id'] = {
                    team.id: team
                    for team in Team.objects.filter(id__in=team_ids)
                }
                prefetch['member_counts'] = {
                    row['team_id']: row['count']
                    for row in TM.objects.filter(
                        team_id__in=team_ids,
                        status=TM.Status.ACTIVE,
                    ).values('team_id').annotate(count=models.Count('id'))
                }

                if include_member_avatars:
                    members = TM.objects.filter(
                        team_id__in=team_ids,
                        status=TM.Status.ACTIVE,
                    ).select_related('user', 'user__profile').order_by('team_id', 'id')

                    avatar_map = {}
                    for member in members:
                        slots = avatar_map.setdefault(member.team_id, [])
                        if len(slots) >= 5:
                            continue
                        avatar = ''
                        if hasattr(member.user, 'profile'):
                            avatar = _normalize_media_url(member.user.profile.get_avatar_url())
                        slots.append({
                            'initial': (member.user.get_full_name() or member.user.username)[:1].upper(),
                            'avatar_url': avatar,
                        })
                    prefetch['team_member_avatars'] = avatar_map

                prefetch['checked_in_team_ids'] = set(
                    CheckIn.objects.filter(
                        tournament=tournament,
                        team_id__in=team_ids,
                        is_checked_in=True,
                        is_deleted=False,
                    ).values_list('team_id', flat=True)
                )
        else:
            user_ids = {reg.user_id for reg in regs_for_prefetch if reg.user_id}
            if user_ids:
                prefetch['checked_in_user_ids'] = set(
                    CheckIn.objects.filter(
                        tournament=tournament,
                        user_id__in=user_ids,
                        is_checked_in=True,
                        is_deleted=False,
                    ).values_list('user_id', flat=True)
                )

        for reg in confirmed_page_regs:
            entry = self._build_participant(
                reg, is_team, registration, tournament, request.user,
                verified=True,
                prefetch=prefetch,
                include_profile_avatars=include_profile_avatars,
            )
            if entry:
                participants.append(entry)

        return _json_response({
            'participants': participants,
            'total': total_count,
            'confirmed_total': confirmed_total,  # `total` also counts the viewer's own unconfirmed row
            'max_participants': tournament.max_participants,
            'is_team': is_team,
            'sort': sort,
            'include_member_avatars': include_member_avatars,
            'include_profile_avatars': include_profile_avatars,
            'page': page,
            'page_size': page_size,
            'has_more': end < total_count,
        }, cache_control='private, max-age=30')

    def _build_participant(self, reg, is_team, user_registration, tournament, current_user, verified=True, prefetch=None, include_profile_avatars=True):
        """Build a single participant dict for the API response."""
        prefetch = prefetch or {}
        status_label = ''
        if not verified:
            status_map = {
                'pending': 'Pending',
                'payment_submitted': 'Payment Review',
                'needs_review': 'Under Review',
            }
            status_label = status_map.get(reg.status, 'Pending')

        if is_team and reg.team_id:
            from apps.organizations.models import Team, TeamMembership as TM
            try:
                team = prefetch.get('teams_by_id', {}).get(reg.team_id)
                if not team:
                    team = Team.objects.get(id=reg.team_id)
                logo_url = ''
                if hasattr(team, 'logo') and team.logo:
                    logo_url = _normalize_media_url(team.logo.url)
                user_avatar = _get_avatar_url(reg.user) if include_profile_avatars else ''
                team_detail_url = f'/teams/{team.slug}/' if hasattr(team, 'slug') and team.slug else ''

                member_avatars = prefetch.get('team_member_avatars', {}).get(reg.team_id, [])
                member_count = prefetch.get('member_counts', {}).get(reg.team_id)
                if member_count is None:
                    member_count = TM.objects.filter(
                        team_id=reg.team_id,
                        status=TM.Status.ACTIVE,
                    ).count()

                checked_in_team_ids = prefetch.get('checked_in_team_ids', set())
                checked_in = reg.team_id in checked_in_team_ids if checked_in_team_ids else CheckIn.objects.filter(
                    tournament=tournament,
                    team_id=reg.team_id,
                    is_checked_in=True,
                    is_deleted=False,
                ).exists()

                # P4-C.2 — Surface lineup_snapshot for team participant cards.
                # The lineup_snapshot is a frozen tournament-specific roster
                # captured at registration time — authoritative for this event.
                lineup_members = []
                captain_name = ''
                snapshot = reg.lineup_snapshot if isinstance(reg.lineup_snapshot, list) else []
                for entry in snapshot:
                    if not isinstance(entry, dict):
                        continue
                    uid = entry.get('user_id')
                    if not uid:
                        continue
                    slot = str(entry.get('roster_slot') or entry.get('role') or 'STARTER').upper()
                    lineup_members.append({
                        'user_id': uid,
                        'username': str(entry.get('username') or entry.get('display_name') or f'User #{uid}'),
                        'slot': slot,  # STARTER / SUBSTITUTE
                        'is_starter': slot == 'STARTER',
                    })
                # Captain: first STARTER if no explicit captain flag, or from TM query.
                try:
                    cap = TM.objects.filter(
                        team_id=reg.team_id,
                        is_tournament_captain=True,
                        status=TM.Status.ACTIVE,
                    ).only('user').select_related('user').first()
                    if cap and cap.user:
                        captain_name = cap.user.username or cap.user.get_full_name() or ''
                except Exception:
                    captain_name = ''

                return {
                    'id': reg.id,
                    'type': 'team',
                    'name': team.name,
                    'tag': team.tag or team.name[:3].upper(),
                    'logo_url': logo_url or user_avatar,
                    'profile_avatar_url': user_avatar,
                    'detail_url': team_detail_url,
                    'is_you': bool(user_registration and user_registration.team_id and reg.team_id == user_registration.team_id),
                    'seed': reg.seed_number if hasattr(reg, 'seed_number') else None,
                    'member_count': member_count,
                    'member_avatars': member_avatars,
                    'lineup': lineup_members,           # from lineup_snapshot
                    'captain_name': captain_name,
                    'verified': verified,
                    'status_label': status_label,
                    'checked_in': checked_in,
                }
            except Team.DoesNotExist:
                return None
        else:
            # P4.2 — Defensive guard: team tournaments can have registrations
            # where reg.user is None (team_id set, user=None per the XOR
            # constraint). If somehow a registration with neither user nor team
            # reaches the solo branch, bail gracefully instead of crashing.
            if reg.user is None:
                return None
            avatar_url = _get_avatar_url(reg.user) if include_profile_avatars else ''
            user_slug = getattr(reg.user, 'username', '') or ''
            checked_in_user_ids = prefetch.get('checked_in_user_ids', set())
            checked_in = reg.user_id in checked_in_user_ids if checked_in_user_ids else CheckIn.objects.filter(
                tournament=tournament,
                user=reg.user,
                is_checked_in=True,
                is_deleted=False,
            ).exists()
            full_name = (reg.user.get_full_name() or '').strip()
            display_name = full_name or reg.user.username or 'Participant'
            tag = (reg.user.username or display_name or '??')[:3].upper()
            return {
                'id': reg.id,
                'type': 'solo',
                'name': display_name,
                'tag': tag,
                'logo_url': avatar_url,
                'profile_avatar_url': avatar_url,
                'detail_url': f'/profile/{user_slug}/' if user_slug else '',
                'is_you': reg.user_id == current_user.id,
                'seed': reg.seed_number if hasattr(reg, 'seed_number') else None,
                'verified': verified,
                'status_label': status_label,
                'checked_in': checked_in,
            }


class HubSupportAPIView(LoginRequiredMixin, View):
    """GET/POST support requests for the tournament organizer."""

    def get(self, request, slug):
        tournament = get_object_or_404(Tournament, slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return _json_response({'error': 'not_registered'}, status=403, cache_control='no-store')

        is_staff_view = _is_tournament_staff_or_organizer(request.user, tournament)
        tickets_qs = HubSupportTicket.objects.filter(tournament=tournament)

        if not is_staff_view:
            if registration and registration.team_id:
                tickets_qs = tickets_qs.filter(
                    models.Q(registration=registration) |
                    models.Q(team_id=registration.team_id) |
                    models.Q(created_by=request.user)
                )
            elif registration:
                tickets_qs = tickets_qs.filter(
                    models.Q(registration=registration) |
                    models.Q(created_by=request.user)
                )
            else:
                tickets_qs = tickets_qs.filter(created_by=request.user)

        try:
            page = max(int(request.GET.get('page', '1')), 1)
        except (TypeError, ValueError):
            page = 1
        try:
            page_size = int(request.GET.get('page_size', '50'))
        except (TypeError, ValueError):
            page_size = 50
        page_size = max(1, min(page_size, 100))

        total_count = tickets_qs.count()
        offset = (page - 1) * page_size
        has_more = offset + page_size < total_count

        tickets = []
        for t in tickets_qs.select_related('created_by').order_by('-created_at')[offset:offset + page_size]:
            tickets.append({
                'id': t.id,
                'category': t.category,
                'category_display': t.get_category_display(),
                'subject': t.subject,
                'message': t.message,
                'match_ref': t.match_ref,
                'status': t.status,
                'status_display': t.get_status_display(),
                'created_at': t.created_at.isoformat() if t.created_at else None,
                'time_ago': _time_ago(t.created_at) if t.created_at else '',
            })

        return _json_response({
            'tickets': tickets,
            'total': total_count,
            'page': page,
            'page_size': page_size,
            'has_more': has_more,
        }, cache_control='no-store')

    def post(self, request, slug):
        tournament = get_object_or_404(Tournament.objects.select_related('organizer'), slug=slug)
        registration = _get_user_registration(request.user, tournament)
        if not registration and not _is_tournament_staff_or_organizer(request.user, tournament):
            return JsonResponse({'error': 'not_registered'}, status=403)

        try:
            body = json.loads(request.body)
        except (json.JSONDecodeError, ValueError):
            return JsonResponse({'error': 'Invalid request body.'}, status=400)

        category = body.get('category', 'general')
        subject = (body.get('subject') or '').strip()
        message = (body.get('message') or '').strip()
        match_ref = (body.get('match_ref') or '').strip()

        if not subject or len(subject) < 3:
            return JsonResponse({'error': 'Subject is required (at least 3 characters).'}, status=400)
        if not message or len(message) < 10:
            return JsonResponse({'error': 'Message must be at least 10 characters.'}, status=400)

        valid_categories = ['general', 'dispute', 'technical', 'payment']
        if category not in valid_categories:
            category = 'general'

        ticket = HubSupportTicket.objects.create(
            tournament=tournament,
            registration=registration,
            created_by=request.user,
            team_id=registration.team_id if registration and registration.team_id else None,
            category=category,
            subject=subject,
            message=message,
            match_ref=match_ref,
        )

        # Log the support request
        logger.info(
            '[Hub Support] %s | Tournament: %s | User: %s | Category: %s | Subject: %s',
            tournament.slug, tournament.name, request.user.username, category, subject,
        )

        # Send email notification to organizer (if contact_email exists)
        organizer_email = tournament.contact_email
        if organizer_email:
            try:
                from django.core.mail import send_mail
                from django.conf import settings

                team_name = ''
                if registration.team:
                    team_name = f' (Team: {registration.team.name})'

                email_body = (
                    f"Support Request from {request.user.get_full_name() or request.user.username}{team_name}\n"
                    f"Tournament: {tournament.name}\n"
                    f"Category: {category.replace('_', ' ').title()}\n"
                    f"{'Match Reference: ' + match_ref + chr(10) if match_ref else ''}"
                    f"\n---\n\n"
                    f"Subject: {subject}\n\n"
                    f"{message}\n"
                    f"\n---\n"
                    f"Reply to: {request.user.email or 'N/A'}\n"
                    f"User: {request.user.username} (ID: {request.user.id})\n"
                )

                send_mail(
                    subject=f'[{tournament.name}] Support: {subject}',
                    message=email_body,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[organizer_email],
                    fail_silently=True,
                )
            except Exception:
                logger.warning('[Hub Support] Failed to send email notification', exc_info=True)

        return JsonResponse({
            'success': True,
            'message': 'Your message has been sent to the tournament organizer. You should receive a response within 24-48 hours.',
            'ticket': {
                'id': ticket.id,
                'category': ticket.category,
                'category_display': ticket.get_category_display(),
                'subject': ticket.subject,
                'message': ticket.message,
                'match_ref': ticket.match_ref,
                'status': ticket.status,
                'status_display': ticket.get_status_display(),
                'created_at': ticket.created_at.isoformat() if ticket.created_at else None,
                'time_ago': _time_ago(ticket.created_at) if ticket.created_at else 'just now',
            },
        })
