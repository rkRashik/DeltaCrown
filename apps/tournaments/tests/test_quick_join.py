"""Quick Join (CL-02): link lifecycle, email-code auth, minimal registration, integrity."""
import secrets
import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import EmailOTP, PendingSignup
from apps.games.models import GamePlayerIdentityConfig
from apps.games.models.game import Game
from apps.tournaments.models import Registration, Tournament
from apps.tournaments.models.join_link import TournamentJoinLink
from apps.tournaments.services import quick_join_service as qj
from apps.user_profile.models import GameProfile

PW = secrets.token_urlsafe(16)  # generated per run: no credential-like literals in the repo

User = get_user_model()
MESSENGER_UA = 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 [FB_IAB/MESSENGER;FBAV/450.0;]'


@pytest.fixture(autouse=True)
def _clear_rate_limits():
    cache.clear()
    yield
    cache.clear()


def _game(slug='efootball', konami_required=False):
    game = Game.objects.create(
        name=f'eFootball {slug}', slug=slug, display_name='eFootball', short_code=slug[:8].upper(),
        category='SPORTS', game_type='SOLO',
    )
    rows = [
        dict(field_name='user_id', display_name='User ID', is_required=True, is_immutable=True,
             validation_regex=r'^[A-Z]{4}-\d{3}-\d{3}-\d{3}$', validation_error_message='Must be format: XXXX-XXX-XXX-XXX',
             max_length=19, order=2),
        dict(field_name='username', display_name='Username', is_required=False, max_length=32, order=3),
        dict(field_name='platform', display_name='Platform', field_type='SELECT', is_required=True, order=6),
    ]
    if konami_required:
        rows.append(dict(field_name='konami_id', display_name='Konami ID', is_required=True, is_immutable=True,
                         max_length=64, order=1))
    for row in rows:
        GamePlayerIdentityConfig.objects.create(game=game, **row)
    return game


def _tournament(game, organizer, **kw):
    now = timezone.now()
    defaults = dict(
        name='Community Cup', slug=f'community-cup-{int(now.timestamp() * 1e6)}', description='x',
        game=game, organizer=organizer, format='single_elimination', participation_type=Tournament.SOLO,
        min_participants=2, max_participants=8, status=Tournament.REGISTRATION_OPEN,
        registration_start=now - timedelta(days=1), registration_end=now + timedelta(days=5),
        tournament_start=now + timedelta(days=7), platform=Tournament.MOBILE,
    )
    defaults.update(kw)
    return Tournament.objects.create(**defaults)


@pytest.fixture
def world(db):
    organizer = User.objects.create_user(username='qj_org', email='qj_org@example.com', password='x')
    game = _game()
    tournament = _tournament(game, organizer)
    link = TournamentJoinLink.objects.create(tournament=tournament, label='Messenger group', created_by=organizer)
    return organizer, game, tournament, link


def _url(link):
    return reverse('quick_join', kwargs={'token': link.token})


def _sign_up_by_code(client, link, email, mailoutbox):
    client.post(_url(link), {'action': 'email', 'email': email})
    code = mailoutbox[-1].subject.rsplit(' ', 1)[-1]
    return client.post(_url(link), {'action': 'code', 'code': code})


def _join(client, link, user_id='ABCD-123-456-789', ign='rk10', **extra):
    data = {'action': 'join', 'user_id': user_id, 'username': ign, 'consent': 'on', **extra}
    return client.post(_url(link), data)


# ---------- link lifecycle & preview ----------

def test_preview_get_writes_nothing(world):
    _, _, tournament, link = world
    before = (PendingSignup.objects.count(), EmailOTP.objects.count(), Registration.objects.count())
    resp = Client(HTTP_USER_AGENT='facebookexternalhit/1.1').get(_url(link))
    assert resp.status_code == 200
    html = resp.content.decode()
    assert f'<meta property="og:title" content="{tournament.name}">' in html
    assert 'noindex' in html
    assert (PendingSignup.objects.count(), EmailOTP.objects.count(), Registration.objects.count()) == before
    link.refresh_from_db()
    assert link.join_count == 0


