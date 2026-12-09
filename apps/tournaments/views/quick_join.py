"""Quick Join page at /j/<token>/ (CL-02). Works for every game.

GET is read-only so Messenger's link preview never consumes or changes anything.
POST steps: email -> code -> join; each success redirects back to GET.
Tournaments that need more than a game ID (team, fee, required questions) still get the quick
sign-in, then hand over to the full registration form.
"""
from __future__ import annotations

import re

from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache

from apps.accounts import email_code
from apps.accounts.remember import keep_fresh
from apps.common.display_time import to_site_time
from apps.tournaments.models import Registration
from apps.tournaments.services import quick_join_service as qj

TEMPLATE = 'tournaments/quick_join/page.html'
IN_APP_UA = re.compile(r'FBAN|FBAV|FB_IAB|FBIOS|FB4A|Messenger|Instagram|MicroMessenger|Line/', re.I)
PENDING_LIKE = {Registration.PENDING, Registration.SUBMITTED, Registration.AUTO_APPROVED, Registration.NEEDS_REVIEW}
SEATED = [Registration.PENDING, Registration.PAYMENT_SUBMITTED, Registration.CONFIRMED]

ERRORS = {
    'email_invalid': 'Enter a valid email address.',
    'email_failed': "We couldn't send the code. Try again in a minute.",
    'account_blocked': "The account for this email can't sign in right now. Please contact support.",
    'throttled': 'Too many attempts. Try again in {minutes} min.',
    'too_soon': 'A code was just sent. Give it a moment, then ask again.',
    'code_invalid': "That code isn't right. Check it and try again.",
    'code_expired': 'That code has expired. Get a new one.',
    'code_locked': 'Too many wrong tries. Get a new code.',
    'identity_in_use': 'This game ID is linked to another account. Ask the organizer for help.',
    'field_required': 'Required',
    'consent': 'Tick the box to agree to the rules.',
}
# Icon + label per step; the icons carry the meaning for players who skim.
STEPS = [('signin', 'key', 'Sign in'), ('join', 'gamepad', 'Game ID'), ('done', 'trophy', 'Joined')]
TRACK = {'email': 'signin', 'code': 'signin'}  # Google or email code: both are one "Sign in" step


def _in_app(request) -> bool:
    return bool(IN_APP_UA.search(request.META.get('HTTP_USER_AGENT', '')))


def _platform(request) -> str:
    ua = request.META.get('HTTP_USER_AGENT', '')
    return 'ios' if re.search(r'iPhone|iPad|iPod', ua) else ('android' if 'Android' in ua else 'other')


MAIL_APPS = {  # webmail links open the installed app on phones; shown only for the player's own provider
    'gmail.com': ('Gmail', 'https://mail.google.com/mail/u/0/#inbox'),
    'googlemail.com': ('Gmail', 'https://mail.google.com/mail/u/0/#inbox'),
    'outlook.com': ('Outlook', 'https://outlook.live.com/mail/0/inbox'),
    'hotmail.com': ('Outlook', 'https://outlook.live.com/mail/0/inbox'),
    'live.com': ('Outlook', 'https://outlook.live.com/mail/0/inbox'),
    'yahoo.com': ('Yahoo Mail', 'https://mail.yahoo.com/'),
}


def _hero_image(tournament) -> str:
    from apps.common.game_poster_preview import fast_game_card, static_poster
    if tournament.banner_image:
        try:
            return tournament.banner_image.url
        except Exception:  # missing storage file must not break the join page
            pass
    game = tournament.game
    return (fast_game_card(game) if game else '') or static_poster(getattr(game, 'slug', '')) or ''


def _facts(tournament):
    taken = Registration.objects.filter(tournament=tournament, is_deleted=False, status__in=SEATED).count()
    capacity = tournament.max_participants or 0
    return {
        'taken': taken,
        'max': capacity,
        'percent': min(100, round(taken * 100 / capacity)) if capacity else 0,
        'start': to_site_time(tournament.tournament_start) if tournament.tournament_start else None,
        'game': tournament.game.display_name if tournament.game_id else '',
        'solo': tournament.participation_type == tournament.SOLO,
    }


def _done_context(registration):
    status = registration.status
    if status == Registration.CONFIRMED:
        return 'confirmed', "You're in", 'Your spot is confirmed.'
    if status == Registration.WAITLISTED:
        return 'waitlisted', f'Waitlist #{registration.waitlist_position or "?"}', 'All spots are full. If someone drops out, you move up automatically.'
    if status in PENDING_LIKE:
        return 'pending', 'Registered', 'The organizer will confirm your spot. Watch your hub for the draw and match times.'
    return 'other', 'Your registration', f'Status: {registration.get_status_display()}'


