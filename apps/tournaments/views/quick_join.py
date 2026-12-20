"""Quick Join page at /j/<token>/ (CL-02). Works for every game.

GET is read-only so Messenger's link preview never consumes or changes anything.
POST steps: email -> code -> join; each success redirects back to GET.
Tournaments that need more than a game ID (team, fee, required questions) still get the quick
sign-in, then hand over to the full registration form.
"""
from __future__ import annotations

import re
from urllib.parse import urlencode, quote, urlsplit

from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import translation
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache

from apps.accounts import email_code, oauth
from apps.accounts.remember import keep_fresh
from apps.common.display_time import to_site_time
from apps.tournaments.models import Registration
from apps.tournaments.services import duo_service as duo
from apps.tournaments.services import quick_join_service as qj
from apps.tournaments.services import passport_policy, quick_join_copy

TEMPLATE = 'tournaments/quick_join/page.html'
PENDING_LIKE = {Registration.PENDING, Registration.SUBMITTED, Registration.AUTO_APPROVED, Registration.NEEDS_REVIEW}
SEATED = [Registration.PENDING, Registration.PAYMENT_SUBMITTED, Registration.CONFIRMED]

STEPS = ['signin', 'join', 'done']
TRACK = {'email': 'signin', 'code': 'signin', 'invite': 'join'}  # Google or email code: both are one "Sign in" step


def _in_app(request) -> bool:
    return oauth.embedded_browser(request)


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
        'full': bool(capacity) and taken >= capacity,
        'percent': min(100, round(taken * 100 / capacity)) if capacity else 0,
        'start': to_site_time(tournament.tournament_start) if tournament.tournament_start else None,
        'game': tournament.game.display_name if tournament.game_id else '',
        'solo': tournament.participation_type == tournament.SOLO,
        'duo': duo.is_duo(tournament),
    }


def _done_context(registration, t):
    status = registration.status
    if status == Registration.CONFIRMED:
        return 'confirmed', t['done_confirmed'], t['done_confirmed_body']
    if status == Registration.WAITLISTED:
        return ('waitlisted', t['done_waitlisted'].format(n=registration.waitlist_position or '?'),
                t['done_waitlisted_body'])
    if status in PENDING_LIKE:
        return 'pending', t['done_pending'], t['done_pending_body']
    return 'other', t['done_other'], t['done_other_body'].format(status=registration.get_status_display())


def _say(request, key, **params):
    return quick_join_copy.COPY[quick_join_copy.language(request)][key].format(**params)


def _field_error(request, value):
    t = quick_join_copy.COPY[quick_join_copy.language(request)]
    return t['bad_choice'] if value == 'Pick one from the list.' else t.get(value, value)