@pytest.mark.parametrize('mutate', ['revoke', 'expire', 'unknown'])
def test_dead_links_are_friendly_404(world, mutate):
    _, _, _, link = world
    url = _url(link)
    if mutate == 'revoke':
        link.revoke()
    elif mutate == 'expire':
        link.expires_at = timezone.now() - timedelta(minutes=1)
        link.save(update_fields=['expires_at'])
    else:
        url = reverse('quick_join', kwargs={'token': 'nope-nope'})
    resp = Client().get(url)
    assert resp.status_code == 404
    assert "This link doesn't work" in resp.content.decode()
    # POSTs on a dead link do nothing either
    assert Client().post(url, {'action': 'email', 'email': 'x@example.com'}).status_code == 404
    assert not PendingSignup.objects.exists()


# ---------- email-code auth ----------

def test_new_player_signs_up_by_code_without_password(world, mailoutbox):
    _, _, _, link = world
    client = Client()
    resp = _sign_up_by_code(client, link, 'New.Player@Example.com', mailoutbox)
    assert resp.status_code == 302
    user = User.objects.get(email='new.player@example.com')
    assert user.is_verified and user.is_active
    assert not user.has_usable_password()
    assert client.session.get('_auth_user_id') == str(user.id)
    assert 'action" value="join"' in client.get(_url(link)).content.decode()


def test_existing_verified_player_signs_in_by_code(world, mailoutbox):
    _, _, _, link = world
    user = User.objects.create_user(username='veteran', email='vet@example.com', password=PW)
    user.mark_email_verified()
    client = Client()
    _sign_up_by_code(client, link, 'vet@example.com', mailoutbox)
    assert client.session.get('_auth_user_id') == str(user.id)
    assert User.objects.filter(email__iexact='vet@example.com').count() == 1
    user.refresh_from_db()
    assert user.check_password(PW)  # verified accounts keep their password


def test_unverified_account_loses_unproven_password_on_code_sign_in(world, mailoutbox):
    _, _, _, link = world
    planted = User.objects.create_user(username='planted', email='owner@example.com', password=secrets.token_urlsafe(16))
    client = Client()
    _sign_up_by_code(client, link, 'owner@example.com', mailoutbox)
    planted.refresh_from_db()
    assert planted.is_verified
    assert not planted.has_usable_password()


def test_disabled_account_gets_no_code(world, mailoutbox):
    _, _, _, link = world
    User.objects.create_user(username='gone', email='gone@example.com', password='x', is_active=False)
    resp = Client().post(_url(link), {'action': 'email', 'email': 'gone@example.com'})
    assert resp.status_code == 200
    assert not EmailOTP.objects.exists() and not mailoutbox


def test_wrong_login_codes_never_delete_an_account(world, mailoutbox):
    _, _, _, link = world
    user = User.objects.create_user(username='legacy', email='legacy@example.com', password='x')  # unverified
    client = Client()
    client.post(_url(link), {'action': 'email', 'email': 'legacy@example.com'})
    for _ in range(EmailOTP.MAX_ATTEMPTS):
        client.post(_url(link), {'action': 'code', 'code': '000000'})
    assert User.objects.filter(pk=user.pk).exists()
    assert client.session.get('_auth_user_id') is None


def test_stale_pending_signup_is_replaced_not_reused(world, mailoutbox):
    _, _, _, link = world
    PendingSignup.objects.create(email='fresh@example.com', username='someone', password_hash='pbkdf2_sha256$x$y$z')
    client = Client()
    _sign_up_by_code(client, link, 'fresh@example.com', mailoutbox)
    user = User.objects.get(email='fresh@example.com')
    assert not user.has_usable_password()


# ---------- joining ----------

