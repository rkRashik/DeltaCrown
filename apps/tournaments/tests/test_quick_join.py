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
def _english_copy(settings):
    settings.QUICK_JOIN_LANG = 'en'  # the assertions read English; Bangla-first has its own test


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


def _sign_up_by_code(client, link, email, mailoutbox, keep=False):
    client.post(_url(link), {'action': 'email', 'email': email})
    code = mailoutbox[-1].subject.rsplit(' ', 1)[-1]
    return client.post(_url(link), {'action': 'code', 'code': code, **({'keep': '1'} if keep else {})})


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


def test_new_player_creates_one_passport_when_joining(world, mailoutbox):
    _, game, tournament, link = world
    client = Client()
    email = 'new-entrant@example.test'
    assert _sign_up_by_code(client, link, email, mailoutbox).status_code == 302
    player = User.objects.get(email=email)
    assert not GameProfile.objects.filter(user=player, game=game).exists()

    assert _join(client, link).status_code == 302
    _join(client, link)

    assert GameProfile.objects.filter(user=player, game=game).count() == 1
    assert Registration.objects.filter(tournament=tournament, user=player).count() == 1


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


def test_standard_registration_reuses_passport_when_joining_across_channels(world):
    _, game, tournament, link = world
    player, client = _signed_in()
    assert not GameProfile.objects.filter(user=player, game=game).exists()
    submit_passport = client.post(reverse('user_profile:passport_create'), {
        'game_id': game.pk,
        'metadata': {'user_id': 'WXYZ-111-222-333', 'username': 'standard', 'platform': 'MOBILE'},
        'visibility': 'PUBLIC',
    }, content_type='application/json')
    assert submit_passport.status_code in {200, 201}, submit_passport.content
    passport = GameProfile.objects.get(user=player, game=game)

    registration_url = reverse('tournaments:register', kwargs={'slug': tournament.slug})
    response = client.post(registration_url + '?via=form', {
        'game_id': 'WXYZ-111-222-333', 'terms_agreed': 'on', 'phone': '01700000000',
    })
    assert response.status_code == 302
    _join(client, link)
    assert Registration.objects.filter(tournament=tournament, user=player).count() == 1
    assert GameProfile.objects.get(user=player, game=game).pk == passport.pk
    passport.refresh_from_db()
    assert passport.metadata['user_id'] == 'WXYZ-111-222-333'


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
        _join(client, link, user_id=f'ABCD-123-456-78{i}', ign=f'w{i}', **({'waitlist_ack': '1'} if i == 2 else {}))
    last = Registration.objects.get(tournament=tournament, user__username='w2')
    assert last.status == Registration.WAITLISTED and last.waitlist_position == 1
    assert 'Waitlist #1' in client.get(_url(link)).content.decode()


def test_a_page_opened_before_the_event_filled_never_queues_anyone(world):
    organizer, game, _, _ = world
    tournament = _tournament(game, organizer, max_participants=2, slug='stale-cup')
    link = TournamentJoinLink.objects.create(tournament=tournament)
    late, late_client = _signed_in('late@example.com', 'late')
    assert 'waitlist_ack' not in late_client.get(_url(link)).content.decode()  # there was still room when they looked
    for i in range(2):
        _, client = _signed_in(f's{i}@example.com', f's{i}')
        _join(client, link, user_id=f'ABCD-123-456-78{i}', ign=f's{i}')

    response = _join(late_client, link, user_id='LATE-123-456-789', ign='late')
    page = response.content.decode()
    assert response.status_code == 200 and 'you have not been entered' in page
    assert 'name="waitlist_ack" value="1"' in page and 'Join the waitlist' in page
    assert not Registration.objects.filter(tournament=tournament, user=late).exists()

    _join(late_client, link, user_id='LATE-123-456-789', ign='late', waitlist_ack='1')  # now they chose it
    assert Registration.objects.get(tournament=tournament, user=late).status == Registration.WAITLISTED
    _join(late_client, link, user_id='LATE-123-456-789', ign='late', waitlist_ack='1')  # a second submit adds nothing
    assert Registration.objects.filter(tournament=tournament, user=late).count() == 1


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
    # Both racers saw a free seat, so neither has agreed to a waitlist place.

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
    assert [getattr(exc, 'code', exc) for exc in errors] == ['waitlist_confirm']  # the loser is asked, not queued
    statuses = list(Registration.objects.filter(user__in=racers).values_list('status', flat=True))
    assert statuses == [Registration.PENDING]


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


