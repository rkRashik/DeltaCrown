"""Organizer Quick Ops (CL-05): permissions, entry decisions, stage steps, Messenger posts, champion."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.tournaments.models import Registration, Tournament
from apps.tournaments.models.join_link import TournamentJoinLink
from apps.tournaments.services import competition_service as cs
from apps.tournaments.services import quick_ops as qo
from apps.tournaments.tests.test_competition_ops import _import_all, _play_round, _world
from apps.tournaments.tests.test_quick_join import PW, _game, _tournament

User = get_user_model()
pytestmark = pytest.mark.django_db


def _ops(organizer, tournament):
    client = Client()
    client.force_login(organizer)
    return client, reverse('toc:quick', kwargs={'slug': tournament.slug})


def _entry(tournament, name, status=Registration.PENDING, **data):
    user = User.objects.create_user(username=name, email=f'{name}@example.com', password=PW)
    return Registration.objects.create(tournament=tournament, user=user, status=status,
                                       registration_data={'ign': f'{name}-ign', 'game_id': 'ABCD-111-222-333', **data})


def test_only_the_organizer_can_open_it_and_reads_nothing_unscoped():
    organizer = User.objects.create_user(username='qo_org', email='qo_org@example.com', password=PW)
    tournament = _tournament(_game(slug='ef-qo'), organizer, slug='qo-cup')
    client, url = _ops(organizer, tournament)
    assert client.get(url).status_code == 200
    stranger = Client()
    stranger.force_login(User.objects.create_user(username='qo_x', email='qo_x@example.com', password=PW))
    assert stranger.get(url).status_code == 404
    assert stranger.post(url, {'step': 'advance'}).status_code == 404
    assert Client().get(url).status_code in (302, 403, 404)


def test_approve_reject_and_approve_all_respect_capacity():
    organizer = User.objects.create_user(username='qo_org2', email='qo_org2@example.com', password=PW)
    tournament = _tournament(_game(slug='ef-qo2'), organizer, slug='qo-cap', max_participants=2)
    a, b, c = (_entry(tournament, n) for n in ('qa', 'qb', 'qc'))
    client, url = _ops(organizer, tournament)
    page = client.get(url)
    assert page.status_code == 200 and b'Approve all 3 pending' in page.content
    client.post(url, {'step': 'decide', 'reg': a.pk, 'action': 'reject'})
    a.refresh_from_db()
    assert a.status == Registration.REJECTED
    client.post(url, {'step': 'all'})
    statuses = sorted(Registration.objects.filter(tournament=tournament).exclude(pk=a.pk).values_list('status', flat=True))
    assert statuses == [Registration.CONFIRMED, Registration.CONFIRMED]
    assert client.post(url, {'step': 'decide', 'reg': 999999, 'action': 'approve'}).status_code == 200  # error shown, no crash


def test_next_step_walks_the_lifecycle_and_shows_the_guard_reason():
    organizer, tournament, _ = _world(4, pool_size=4, slug='qo-life')
    Tournament.objects.filter(pk=tournament.pk).update(status=Tournament.REGISTRATION_OPEN, max_participants=8, min_participants=8)
    pending = _entry(tournament, 'qo_waiting')
    client, url = _ops(organizer, tournament)
    close = {'step': 'advance', 'expected_status': Tournament.REGISTRATION_OPEN, 'confirm_close': 'yes'}
    page = client.post(url, {'step': 'advance', 'expected_status': Tournament.REGISTRATION_OPEN})
    assert b'Confirm that you want to close registration' in page.content
    tournament.refresh_from_db()
    assert tournament.status == Tournament.REGISTRATION_OPEN
    assert tournament.registration_end > timezone.now()
    page = client.post(url, close)  # only 4 confirmed, minimum is 8
    assert page.status_code == 200 and b'minimum is 8' in page.content
    tournament.refresh_from_db()
    assert tournament.status == Tournament.REGISTRATION_OPEN and tournament.registration_end > timezone.now()  # refusal changed nothing
    Tournament.objects.filter(pk=tournament.pk).update(min_participants=2)
    closed = client.post(url, close, follow=True)
    assert b'Registration closed. You can still review pending entries.' in closed.content
    tournament.refresh_from_db()
    assert tournament.status == Tournament.REGISTRATION_CLOSED
    assert tournament.registration_end <= timezone.now()
    pending.refresh_from_db()
    assert pending.status == Registration.PENDING
    # no matches yet: starting would leave an empty tournament that finishes itself
    stale = client.post(url, close)
    assert b'The tournament stage changed' in stale.content
    page = client.post(url, {'step': 'advance', 'expected_status': Tournament.REGISTRATION_CLOSED})
    assert page.status_code == 200 and b'save the in-game pairs first' in page.content
    tournament.refresh_from_db()
    assert tournament.status == Tournament.REGISTRATION_CLOSED
    cs.make_draw(tournament, organizer)  # 4 players, pool of 4
    _import_all(tournament, organizer, cs.active_draw(tournament))
    Tournament.objects.filter(pk=tournament.pk).update(tournament_start=timezone.now() - timezone.timedelta(hours=1))
    page = client.get(url)  # the date-based auto start runs when the page loads
    tournament.refresh_from_db()
    assert tournament.status == Tournament.LIVE and b'Available once the final has a result' in page.content
    assert client.post(url, {'step': 'advance', 'expected_status': Tournament.LIVE}).status_code == 200
    tournament.refresh_from_db()
    assert tournament.status == Tournament.LIVE


def test_champion_posts_and_finishing(django_capture_on_commit_callbacks):
    organizer, tournament, users = _world(4, pool_size=4, slug='qo-champ')
    TournamentJoinLink.objects.create(tournament=tournament, label='t', created_by=organizer)
    draw = cs.make_draw(tournament, organizer)
    cs.save_room(tournament, organizer, 'A', game_tournament_id='123456', password='7777', opened_at=timezone.now())
    _import_all(tournament, organizer, draw)
    client, url = _ops(organizer, tournament)
    page = client.get(url).content.decode()
    assert 'Registration is open' in page and 'The draw' in page and 'Match day' in page
    assert 'Champion' not in [p['title'] for p in qo.posts(tournament, join_url='u', page_url='p', board=cs.board(tournament), champ='', ready=0)]
    Tournament.objects.filter(pk=tournament.pk).update(status=Tournament.LIVE)
    for round_number in (1, 2):
        _play_round(tournament, organizer, round_number)
    tournament.refresh_from_db()
    champ = qo.champion(tournament)
    assert champ and champ.startswith('qo-champ-p')
    post = client.get(url).content.decode()
    assert f'{champ} won' in post
    assert '7777' not in post and '123456' not in post  # posts never carry the in-game room password