def _signed_in(email='p1@example.com', username='p1'):
    user = User.objects.create_user(username=username, email=email, password='x')
    user.mark_email_verified()
    client = Client()
    client.force_login(user)
    return user, client


def test_join_creates_passport_and_pending_registration(world):
    _, game, tournament, link = world
    user, client = _signed_in()
    resp = _join(client, link, user_id='abcd 123 456 789', messenger='Rk Player')
    assert resp.status_code == 302
    reg = Registration.objects.get(tournament=tournament, user=user)
    assert reg.status == Registration.PENDING
    assert reg.registration_data['source'] == 'quick_join'
    assert reg.registration_data['game_id'] == 'ABCD-123-456-789'  # normalized to the in-game format
    assert reg.registration_data['messenger_name'] == 'Rk Player'
    passport = GameProfile.objects.get(user=user, game=game)
    assert passport.metadata['platform'] == 'MOBILE' and passport.in_game_name == 'rk10'
    assert reg.registration_data['ign'] == 'rk10'
    link.refresh_from_db()
    assert link.join_count == 1
    done = client.get(_url(link)).content.decode()
    assert reverse('tournaments:tournament_hub', kwargs={'slug': tournament.slug}) in done


def test_repeat_join_is_idempotent(world):
    _, _, tournament, link = world
    user, client = _signed_in()
    _join(client, link)
    _join(client, link)
    assert Registration.objects.filter(tournament=tournament, user=user).count() == 1
    link.refresh_from_db()
    assert link.join_count == 1


def test_join_requires_consent_and_valid_id(world):
    _, _, tournament, link = world
    user, client = _signed_in()
    resp = _join(client, link, consent='')
    assert resp.status_code == 200 and not Registration.objects.exists()
    resp = client.post(_url(link), {'action': 'join', 'user_id': 'not-an-id', 'username': 'x', 'consent': 'on'})
    assert resp.status_code == 200 and 'XXXX-XXX-XXX-XXX' in resp.content.decode()
    assert not Registration.objects.exists()


def test_existing_passport_is_reused_not_edited(world):
    _, game, tournament, link = world
    user, client = _signed_in()
    qj.ensure_passport(user, game, {'user_id': 'WXYZ-111-222-333', 'username': 'orig', 'platform': 'MOBILE'})
    _join(client, link, user_id='ABCD-123-456-789', ign='changed')
    reg = Registration.objects.get(tournament=tournament, user=user)
    assert reg.registration_data['game_id'] == 'WXYZ-111-222-333'
    assert reg.registration_data['ign'] == 'orig'
    assert GameProfile.objects.get(user=user, game=game).metadata['username'] == 'orig'


def test_game_id_already_linked_to_another_account(world):
    _, game, tournament, link = world
    other, _ = _signed_in('other@example.com', 'other')
    qj.ensure_passport(other, game, {'user_id': 'ABCD-123-456-789', 'username': 'o', 'platform': 'MOBILE'})
    user, client = _signed_in()
    resp = _join(client, link)
    assert resp.status_code == 200
    assert not Registration.objects.filter(user=user).exists()


def test_full_tournament_waitlists_with_position(world):
    organizer, game, _, _ = world
    tournament = _tournament(game, organizer, max_participants=2, slug='tiny-cup')
    link = TournamentJoinLink.objects.create(tournament=tournament)
    for i in range(3):
        user, client = _signed_in(f'w{i}@example.com', f'w{i}')
        _join(client, link, user_id=f'ABCD-123-456-78{i}', ign=f'w{i}')
    last = Registration.objects.get(tournament=tournament, user__username='w2')
    assert last.status == Registration.WAITLISTED and last.waitlist_position == 1
    assert 'Waitlist #1' in client.get(_url(link)).content.decode()


def test_konami_id_is_asked_only_when_the_game_requires_it(db):
    organizer = User.objects.create_user(username='org2', email='org2@example.com', password='x')
    game = _game(slug='efootball-k', konami_required=True)
    link = TournamentJoinLink.objects.create(tournament=_tournament(game, organizer, slug='k-cup'))
    _, client = _signed_in()
    assert 'name="konami_id"' in client.get(_url(link)).content.decode()


