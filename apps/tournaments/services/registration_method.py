"""How players join a tournament: any mix of a Quick Join link, the OwnLobby form and a Google Form.

Stored in ``Tournament.config['registration_method']`` (no migration):
``{'quick': bool, 'form': bool, 'google_form': bool, 'google_form_url': str, 'default': <method>}``.
Each enabled method has its own shareable link; ``default`` is where the public Register button goes.
Native paths (Quick Join, form, admin, CSV import) all register through RegistrationService, so the
(tournament, user) uniqueness, capacity lock and waitlist apply whichever one a player used.
A Google Form is only a link out: its answers become registrations when the organizer imports them.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.tournaments.models import Tournament
from apps.tournaments.models.join_link import TournamentJoinLink

FORM, QUICK, GOOGLE_FORM = 'form', 'quick', 'google_form'
MODES = (QUICK, FORM, GOOGLE_FORM)
# Only Google Forms: an organizer-set redirect to any other host would be a phishing vector.
GOOGLE_FORM_HOSTS = {'docs.google.com', 'forms.gle', 'forms.google.com'}
FORM_VIA = 'form'  # ?via=form opens the OwnLobby form even when another method is the default
QUICK_VIA = 'quick'  # Quick Join hands team/fee tournaments to the form with ?via=quick


def get_method(tournament: Tournament) -> dict:
    raw = (tournament.config or {}).get('registration_method') or {}
    if 'mode' in raw and not any(k in raw for k in MODES):  # first CL-02 shape: one exclusive mode
        mode = raw['mode'] if raw['mode'] in MODES else FORM
        raw = {mode: True, 'default': mode, 'google_form_url': raw.get('google_form_url') or ''}
    enabled = {m: bool(raw.get(m)) for m in MODES}
    if not any(enabled.values()):
        enabled[FORM] = True
    default = raw.get('default') if enabled.get(raw.get('default')) else next(m for m in MODES if enabled[m])
    return {**enabled, 'default': default, 'google_form_url': raw.get('google_form_url') or ''}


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
def set_method(tournament: Tournament, user, *, quick=False, form=False, google_form=False,
               google_form_url: str = '', default: str = '', new_link: bool = False) -> dict:
    """Save which methods are on. Quick keeps exactly one live link; turning it off revokes links."""
    enabled = {QUICK: bool(quick), FORM: bool(form), GOOGLE_FORM: bool(google_form)}
    if not any(enabled.values()):
        raise ValueError('Turn on at least one way to join.')
    if default not in MODES or not enabled[default]:
        raise ValueError('The Register button must open a method that is on.')
    tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
    if google_form:
        url = clean_google_form_url(google_form_url)
    else:  # off: keep a valid link for later, silently drop anything else
        try:
            url = clean_google_form_url(google_form_url) if (google_form_url or '').strip() else ''
        except ValueError:
            url = ''
    link = active_link(tournament)
    if not quick or new_link:
        for old in tournament.join_links.filter(revoked_at__isnull=True):
            old.revoke()
        link = None
    if quick and link is None:
        TournamentJoinLink.objects.create(tournament=tournament, label='Main link', created_by=user)
    config = dict(tournament.config or {})
    config['registration_method'] = {**enabled, 'default': default, 'google_form_url': url}
    tournament.config = config
    tournament.save(update_fields=['config'])
    return get_method(tournament)


def quick_url(tournament: Tournament) -> str | None:
    link = active_link(tournament)
    return reverse('quick_join', kwargs={'token': link.token}) if link else None


def form_url(tournament: Tournament) -> str:
    return reverse('tournaments:register', kwargs={'slug': tournament.slug}) + f'?via={FORM_VIA}'


def entry_redirect(tournament: Tournament, via: str = '') -> str | None:
    """Where the register page should send a player instead of showing the form, if anywhere."""
    method = get_method(tournament)
    if method[FORM] and via in (FORM_VIA, QUICK_VIA):
        return None
    if method[QUICK] and via == QUICK_VIA:
        return None  # Quick Join signed them in; team/fee/question tournaments finish on the form
    order = [method['default']] + [m for m in MODES if m != method['default'] and method[m]]
    for mode in order:
        if mode == FORM and method[FORM]:
            return None
        if mode == GOOGLE_FORM and method[GOOGLE_FORM] and method['google_form_url']:
            return method['google_form_url']
        if mode == QUICK and method[QUICK]:
            from apps.tournaments.services.quick_join_service import quick_mode
            url = quick_url(tournament)
            if url and quick_mode(tournament) == 'quick':  # same rule Quick Join uses, so the two never loop
                return url
    return None