# ---------- mobile sign-in UX: paste, autofill, persistence, recovery ----------

IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 [FBAN/FBIOS;FBAV/450.0]'
ANDROID = 'Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 Mobile Safari/537.36 [FB_IAB/FB4A;FBAV/450.0]'


@pytest.mark.parametrize('typed', [lambda c: c, lambda c: f'{c[:3]} {c[3:]}', lambda c: f'Code: {c[:3]}-{c[3:]}', lambda c: '  ' + c + chr(10)])
def test_pasted_code_formats_all_sign_in(world, mailoutbox, typed):
    _, _, _, link = world
    client = Client()
    client.post(_url(link), {'action': 'email', 'email': 'paste@example.com'})
    code = mailoutbox[-1].subject.rsplit(' ', 1)[-1]
    resp = client.post(_url(link), {'action': 'code', 'code': typed(code)})
    assert resp.status_code == 302 and '_auth_user_id' in client.session


def test_code_box_carries_autofill_hints_and_no_paste_truncation(world, mailoutbox):
    _, _, _, link = world
    client = Client()
    client.post(_url(link), {'action': 'email', 'email': 'hints@example.com'})
    html = client.get(_url(link)).content.decode()
    box = html[html.index('id="qj-code"') - 40:html.index('id="qj-code"') + 420]
    for hint in ('autocomplete="one-time-code"', 'inputmode="numeric"', 'enterkeyhint="go"', 'autocapitalize="off"'):
        assert hint in box
    assert 'maxlength' not in box and 'data-autosubmit' in html  # a pasted "123 456" must reach the script whole
    assert '6-digit' in html and 'Verify' in html


def test_resend_waits_a_moment_and_shows_the_countdown(world, mailoutbox):
    _, _, _, link = world
    client = Client()
    client.post(_url(link), {'action': 'email', 'email': 'wait@example.com'})
    sent = len(mailoutbox)
    resp = client.post(_url(link), {'action': 'resend'})
    assert 'just sent' in resp.content.decode() and len(mailoutbox) == sent  # no second email, a clear reason
    assert 'data-wait="' in client.get(_url(link)).content.decode()
    EmailOTP.objects.update(created_at=timezone.now() - timedelta(seconds=45))
    assert 'New code sent.' in client.post(_url(link), {'action': 'resend'}).content.decode()
    assert len(mailoutbox) == sent + 1


def test_mail_shortcut_only_for_known_providers(world, mailoutbox):
    _, _, _, link = world
    gmail, other = Client(), Client()
    gmail.post(_url(link), {'action': 'email', 'email': 'someone@gmail.com'})
    other.post(_url(link), {'action': 'email', 'email': 'someone@club.example.org'})
    assert 'Open Gmail' in gmail.get(_url(link)).content.decode()
    assert 'qj-mail' not in other.get(_url(link)).content.decode()


def test_remembered_session_is_opt_in_and_password_sign_in_is_untouched(world, mailoutbox, settings):
    _, _, _, link = world
    settings.REMEMBER_DEVICE_DAYS = 60
    default = Client()
    _sign_up_by_code(default, link, 'nokeep@example.com', mailoutbox)
    assert 'remember_device' not in default.session and default.session.get_expiry_age() <= 14 * 86400 + 5
    client = Client()
    _sign_up_by_code(client, link, 'keep@example.com', mailoutbox, keep=True)
    assert client.session.get('remember_device') is True
    assert 59 * 86400 < client.session.get_expiry_age() <= 60 * 86400
    User.objects.create_user(username='pwuser', email='pw@example.com', password=PW)
    plain = Client()
    plain.login(username='pwuser', password=PW)
    assert 'remember_device' not in plain.session and plain.session.get_expiry_age() <= 14 * 86400 + 5


def test_remembered_session_slides_forward_when_half_used(world, mailoutbox, settings):
    _, _, _, link = world
    settings.REMEMBER_DEVICE_DAYS = 60
    client = Client()
    _sign_up_by_code(client, link, 'slide@example.com', mailoutbox, keep=True)
    session = client.session
    session.set_expiry(20 * 86400)  # 40 days used
    session.save()
    client.get(_url(link))
    assert client.session.get_expiry_age() > 59 * 86400
    session = client.session
    session.set_expiry(50 * 86400)  # still fresh: not rewritten
    session.save()
    client.get(_url(link))
    assert 49 * 86400 < client.session.get_expiry_age() <= 50 * 86400


