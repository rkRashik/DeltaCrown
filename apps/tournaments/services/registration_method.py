"""How players join a tournament: the OwnLobby form, a Quick Join link, or an organizer's Google Form.

Stored in ``Tournament.config['registration_method']`` (no migration). The register page follows it,
so every existing "Register" button keeps working whatever the organizer picks.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.tournaments.models import Tournament
from apps.tournaments.models.join_link import TournamentJoinLink

FORM, QUICK, GOOGLE_FORM = 'form', 'quick', 'google_form'
MODES = (FORM, QUICK, GOOGLE_FORM)
# Only Google Forms: an organizer-set redirect to any other host would be a phishing vector.
GOOGLE_FORM_HOSTS = {'docs.google.com', 'forms.gle', 'forms.google.com'}


def get_method(tournament: Tournament) -> dict:
    raw = (tournament.config or {}).get('registration_method') or {}
    mode = raw.get('mode') if raw.get('mode') in MODES else FORM
    return {'mode': mode, 'google_form_url': raw.get('google_form_url') or ''}


def clean_google_form_url(url: str) -> str:
    url = (url or '').strip()
    parts = urlsplit(url)
    if parts.scheme != 'https' or (parts.hostname or '').lower() not in GOOGLE_FORM_HOSTS:
        raise ValueError('Paste a Google Form link (https://forms.gle/… or https://docs.google.com/forms/…).')
    if parts.hostname.lower() == 'docs.google.com' and not parts.path.startswith('/forms/'):
        raise ValueError('That Google link is not a form.')
    return url


def active_link(tournament: Tournament) -> TournamentJoinLink | None:
    now = timezone.now()
    return (tournament.join_links.filter(revoked_at__isnull=True)
            .exclude(expires_at__lte=now).order_by('-created_at').first())


@transaction.atomic
def set_method(tournament: Tournament, mode: str, user, google_form_url: str = '', new_link: bool = False) -> dict:
    """Save the method. Quick keeps exactly one live link; leaving Quick turns old links off."""
    if mode not in MODES:
        raise ValueError('Unknown registration method.')
    tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
    url = clean_google_form_url(google_form_url) if mode == GOOGLE_FORM else ''
    link = active_link(tournament)
    if mode != QUICK or new_link:
        for old in tournament.join_links.filter(revoked_at__isnull=True):
            old.revoke()
        link = None
    if mode == QUICK and link is None:
        link = TournamentJoinLink.objects.create(tournament=tournament, label='Main link', created_by=user)
    config = dict(tournament.config or {})
    config['registration_method'] = {'mode': mode, 'google_form_url': url}
    tournament.config = config
    tournament.save(update_fields=['config'])
    return get_method(tournament)


def entry_redirect(tournament: Tournament) -> str | None:
    """Where the register page should send players instead of the full form, if anywhere."""
    method = get_method(tournament)
    if method['mode'] == GOOGLE_FORM and method['google_form_url']:
        return method['google_form_url']
    if method['mode'] == QUICK:
        from apps.tournaments.services.quick_join_service import quick_mode
        link = active_link(tournament)
        if link and quick_mode(tournament) == 'quick':  # same rule Quick Join uses, so the two never loop
            return reverse('quick_join', kwargs={'token': link.token})
    return None
