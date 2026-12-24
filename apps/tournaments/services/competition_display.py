"""Organizer choices for what the public sees and how match stats work (TCR-19).

Stored in ``tournament.config`` (no migration):

* ``public_display``: ``private`` hides every competition view outside the Hub; ``bracket``, ``standings``,
  ``results`` and ``stats`` switch single views off for the public. Participants and staff always see them in the Hub.
* ``match_stats``: ``boards`` (enabled leader boards, None = all), ``extra_time`` (offer "After extra time" in the
  result form) and ``player_stats`` (``off`` / ``optional`` / ``required`` stat entry when players report a result).
"""
PUBLIC_KEYS = ('bracket', 'standings', 'results', 'stats')
PLAYER_STATS = ('off', 'optional', 'required')


def _config(tournament):
    return tournament.config if isinstance(getattr(tournament, 'config', None), dict) else {}


def public_display(tournament):
    raw = _config(tournament).get('public_display')
    raw = raw if isinstance(raw, dict) else {}
    out = {'private': bool(raw.get('private', False))}
    for key in PUBLIC_KEYS:
        out[key] = bool(raw.get(key, True))
    return out


def stats_settings(tournament):
    raw = _config(tournament).get('match_stats')
    raw = raw if isinstance(raw, dict) else {}
    boards = raw.get('boards')
    return {
        'boards': [str(b) for b in boards] if isinstance(boards, list) else None,
        'extra_time': bool(raw.get('extra_time', True)),
        'player_stats': raw.get('player_stats') if raw.get('player_stats') in PLAYER_STATS else 'off',
    }


def is_public(tournament, key):
    """True when ``key`` (bracket, standings, results, stats) may show outside the Hub."""
    shown = public_display(tournament)
    return not shown['private'] and shown.get(key, True)


def viewer_is_insider(tournament, user):
    """Participants and staff see everything, wherever they open it."""
    if not getattr(user, 'is_authenticated', False):
        return False
    try:
        from apps.tournaments.services.staff_permission_checker import StaffPermissionChecker
        if StaffPermissionChecker(tournament, user).can_access_organizer_hub():
            return True
    except Exception:
        pass
    from apps.tournaments.views.hub import _get_user_registration  # handles solo and team entries
    return _get_user_registration(user, tournament) is not None


def can_view(tournament, user, key):
    return is_public(tournament, key) or viewer_is_insider(tournament, user)


def save(tournament, data):
    """Apply a TOC payload ``{public_display: {...}, match_stats: {...}}``; unknown keys are ignored."""
    config = dict(_config(tournament))
    if isinstance(data.get('public_display'), dict):
        current = public_display(tournament)
        for key in ('private',) + PUBLIC_KEYS:
            if key in data['public_display']:
                current[key] = bool(data['public_display'][key])
        config['public_display'] = current
    if isinstance(data.get('match_stats'), dict):
        current = stats_settings(tournament)
        incoming = data['match_stats']
        if 'boards' in incoming:
            boards = incoming['boards']
            current['boards'] = [str(b)[:40] for b in boards][:40] if isinstance(boards, list) else None
        if 'extra_time' in incoming:
            current['extra_time'] = bool(incoming['extra_time'])
        if incoming.get('player_stats') in PLAYER_STATS:
            current['player_stats'] = incoming['player_stats']
        config['match_stats'] = current
    tournament.config = config
    tournament.save(update_fields=['config'])
    return {'public_display': public_display(tournament), 'match_stats': stats_settings(tournament)}


class PublicDisplayGate:
    """View mixin: visitors who are not players or staff go back to the event page when the organizer
    keeps this view (``display_key``) out of public sight."""
    display_key = 'results'

    def dispatch(self, request, *args, **kwargs):
        slug = kwargs.get('slug')
        if slug:
            from django.shortcuts import redirect
            from apps.tournaments.models import Tournament
            tournament = Tournament.objects.filter(slug=slug).first()
            if tournament is not None and not can_view(tournament, request.user, self.display_key):
                return redirect('tournaments:detail', slug=slug)
        return super().dispatch(request, *args, **kwargs)
