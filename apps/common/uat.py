"""UAT helpers (owner acceptance testing). Only wired in by deltacrown.settings_uat / urls_uat."""
from __future__ import annotations

import base64
import hmac
import json
import re
import time
from html import escape

from django.conf import settings
from django.contrib.auth import get_user_model, login, logout
from django.core.mail.backends.base import BaseEmailBackend
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

CODE = re.compile(r'\b(\d{6})\b')


class FileEmailBackend(BaseEmailBackend):
    """Writes each email to the UAT outbox folder instead of sending it."""

    def send_messages(self, email_messages):
        settings.UAT_OUTBOX.mkdir(parents=True, exist_ok=True)
        for n, message in enumerate(email_messages):
            stamp = f"{time.time_ns()}-{n}"
            body = message.body or ''
            for alt, mime in getattr(message, 'alternatives', []) or []:
                if mime == 'text/html' and not body:
                    body = re.sub(r'<[^>]+>', ' ', alt)
            data = {'at': time.time(), 'to': list(message.to), 'subject': message.subject, 'body': body}
            (settings.UAT_OUTBOX / f"{stamp}.json").write_text(json.dumps(data), encoding='utf-8')
        return len(email_messages)


class AccessKeyMiddleware:
    """Everything needs the UAT access key (HTTP Basic, any user name)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        header = request.META.get('HTTP_AUTHORIZATION', '')
        if header.startswith('Basic '):
            try:
                _, _, key = base64.b64decode(header[6:]).decode('utf-8', 'replace').partition(':')
            except ValueError:
                key = ''
            if hmac.compare_digest(key.encode(), settings.UAT_ACCESS_KEY.encode()):
                return self.get_response(request)
        response = HttpResponse('OwnLobby UAT: enter the access key as the password (any user name).', status=401)
        response['WWW-Authenticate'] = 'Basic realm="OwnLobby UAT"'
        return response


def _page(title: str, body: str, refresh: int = 0) -> HttpResponse:
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ''
    return HttpResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">{meta}
<title>{escape(title)} · OwnLobby UAT</title><style>
body{{margin:0;background:#0d1117;color:#e6edf3;font:16px/1.5 system-ui,sans-serif}}main{{max-width:44rem;margin:0 auto;padding:1rem 1rem 3rem}}
h1{{font-size:1.5rem;margin:.5rem 0}}h2{{font-size:1rem;color:#8b949e;text-transform:uppercase;letter-spacing:.05em;margin:1.5rem 0 .5rem}}
a{{color:#7ee0a8}}.card{{background:#161b22;border:1px solid #30363d;border-radius:12px;padding:.8rem 1rem;margin:.5rem 0}}
.code{{font:800 2.2rem/1 ui-monospace,monospace;letter-spacing:.2em;color:#7ee0a8}}small,.muted{{color:#8b949e}}
.row{{display:flex;flex-wrap:wrap;gap:.5rem}}.btn{{display:inline-block;padding:.55rem .9rem;border-radius:10px;background:#21262d;border:1px solid #30363d;text-decoration:none;color:#e6edf3}}
.banner{{background:#3b2f00;border:1px solid #8a6d00;border-radius:12px;padding:.6rem 1rem;margin:.5rem 0}}pre{{white-space:pre-wrap;word-break:break-word}}
</style></head><body><main>
<div class="banner"><strong>UAT rehearsal.</strong> Synthetic data on this laptop only. Nothing here touches production.</div>
{body}</main></body></html>""")


def _identities():
    from apps.tournaments.management.commands.seed_uat import PLAYERS, ORGANIZER
    return [ORGANIZER] + PLAYERS