@pytest.mark.parametrize('agent,present,absent', [
    (IPHONE, 'Open in Safari', 'intent://'),
    (ANDROID, 'Open in browser', None),
])
def test_in_app_handoff_matches_the_phone(world, settings, agent, present, absent):
    # The handoff exists because Google refuses in-app browsers, so it is only offered when Google sign-in is on.
    settings.QUICK_JOIN_GOOGLE = True
    settings.GOOGLE_OAUTH_CLIENT_ID = 'test-client-id'
    _, _, _, link = world
    html = Client(HTTP_USER_AGENT=agent).get(_url(link)).content.decode()
    assert present in html and 'Copy' in html
    assert (absent is None and 'intent://' in html) or (absent and absent not in html)


def test_join_form_keeps_a_local_draft_and_clears_it_when_done(world, mailoutbox):
    _, _, tournament, link = world
    client = Client()
    _sign_up_by_code(client, link, 'draft@example.com', mailoutbox)
    assert f'data-draft="qj-draft-{tournament.id}"' in client.get(_url(link)).content.decode()
    _join(client, link)
    assert f'data-draft-clear="qj-draft-{tournament.id}"' in client.get(_url(link)).content.decode()


def test_quick_join_never_renames_the_account(world, mailoutbox):
    _, _, tournament, link = world
    client = Client()
    _sign_up_by_code(client, link, 'rakib.hossain77@example.com', mailoutbox)
    user = User.objects.get(email='rakib.hossain77@example.com')
    named = user.username
    assert 'hossain' in named  # the email local-part
    assert _join(client, link, 'ABCD-777-000-001', 'RkTiger10').status_code == 302
    user.refresh_from_db()
    assert user.username == named
    # an established account with a password keeps the name it chose
    keeper = User.objects.create_user(username='keeper.name', email='keeper.name@example.com', password=PW)
    other = Client()
    other.force_login(keeper)
    _join(other, link, 'ABCD-777-000-002', 'SomethingElse')
    keeper.refresh_from_db()
    assert keeper.username == 'keeper.name'


@pytest.mark.django_db
def test_a_required_field_is_never_described_as_optional(world):
    game = world[1]
    GamePlayerIdentityConfig.objects.update_or_create(game=game, field_name='username', defaults={
        'display_name': 'Username', 'field_type': 'TEXT', 'is_required': False,
        'help_text': 'Your in-game username (optional)'})
    field = next(f for f in qj.identity_fields(game) if f.name == 'username')
    assert field.help_text == 'Your in-game username'


def test_quick_join_is_bangla_first_with_an_english_choice_that_sticks(world, settings):
    _, _, _, link = world
    settings.QUICK_JOIN_LANG = 'bn'
    client = Client()
    assert '<html lang="bn"' in client.get(_url(link)).content.decode()
    assert 'Join the tournament' in client.get(_url(link) + '?lang=en').content.decode()
    assert 'Join the tournament' in client.get(_url(link)).content.decode()  # remembered in a cookie


def test_both_languages_cover_the_same_keys():
    from apps.tournaments.services.quick_join_copy import COPY
    assert set(COPY['bn']) == set(COPY['en'])


def test_mistyped_mail_domain_is_caught_before_a_code_is_sent(world, mailoutbox):
    _, _, tournament, link = world
    resp = Client().post(_url(link), {'action': 'email', 'email': 'rakib@gamil.com'})
    assert 'rakib@gmail.com' in resp.content.decode()
    assert not mailoutbox and not PendingSignup.objects.exists()


def test_browser_handoff_precedes_email_and_keeps_language(world, settings):
    from html import unescape
    settings.QUICK_JOIN_GOOGLE = True
    settings.GOOGLE_OAUTH_CLIENT_ID = "qa-client"
    _, _, _, link = world
    html = unescape(Client(HTTP_USER_AGENT=MESSENGER_UA).get(_url(link) + "?lang=en").content.decode())
    assert html.index("Open in Chrome") < html.index('name="email"')
    assert "S.browser_fallback_url=" in html
    assert 'readonly value="http://testserver' + _url(link) + '?lang=en"' in html
    assert 'Continue with Google' not in html
    retry = Client().get(_url(link) + "?google_retry=1").content.decode()
    assert "Sign-in was interrupted" in retry
    assert "Continue with Google" in retry