@method_decorator(never_cache, name='dispatch')
class QuickJoinView(View):

    def dispatch(self, request, *args, **kwargs):
        self.link = qj.resolve_link(kwargs.get('token', ''))
        return super().dispatch(request, *args, **kwargs)

    # ---------- rendering ----------

    def _render(self, request, step, *, status=200, **extra):
        link = self.link
        ctx = {'step': step, 'link': link, 'in_app': _in_app(request), 'platform': _platform(request)}
        if link:
            tournament = link.tournament
            here = reverse('quick_join', kwargs={'token': link.token})
            self_url = request.build_absolute_uri(here)
            current = next((i for i, s in enumerate(STEPS) if s[0] == TRACK.get(step, step)), None)
            ctx.update({
                'tournament': tournament,
                'facts': _facts(tournament),
                'hero_image': _hero_image(tournament),
                'self_url': self_url,
                'steps': [{'key': k, 'icon': icon, 'label': label,
                           'state': 'done' if current is not None and i < current else ('now' if i == current else 'next')}
                          for i, (k, icon, label) in enumerate(STEPS)] if current is not None else [],
                'chrome_intent': 'intent://' + self_url.split('://', 1)[-1] + '#Intent;scheme=https;package=com.android.chrome;end',
                'google_enabled': bool(getattr(settings, 'QUICK_JOIN_GOOGLE', False) and settings.GOOGLE_OAUTH_CLIENT_ID),
                'google_url': reverse('account:google_login') + '?next=' + here,
                'remember_days': settings.REMEMBER_DEVICE_DAYS,
                'password_url': reverse('account:login') + '?next=' + here,
            })
        ctx.update(extra)
        if step == 'code':
            domain = (ctx.get('email') or '').rsplit('@', 1)[-1].lower()
            ctx.update(resend_in=email_code.resend_wait(request), mail_app=MAIL_APPS.get(domain))
        return render(request, TEMPLATE, ctx, status=status)

    def _join_step(self, request, **extra):
        tournament = self.link.tournament
        passport = qj.existing_passport(request.user, tournament.game)
        fields = qj.identity_fields(tournament.game, passport, tournament)
        posted = extra.pop('posted', None)
        if posted is not None:
            for f in fields:
                if not f.locked:
                    f.value = posted.get(f.name, '')
        return self._render(request, 'join', fields=fields, passport=passport, **extra)

    def get(self, request, token):
        if not self.link:
            return self._render(request, 'dead', status=404)
        tournament = self.link.tournament
        if request.user.is_authenticated:
            keep_fresh(request)
            registration = qj.existing_registration(tournament, request.user)
            if registration:
                tone, title, body = _done_context(registration)
                return self._render(request, 'done', tone=tone, done_title=title, done_body=body,
                                    hub_url=reverse('tournaments:tournament_hub', kwargs={'slug': tournament.slug}))
            mode = qj.quick_mode(tournament)
            if mode == 'full_form':  # quick sign-in done; the full form covers teams, fees and extra questions
                return redirect(reverse('tournaments:register', kwargs={'tournament_slug': tournament.slug}) + '?via=quick')
            if mode != 'quick':
                return self._render(request, mode)
            return self._join_step(request)
        if email_code.pending_email(request):
            return self._render(request, 'code', email=email_code.pending_email(request))
        return self._render(request, 'email')

    # ---------- actions ----------

    def post(self, request, token):
        if not self.link:
            return self._render(request, 'dead', status=404)
        action = request.POST.get('action', '')
        here = reverse('quick_join', kwargs={'token': self.link.token})

        if action == 'signout':
            logout(request)
            return redirect(here)
        if action == 'change_email':
            email_code.clear(request)
            return redirect(here)

        if not request.user.is_authenticated:
            try:
                if action == 'email':
                    email_code.start(request, request.POST.get('email', ''))
                    return redirect(here)
                if action == 'resend':
                    email_code.resend(request)
                    return self._render(request, 'code', email=email_code.pending_email(request), notice='New code sent.')
                if action == 'code':
                    email_code.verify(request, request.POST.get('code', ''), keep=request.POST.get('keep') == '1')
                    return redirect(here)
            except email_code.EmailCodeError as exc:
                error = ERRORS.get(exc.code, ERRORS['email_failed']).format(minutes=exc.minutes or 1)
                email = email_code.pending_email(request)
                if email and action in ('code', 'resend'):
                    return self._render(request, 'code', email=email, error=error)
                return self._render(request, 'email', error=error, email_value=request.POST.get('email', ''))
            return redirect(here)

        if action != 'join':
            return redirect(here)
        return self._post_join(request, here)

    def _post_join(self, request, here):
        tournament = self.link.tournament
        if qj.existing_registration(tournament, request.user):
            return redirect(here)
        if qj.quick_mode(tournament) != 'quick':
            return redirect(here)
        keep = {'posted': request.POST, 'messenger_value': request.POST.get('messenger', '')}
        if request.POST.get('consent') != 'on':
            return self._join_step(request, error=ERRORS['consent'], **keep)
        passport = qj.existing_passport(request.user, tournament.game)
        try:
            values = {} if passport else qj.clean_identity(qj.identity_fields(tournament.game, None, tournament), request.POST)
            qj.join(self.link, request.user, values, request.POST.get('messenger', ''))
        except qj.QuickJoinError as exc:
            field_errors = {k: ERRORS.get(v, v) for k, v in exc.field_errors.items()}
            message = '' if field_errors else (exc.detail if exc.code == 'not_eligible' and exc.detail
                                               else ERRORS.get(exc.code, "We couldn't register you. Try again."))
            return self._join_step(request, error=message, field_errors=field_errors, **keep)
        return redirect(here)