@method_decorator(never_cache, name='dispatch')
class QuickJoinView(View):

    def dispatch(self, request, *args, **kwargs):
        self.link = qj.resolve_link(kwargs.get('token', ''))
        return super().dispatch(request, *args, **kwargs)

    # ---------- rendering ----------

    def _render(self, request, step, *, status=200, **extra):
        link = self.link
        lang = quick_join_copy.language(request)
        t = dict(quick_join_copy.COPY[lang])
        ctx = {'step': step, 'link': link, 'in_app': _in_app(request), 'platform': _platform(request),
               'lang': lang, 'other_lang': 'en' if lang == 'bn' else 'bn', 't': t}
        if link:
            tournament = link.tournament
            here = reverse('quick_join', kwargs={'token': link.token})
            self_url = request.build_absolute_uri(here)
            handoff_params = {}
            if request.GET.get('lang') in ('bn', 'en') or request.COOKIES.get('qj_lang') in ('bn', 'en'):
                handoff_params['lang'] = lang
            if duo.is_duo(tournament):
                pair = request.GET.get('pair') or request.session.get('qj_pair')
                if pair:
                    handoff_params['pair'] = pair[:300]
            handoff_path = here + ('?' + urlencode(handoff_params) if handoff_params else '')
            handoff_url = request.build_absolute_uri(handoff_path)
            intent = 'intent://' + handoff_url.split('://', 1)[-1] + (
                '#Intent;scheme=' + urlsplit(handoff_url).scheme + ';package=com.android.chrome;'
                'S.browser_fallback_url=' + quote(handoff_url, safe='') + ';end'
            )
            current = STEPS.index(TRACK.get(step, step)) if TRACK.get(step, step) in STEPS else None
            t['keep'] = t['keep'].format(days=settings.REMEMBER_DEVICE_DAYS)
            t['invite_lead'] = t['invite_lead'].format(days=duo.INVITE_DAYS)
            t['join_title'] = t['join_title'].format(game=tournament.game.display_name if tournament.game_id else '')
            ctx.update({
                'tournament': tournament,
                'facts': _facts(tournament),
                'hero_image': _hero_image(tournament),
                'self_url': self_url,
                'steps': [{'label': t['s_' + k],
                           'state': 'done' if i < current else ('now' if i == current else 'next')}
                          for i, k in enumerate(STEPS)] if current is not None else [],
                'step_number': (current or 0) + 1,
                'step_label': t['s_' + STEPS[current or 0]],
                'thumb': (tournament.thumbnail_image.url if tournament.thumbnail_image else ''),
                'chrome_intent': intent,
                'handoff_url': handoff_url,
                'google_enabled': bool(getattr(settings, 'QUICK_JOIN_GOOGLE', False) and settings.GOOGLE_OAUTH_CLIENT_ID),
                'google_url': reverse('account:google_login') + '?' + urlencode({'next': handoff_path}, safe='/'),
                'password_url': reverse('account:login') + '?' + urlencode({'next': handoff_path}, safe='/'),
            })
        ctx.update(extra)
        if step == 'email' and request.GET.get('google_retry') == '1':
            ctx.setdefault('error', t['google_retry'])
        if step == 'code':
            domain = (ctx.get('email') or '').rsplit('@', 1)[-1].lower()
            ctx.update(resend_in=email_code.resend_wait(request), mail_app=MAIL_APPS.get(domain))
        with translation.override(lang):  # weekday and month names
            response = render(request, TEMPLATE, ctx, status=status)
        if request.GET.get('lang') == lang:
            response.set_cookie('qj_lang', lang, max_age=31536000, samesite='Lax', secure=request.is_secure())
        return response

    def _join_step(self, request, **extra):
        tournament = self.link.tournament
        passport = qj.existing_passport(request.user, tournament.game)
        fields = passport_policy.open_fields(tournament, passport)
        extra.setdefault('messenger_state', qj.messenger_state(tournament))
        posted = extra.pop('posted', None)
        if posted is not None:
            for f in fields:
                if not f.locked:
                    f.value = posted.get(f.name, '')
        lang = quick_join_copy.language(request)
        for f in fields:
            f.guide = quick_join_copy.field_help(tournament.game, f.name, lang)
        asked = [f for f in fields if not f.locked]
        errors = extra.get('field_errors') or {}
        optional = [f for f in asked if not f.required]
        extra.update(main_fields=[f for f in asked if f.required], optional_fields=optional,
                     extras_open=bool(extra.get('messenger_value') or any(f.value or f.name in errors for f in optional)))
        is_duo = duo.is_duo(tournament)
        if is_duo:
            extra.setdefault('pair_captain', self._pair_captain(request))
        return self._render(request, 'join', fields=fields, passport=passport, duo=is_duo,
                            self_reported=not passport and not passport_policy.passport_required(tournament),
                            locked_values=[f for f in fields if f.locked and f.value], **extra)

    def _pair_captain(self, request) -> str:
        """Name of the player whose partner link this visitor followed ('' when none or no longer valid)."""
        captain = duo.read_invite(request.session.get('qj_pair', ''))
        if captain is None or captain.pk == request.user.pk:
            request.session.pop('qj_pair', None)
            return ''
        passport = qj.existing_passport(captain, self.link.tournament.game)
        return (passport.in_game_name or passport.ign) if passport else captain.username

    def get(self, request, token):
        if not self.link:
            return self._render(request, 'dead', status=404)
        tournament = self.link.tournament
        if request.GET.get('pair') and duo.is_duo(tournament):  # kept in the session so sign-in can't lose it
            request.session['qj_pair'] = request.GET['pair'][:300]
        if request.user.is_authenticated:
            keep_fresh(request)
            registration = qj.existing_registration(tournament, request.user)
            if registration:
                tone, title, body = _done_context(registration, quick_join_copy.COPY[quick_join_copy.language(request)])
                return self._render(request, 'done', tone=tone, done_title=title, done_body=body,
                                    duo_pair=duo.pair_name(registration) if registration.partner_id else '',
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
                    return self._render(request, 'code', email=email_code.pending_email(request),
                                        notice=_say(request, 'code_sent'))
                if action == 'code':
                    email_code.verify(request, request.POST.get('code', ''), keep=request.POST.get('keep') == '1')
                    return redirect(here)
            except email_code.EmailCodeError as exc:
                key = exc.code if exc.code in quick_join_copy.COPY['en'] else 'email_failed'
                error = _say(request, key, minutes=exc.minutes or 1, hint=exc.hint)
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
            return self._join_step(request, error=_say(request, 'consent'), **keep)
        passport = qj.existing_passport(request.user, tournament.game)
        try:
            values = qj.clean_identity(passport_policy.open_fields(tournament, passport), request.POST)
            if duo.is_duo(tournament):
                return self._post_duo(request, here, values, passport)
            qj.join(self.link, request.user, values, request.POST.get('messenger', ''),
                    waitlist=request.POST.get('waitlist_ack') == '1')
        except duo.DuoError as exc:
            if exc.code == 'already_in':
                return redirect(here)
            code = exc.code if exc.code in quick_join_copy.COPY['en'] else 'already_in'
            return self._join_step(request, error=exc.detail or _say(request, code), **keep)
        except qj.QuickJoinError as exc:
            field_errors = {k: _field_error(request, v) for k, v in exc.field_errors.items()}
            code = exc.code if exc.code in quick_join_copy.COPY['en'] else 'generic'
            message = '' if field_errors else (exc.detail if exc.code == 'not_eligible' and exc.detail
                                               else _say(request, code))
            return self._join_step(request, error=message, field_errors=field_errors, **keep)
        return redirect(here)

    def _post_duo(self, request, here, values, passport):
        """Duo entry: follow a partner link, ask the organizer for a partner, or make a link for one's own partner."""
        link, user = self.link, request.user
        messenger = request.POST.get('messenger', '')
        waitlist = request.POST.get('waitlist_ack') == '1'
        token = request.session.get('qj_pair', '')
        if token and self._pair_captain(request):
            duo.accept_invite(link, token, user, {}, values, messenger, waitlist=waitlist)
            request.session.pop('qj_pair', None)
            return redirect(here)
        mode = request.POST.get('duo_mode', '')
        if mode == 'need':
            qj.join(link, user, values, messenger, extra={'duo': duo.NEED_PARTNER}, waitlist=waitlist)
            return redirect(here)
        if mode != 'invite':
            raise duo.DuoError('mode', 'Choose: I have a partner, or I need a partner.')
        qj.ensure_passport(user, link.tournament.game, {**qj.fixed_values(link.tournament), **values})
        url = request.build_absolute_uri(here) + '?pair=' + duo.invite_token(user, waitlist=waitlist)
        text = f'Join me as my duo partner in {link.tournament.name} on OwnLobby: {url}'
        return self._render(request, 'invite', invite_url=url, invite_text=text, invite_days=duo.INVITE_DAYS)