@pytest.mark.parametrize('kind', ['paid', 'team', 'closed'])
def test_quick_join_falls_back_instead_of_bypassing_rules(world, kind):
    organizer, game, _, _ = world
    extra = {
        'paid': dict(has_entry_fee=True, entry_fee_amount=Decimal('50')),
        'team': dict(participation_type=Tournament.TEAM),
        'closed': dict(status=Tournament.REGISTRATION_CLOSED),
    }[kind]
    tournament = _tournament(game, organizer, slug=f'rule-{kind}', **extra)
    link = TournamentJoinLink.objects.create(tournament=tournament)
    user, client = _signed_in()
    _join(client, link)
    assert not Registration.objects.filter(user=user).exists()
    resp = client.get(_url(link))
    if kind == 'closed':
        assert 'Registration closed' in resp.content.decode()
    else:  # quick sign-in done; teams, fees and extra questions finish on the full form
        assert resp.status_code == 302
        assert resp['Location'] == reverse('tournaments:register', kwargs={'tournament_slug': tournament.slug}) + '?via=quick'


def test_messenger_name_is_not_on_public_pages(world):
    _, _, tournament, link = world
    user, client = _signed_in()
    _join(client, link, messenger='Secret Messenger Handle')
    page = Client().get(reverse('tournaments:detail', kwargs={'slug': tournament.slug}))
    assert 'Secret Messenger Handle' not in page.content.decode()


# ---------- in-app browsers ----------

def test_google_leads_in_browsers_and_hands_off_in_messenger(world, settings):
    _, _, _, link = world
    settings.GOOGLE_OAUTH_CLIENT_ID = ''
    assert 'Google' not in Client().get(_url(link)).content.decode()  # no client configured: email code only
    settings.QUICK_JOIN_GOOGLE = True
    settings.GOOGLE_OAUTH_CLIENT_ID = 'id'
    html = Client(HTTP_USER_AGENT=MESSENGER_UA).get(_url(link)).content.decode()
    assert 'Open in browser' in html and 'intent://' in html  # Google blocks embedded webviews
    assert 'Continue with Google' not in html
    html = Client().get(_url(link)).content.decode()
    assert html.index('Continue with Google') < html.index('name="email"')  # primary, email code is the fallback
    assert 'next=' + _url(link) in html  # the tournament survives the Google round trip
    settings.QUICK_JOIN_GOOGLE = False
    assert 'Continue with Google' not in Client().get(_url(link)).content.decode()


# ---------- concurrency ----------

@pytest.mark.django_db(transaction=True)
def test_concurrent_last_seat_goes_to_exactly_one_player():
    organizer = User.objects.create_user(username='c_org', email='c_org@example.com', password='x')
    game = _game(slug='efootball-c')
    tournament = _tournament(game, organizer, max_participants=2, slug='race-cup')
    link = TournamentJoinLink.objects.create(tournament=tournament)
    filler = User.objects.create_user(username='filler', email='filler@example.com', password='x')
    qj.join(link, filler, {'user_id': 'FILL-000-000-000', 'username': 'filler'})
    racers = [User.objects.create_user(username=f'r{i}', email=f'r{i}@example.com', password='x') for i in range(2)]
    barrier = threading.Barrier(2)
    errors = []

    def race(i):
        try:
            barrier.wait()
            qj.join(link, racers[i], {'user_id': f'RACE-000-000-00{i}', 'username': f'r{i}'})
        except Exception as exc:  # pragma: no cover - surfaced below
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=race, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    statuses = sorted(Registration.objects.filter(user__in=racers).values_list('status', flat=True))
    assert statuses == [Registration.PENDING, Registration.WAITLISTED]


# ---------- any game ----------