def console(request):
    from apps.tournaments.models import Tournament
    from apps.tournaments.models.join_link import TournamentJoinLink
    cups = Tournament.objects.filter(slug__startswith='uat-').order_by('slug')
    have = set(get_user_model().objects.values_list('email', flat=True))
    rows = ''
    for t in cups:
        link = TournamentJoinLink.objects.filter(tournament=t, revoked_at__isnull=True).order_by('-created_at').first()
        join = f'<a class="btn" href="{reverse("quick_join", kwargs={"token": link.token})}">Quick Join link</a>' if link else ''
        rows += (f'<div class="card"><strong>{escape(t.name)}</strong> <small>({t.get_status_display()})</small><div class="row" style="margin-top:.5rem">'
                 f'{join}<a class="btn" href="{reverse("toc:quick", kwargs={"slug": t.slug})}">Posts to share</a>'
                 f'<a class="btn" href="{reverse("toc:competition", kwargs={"slug": t.slug})}">Draw &amp; results</a>'
                 f'<a class="btn" href="{reverse("tournaments:detail", kwargs={"slug": t.slug})}">Public page</a></div></div>')
    people = ''.join(
        f'<div class="card row" style="justify-content:space-between;align-items:center"><span><strong>{escape(p["label"])}</strong><br>'
        f'<small>{escape(p["email"])} · {"has an account" if p["email"] in have else "new: sign up with the code"}</small></span>'
        f'<a class="btn" href="{reverse("uat_login_as", kwargs={"who": p["key"]})}?next=/__uat__/">Sign in as</a></div>'
        for p in _identities())
    body = f"""<h1>UAT console</h1>
<div class="row"><a class="btn" href="{reverse('uat_inbox')}">Sign-in codes (inbox)</a><a class="btn" href="{reverse('uat_guide')}">UAT guide</a>
<a class="btn" href="{reverse('uat_login_as', kwargs={'who': 'out'})}?next=/__uat__/">Sign out</a></div>
<h2>Tournaments</h2>{rows or '<p class="muted">Nothing seeded yet. Run the reset.</p>'}
<h2>People</h2><p class="muted">Use "Sign in as" for the organizer and for accounts that already exist. For a fresh sign-up or an email-code login, open the Quick Join link while signed out and read the code in the inbox.</p>{people}"""
    return _page('Console', body)


def inbox(request):
    outbox = settings.UAT_OUTBOX
    mails = []
    for path in sorted(outbox.glob('*.json'), reverse=True)[:30] if outbox.exists() else []:
        try:
            mails.append(json.loads(path.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            continue
    to = request.GET.get('to', '').strip().lower()
    if to:
        mails = [m for m in mails if any(to in a.lower() for a in m['to'])]
    cards = ''
    for m in mails:
        found = CODE.search(m['subject']) or CODE.search(m['body'])
        when = time.strftime('%H:%M:%S', time.localtime(m['at']))
        cards += (f'<div class="card"><small>{when} · to {escape(", ".join(m["to"]))}</small><br><strong>{escape(m["subject"])}</strong>'
                  + (f'<div class="code">{found.group(1)}</div>' if found else f'<pre>{escape(m["body"][:600])}</pre>') + '</div>')
    body = f"""<h1>Sign-in codes</h1><p class="muted">Newest first. This page refreshes itself. Codes work for 10 minutes.</p>
<form><input name="to" value="{escape(to)}" placeholder="filter by email" style="box-sizing:border-box;width:100%;padding:.6rem;border-radius:10px;border:1px solid #30363d;background:#0d1117;color:#e6edf3"></form>
{cards or '<p class="muted">No emails yet. Ask for a code on any sign-in page.</p>'}
<p><a href="{reverse('uat_console')}">&larr; Console</a></p>"""
    return _page('Inbox', body, refresh=3)


def guide(request):
    path = settings.UAT_DIR / 'UAT_GUIDE.md'
    text = path.read_text(encoding='utf-8') if path.exists() else 'The guide is written when the environment is seeded.'
    return _page('Guide', f'<h1>UAT guide</h1><pre>{escape(text)}</pre><p><a href="{reverse("uat_console")}">&larr; Console</a></p>')


def join(request, slug):
    """Short way to a cup's live Quick Join link (used by the launcher so each profile opens the join page)."""
    from apps.tournaments.models.join_link import TournamentJoinLink
    link = TournamentJoinLink.objects.filter(tournament__slug=slug, revoked_at__isnull=True).order_by('-created_at').first()
    return redirect(reverse('quick_join', kwargs={'token': link.token})) if link else HttpResponse('No join link for that cup.', status=404)


def login_as(request, who):
    nxt = request.GET.get('next', '/')
    if not url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        nxt = '/'
    if who == 'out':
        logout(request)
        return redirect(nxt)
    for person in _identities():
        if person['key'] == who:
            user = get_user_model().objects.filter(email__iexact=person['email']).first()
            if user:
                login(request, user, backend='apps.accounts.backends.EmailOrUsernameBackend')
                return redirect(nxt)
    return HttpResponse('That person does not exist yet (they sign up with the code).', status=404)
