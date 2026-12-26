"""Posts to share (CL-05): who can open them, what they say, and the start guard for in-game pools."""
from datetime import datetime, timezone as dt_timezone

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.tournaments.models import Tournament
from apps.tournaments.models.join_link import TournamentJoinLink
from apps.tournaments.services import competition_service as cs
from apps.tournaments.services.lifecycle_service import TournamentLifecycleService
from apps.tournaments.services.share_posts import champion, posts
from apps.tournaments.tests.test_competition_ops import _import_all, _play_round, _world
from apps.tournaments.tests.test_quick_join import PW, _game, _tournament

User = get_user_model()
pytestmark = pytest.mark.django_db


def _page(user, tournament):
    client = Client()
    client.force_login(user)
    return client.get(reverse('toc:quick', kwargs={'slug': tournament.slug}))


def test_only_the_organizer_can_open_it():
    organizer = User.objects.create_user(username='qo_org', email='qo_org@example.com', password=PW)
    tournament = _tournament(_game(slug='ef-qo'), organizer, slug='qo-cup')
    assert _page(organizer, tournament).status_code == 200
    stranger = User.objects.create_user(username='qo_x', email='qo_x@example.com', password=PW)
    assert _page(stranger, tournament).status_code == 404


def test_in_game_pools_cannot_start_before_the_matches_exist():
    organizer, tournament, _ = _world(4, pool_size=4, slug='qo-life')
    Tournament.objects.filter(pk=tournament.pk).update(
        status=Tournament.REGISTRATION_CLOSED, min_participants=2,
        tournament_start=timezone.now() - timezone.timedelta(hours=1), registration_end=timezone.now() - timezone.timedelta(hours=2))
    with pytest.raises(ValidationError, match='save the in-game pairs first'):
        TournamentLifecycleService.transition(tournament.pk, Tournament.LIVE, actor=organizer)
    _import_all(tournament, organizer, cs.make_draw(tournament, organizer))
    TournamentLifecycleService.transition(tournament.pk, Tournament.LIVE, actor=organizer)
    tournament.refresh_from_db()
    assert tournament.status == Tournament.LIVE


def test_posts_follow_the_event_and_never_carry_the_room_password():
    organizer, tournament, _ = _world(4, pool_size=4, slug='qo-champ')
    TournamentJoinLink.objects.create(tournament=tournament, label='t', created_by=organizer)
    Tournament.objects.filter(pk=tournament.pk).update(
        status=Tournament.REGISTRATION_OPEN, timezone_name='Asia/Dhaka',
        tournament_start=datetime(2030, 1, 5, 15, 0, tzinfo=dt_timezone.utc), registration_end=datetime(2030, 1, 4, tzinfo=dt_timezone.utc))
    page = _page(organizer, tournament).content.decode()
    assert 'Registration is open' in page and ' 9:00 PM' in page and '/j/' in page  # 15:00 UTC is 9 PM in Dhaka
    draw = cs.make_draw(tournament, organizer)
    cs.save_room(tournament, organizer, 'A', game_tournament_id='123456', password='7777', opened_at=timezone.now())
    _import_all(tournament, organizer, draw)
    Tournament.objects.filter(pk=tournament.pk).update(status=Tournament.LIVE)
    tournament.refresh_from_db()
    assert [p['title'] for p in posts(tournament, join_url='u', page_url='p')] == ['The draw', 'Match day']
    for round_number in (1, 2):
        _play_round(tournament, organizer, round_number)
    tournament.refresh_from_db()
    winner = champion(tournament)
    page = _page(organizer, tournament).content.decode()
    assert winner.startswith('qo-champ-p') and f'{winner} won' in page
    assert '7777' not in page and '123456' not in page