def _select_game(slug='pubgm-x'):
    from apps.user_profile.models import GameChoiceConfig
    game = Game.objects.create(name=f'Game {slug}', slug=slug, display_name='PUBG Mobile', short_code=slug[:8].upper(),
                               category='BR', game_type='SOLO')
    GamePlayerIdentityConfig.objects.create(game=game, field_name='player_id', display_name='Player ID', is_required=True,
                                            validation_regex=r'^\d{9,12}$', max_length=12, order=1)
    GamePlayerIdentityConfig.objects.create(game=game, field_name='ign', display_name='IGN', is_required=False, order=2)
    GamePlayerIdentityConfig.objects.create(game=game, field_name='server', display_name='Server', field_type='SELECT',
                                            is_required=True, order=3)
    GameChoiceConfig.objects.create(game=game, server_choices=[{'value': 'SA', 'label': 'South Asia'},
                                                               {'value': 'SEA', 'label': 'Southeast Asia'}])
    return game


def test_any_game_asks_its_own_fields_with_dropdowns(db):
    organizer = User.objects.create_user(username='org3', email='org3@example.com', password='x')
    game = _select_game()
    tournament = _tournament(game, organizer, slug='pubg-cup')
    link = TournamentJoinLink.objects.create(tournament=tournament)
    user, client = _signed_in()
    html = client.get(_url(link)).content.decode()
    assert 'name="player_id"' in html and '<select' in html and 'South Asia' in html
    resp = client.post(_url(link), {'action': 'join', 'player_id': '123456789', 'ign': 'ace', 'server': 'MARS', 'consent': 'on'})
    assert resp.status_code == 200 and not Registration.objects.exists()
    client.post(_url(link), {'action': 'join', 'player_id': '123456789', 'ign': 'ace', 'server': 'SA', 'consent': 'on'})
    reg = Registration.objects.get(tournament=tournament, user=user)
    assert reg.registration_data['game_id'] == '123456789' and reg.registration_data['ign'] == 'ace'
    assert GameProfile.objects.get(user=user, game=game).metadata['server'] == 'SA'


def test_platform_comes_from_the_tournament(world):
    organizer, game, _, _ = world
    tournament = _tournament(game, organizer, slug='pc-cup', platform=Tournament.PC)
    link = TournamentJoinLink.objects.create(tournament=tournament)
    user, client = _signed_in()
    assert 'name="platform"' not in client.get(_url(link)).content.decode()
    _join(client, link)
    assert GameProfile.objects.get(user=user, game=game).metadata['platform'] == 'PC'


# ---------- organizer registration methods ----------

def _register_url(tournament, via=''):
    return reverse('tournaments:register', kwargs={'tournament_slug': tournament.slug}) + (f'?via={via}' if via else '')


def test_quick_default_sends_register_button_to_the_join_link(world):
    from apps.tournaments.services import registration_method as rm
    organizer, _, tournament, old = world
    rm.set_method(tournament, organizer, quick=True, form=True, default=rm.QUICK)
    old.refresh_from_db()
    link = rm.active_link(tournament)
    assert link and link.pk == old.pk  # keeps the link already shared
    resp = Client().get(_register_url(tournament))  # anonymous: no login wall
    assert resp.status_code == 302 and resp['Location'] == _url(link)
    # the form keeps its own link while Quick Join is the default
    assert reverse('account:login') in Client().get(_register_url(tournament, 'form'))['Location']
    rm.set_method(tournament, organizer, quick=True, form=True, default=rm.QUICK, new_link=True)
    old.refresh_from_db()
    assert old.revoked_at and rm.active_link(tournament).pk != old.pk
    rm.set_method(tournament, organizer, form=True, default=rm.FORM)
    assert rm.active_link(tournament) is None  # turning Quick Join off stops its links
    assert reverse('account:login') in Client().get(_register_url(tournament))['Location']


