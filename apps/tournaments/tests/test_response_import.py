"""Google Form response import (CL-02): preview writes nothing, confirm enrolls once, every path shares one list."""
import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from apps.tournaments.models import Registration
from apps.tournaments.models.join_link import TournamentJoinLink
from apps.tournaments.services import quick_join_service as qj
from apps.tournaments.services import registration_method as rm
from apps.tournaments.services import response_import as ri
from apps.tournaments.tests.test_quick_join import _game, _tournament
from apps.user_profile.models import GameProfile

User = get_user_model()

HEADER = 'Timestamp,Email Address,Your eFootball User ID,In-game name,Messenger / Facebook name\n'


@pytest.fixture
def setup(db):
    organizer = User.objects.create_user(username='imp_org', email='imp_org@example.com', password='x')
    game = _game(slug='efootball-imp')
    tournament = _tournament(game, organizer, slug='import-cup', max_participants=16)
    return organizer, game, tournament


def _csv(*lines):
    return SimpleUploadedFile('responses.csv', (HEADER + ''.join(l + '\n' for l in lines)).encode('utf-8-sig'),
                              content_type='text/csv')


def _preview(tournament, upload):
    headers, rows = ri.read_csv(upload)
    mapping = ri.guess_mapping(headers, ri.columns_for(tournament))
    return mapping, ri.preview(tournament, rows, mapping)


def test_columns_are_guessed_from_google_form_headers(setup):
    _, _, tournament = setup
    headers, _ = ri.read_csv(_csv('t,a@example.com,ABCD-123-456-789,ace,Ace FB'))
    mapping = ri.guess_mapping(headers, ri.columns_for(tournament))
    assert mapping == {'email': 1, 'user_id': 2, 'username': 3, 'messenger': 4}


def test_preview_flags_every_problem_and_writes_nothing(setup):
    organizer, game, tournament = setup
    joined = User.objects.create_user(username='joined', email='joined@example.com', password='x')
    qj.join(TournamentJoinLink.objects.create(tournament=tournament), joined,
            {'user_id': 'JOIN-000-000-001', 'username': 'joined', 'platform': 'MOBILE'})
    owner = User.objects.create_user(username='owner', email='owner@example.com', password='x')
    qj.ensure_passport(owner, game, {'user_id': 'TAKE-000-000-001', 'username': 'own', 'platform': 'MOBILE'})
    known = User.objects.create_user(username='known', email='known@example.com', password='x')
    before = (User.objects.count(), Registration.objects.count(), GameProfile.objects.count())

    _, entries = _preview(tournament, _csv(
        't,new@example.com,abcd123456789,newbie,',          # 2 new (ID normalized)
        't,KNOWN@example.com,KNOW-000-000-001,known1,',    # 3 existing account
        't,joined@example.com,JOIN-000-000-001,joined,',   # 4 already registered via Quick Join
        't,not-an-email,ABCD-000-000-002,x,',              # 5 invalid email
        't,new@example.com,ABCD-000-000-003,again,',       # 6 duplicate email
        't,other@example.com,TAKE-000-000-001,thief,',     # 7 ID owned by another account
        't,bad@example.com,12,bad,',                       # 8 invalid ID format
        't,twin@example.com,ABCD-123-456-789,twin,',       # 9 same ID as row 2
    ))
    status = {e['row']: e['status'] for e in entries}
    assert status == {2: ri.NEW, 3: ri.EXISTING, 4: ri.REGISTERED, 5: ri.INVALID, 6: ri.DUPLICATE,
                      7: ri.ID_TAKEN, 8: ri.INVALID, 9: ri.DUPLICATE}
    assert entries[0]['values']['user_id'] == 'ABCD-123-456-789'
    assert entries[1]['username'] == known.username
    assert (User.objects.count(), Registration.objects.count(), GameProfile.objects.count()) == before


def test_import_enrolls_selected_rows_once(setup):
    organizer, game, tournament = setup
    _, entries = _preview(tournament, _csv(
        't,fresh@example.com,FRES-000-000-001,FreshAce,Fresh FB',
        't,skipme@example.com,SKIP-000-000-001,skipper,',
    ))
    result = ri.run_import(organizer, tournament, entries, {2}, confirm=True)
    assert result == {'added': 1, 'skipped': 0, 'problems': []}
    user = User.objects.get(email='fresh@example.com')
    assert user.username == 'fresh'  # email local-part; the in-game name stays in the passport
    assert not user.has_usable_password() and not user.is_verified  # claimed later by email code or Google
    reg = Registration.objects.get(tournament=tournament, user=user)
    assert reg.status == Registration.CONFIRMED
    assert reg.registration_data['source'] == 'import'
    assert reg.registration_data['game_id'] == 'FRES-000-000-001'
    assert reg.registration_data['messenger_name'] == 'Fresh FB'
    assert GameProfile.objects.get(user=user, game=game).metadata['platform'] == 'MOBILE'
    assert not User.objects.filter(email='skipme@example.com').exists()
    # importing the same file again adds nobody
    _, again = _preview(tournament, _csv('t,fresh@example.com,FRES-000-000-001,FreshAce,'))
    assert again[0]['status'] == ri.REGISTERED
    assert ri.run_import(organizer, tournament, again, {2}, confirm=True)['added'] == 0
    assert Registration.objects.filter(tournament=tournament, user=user).count() == 1


def test_import_page_flow_for_organizer_only(setup):
    organizer, _, tournament = setup
    url = reverse('toc:response_import', kwargs={'slug': tournament.slug})
    client = Client()
    client.force_login(organizer)
    assert client.get(url).status_code == 200
    hub = reverse('toc:hub', kwargs={'slug': tournament.slug})
    assert url not in client.get(hub).content.decode()  # no Google Form yet
    rm.set_method(tournament, organizer, google_form=True, google_form_url='https://forms.gle/abc123', default=rm.GOOGLE_FORM)
    assert url in client.get(hub).content.decode()
    resp = client.post(url, {'step': 'upload', 'file': _csv('t,page@example.com,PAGE-000-000-001,pager,')})
    html = resp.content.decode()
    assert resp.status_code == 200 and 'Import 1 player<' in html and not User.objects.filter(email='page@example.com').exists()
    resp = client.post(url, {'step': 'import', 'row': ['2'], 'confirm': 'on',
                             'col_email': '1', 'col_user_id': '2', 'col_username': '3', 'col_messenger': '4'})
    assert '1 added' in resp.content.decode()
    assert Registration.objects.filter(tournament=tournament, user__email='page@example.com').exists()
    outsider = User.objects.create_user(username='nosy2', email='nosy2@example.com', password='x')
    client.force_login(outsider)
    assert client.get(url).status_code == 404


@pytest.mark.parametrize('content,message', [
    (b'Email\n', 'no responses'),
    (b'\xff\xfe\x00bad', 'UTF-8'),
])
def test_bad_files_are_refused(setup, content, message):
    with pytest.raises(ri.ResponseImportError, match=message):
        ri.read_csv(SimpleUploadedFile('x.csv', content))