def test_methods_combine_and_default_must_be_on(world):
    from apps.tournaments.services import registration_method as rm
    organizer, _, tournament, _ = world
    with pytest.raises(ValueError):
        rm.set_method(tournament, organizer, default=rm.FORM)  # nothing on
    with pytest.raises(ValueError):
        rm.set_method(tournament, organizer, quick=True, default=rm.FORM)  # default is off
    url = 'https://forms.gle/AbC123'
    rm.set_method(tournament, organizer, quick=True, form=True, google_form=True, google_form_url=url, default=rm.GOOGLE_FORM)
    method = rm.get_method(Tournament.objects.get(pk=tournament.pk))
    assert method == {'quick': True, 'form': True, 'google_form': True, 'default': 'google_form', 'google_form_url': url}
    assert Client().get(_register_url(tournament))['Location'] == url
    assert reverse('account:login') in Client().get(_register_url(tournament, 'form'))['Location']
    assert rm.active_link(tournament) is not None  # Quick Join link stays live next to the Google Form


def test_form_link_falls_back_to_default_when_form_is_off(world):
    from apps.tournaments.services import registration_method as rm
    organizer, _, tournament, _ = world
    rm.set_method(tournament, organizer, quick=True, default=rm.QUICK)
    assert Client().get(_register_url(tournament, 'form'))['Location'] == _url(rm.active_link(tournament))


def test_first_shape_config_still_reads(world):
    from apps.tournaments.services import registration_method as rm
    _, _, tournament, _ = world
    tournament.config = {'registration_method': {'mode': 'google_form', 'google_form_url': 'https://forms.gle/x'}}
    assert rm.get_method(tournament)['default'] == 'google_form' and rm.get_method(tournament)['google_form']
    tournament.config = {}
    assert rm.get_method(tournament) == {'quick': False, 'form': True, 'google_form': False, 'default': 'form', 'google_form_url': ''}


def test_google_form_only_accepts_google_forms(world):
    from apps.tournaments.services import registration_method as rm
    organizer, _, tournament, _ = world
    for bad in ('http://forms.gle/abc', 'https://evil.example/forms/x', 'https://docs.google.com/spreadsheets/d/1', ''):
        with pytest.raises(ValueError):
            rm.set_method(tournament, organizer, google_form=True, google_form_url=bad, default=rm.GOOGLE_FORM)
    # a bad link on a method that is off is dropped, never stored
    rm.set_method(tournament, organizer, form=True, google_form_url='https://evil.example/x', default=rm.FORM)
    assert rm.get_method(Tournament.objects.get(pk=tournament.pk))['google_form_url'] == ''


def test_quick_on_team_tournament_keeps_the_full_form(world):
    from apps.tournaments.services import registration_method as rm
    organizer, game, _, _ = world
    tournament = _tournament(game, organizer, slug='team-cup', participation_type=Tournament.TEAM)
    rm.set_method(tournament, organizer, quick=True, default=rm.QUICK)
    assert rm.entry_redirect(tournament) is None  # register page stays the full form, no redirect loop
    assert rm.entry_redirect(tournament, 'quick') is None


def test_organizer_page_saves_methods(world):
    organizer, _, tournament, _ = world
    client = Client()
    client.force_login(organizer)
    page = reverse('toc:registration_method', kwargs={'slug': tournament.slug})
    assert client.get(page).status_code == 200
    resp = client.post(page, {'quick': 'on', 'form': 'on', 'default': 'quick', 'google_form_url': ''})
    assert resp.status_code == 302
    tournament.refresh_from_db()
    assert tournament.config['registration_method']['default'] == 'quick'
    html = client.get(page).content.decode()
    assert '/j/' in html and '?via=form' in html
    resp = client.post(page, {'form': 'on', 'default': 'quick'})
    assert resp.status_code == 200 and 'must open a method that is on' in resp.content.decode()
    outsider = User.objects.create_user(username='nosy', email='nosy@example.com', password='x')
    client.force_login(outsider)
    assert client.get(page).status_code == 404
