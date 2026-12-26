"""TOC announcement edit/delete must stay inside the tournament in the URL."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.http import Http404
from django.utils import timezone

from apps.games.models.game import Game
from apps.tournaments.api.toc.announcements_service import TOCAnnouncementsService
from apps.tournaments.models import Tournament, TournamentAnnouncement

User = get_user_model()


def _tournament(game, organizer, slug):
    start = timezone.now() + timedelta(days=10)
    return Tournament.objects.create(
        name=slug, slug=slug, description='x', game=game, organizer=organizer,
        format='single_elimination', participation_type='solo',
        min_participants=2, max_participants=8,
        registration_start=timezone.now(), registration_end=start - timedelta(days=1),
        tournament_start=start,
    )


@pytest.fixture
def setup(db):
    game = Game.objects.create(
        name='Ann Scope Game', slug='ann-scope', display_name='Ann Scope Game',
        short_code='ASG', category='SPORTS', game_type='SOLO',
    )
    org = User.objects.create_user(username='ann_org', email='ann_org@test.test', password='x')
    a = _tournament(game, org, 'ann-scope-a')
    b = _tournament(game, org, 'ann-scope-b')
    ann_b = TournamentAnnouncement.objects.create(tournament=b, title='B', message='keep')
    return a, b, ann_b


def test_update_rejects_announcement_from_other_tournament(setup):
    a, _, ann_b = setup
    with pytest.raises(Http404):
        TOCAnnouncementsService.update_announcement(ann_b.pk, {'title': 'hacked'}, tournament=a)
    ann_b.refresh_from_db()
    assert ann_b.title == 'B'


def test_delete_rejects_announcement_from_other_tournament(setup):
    a, _, ann_b = setup
    with pytest.raises(Http404):
        TOCAnnouncementsService.delete_announcement(ann_b.pk, tournament=a)
    assert TournamentAnnouncement.objects.filter(pk=ann_b.pk).exists()


def test_update_and_delete_within_own_tournament(setup):
    _, b, ann_b = setup
    assert TOCAnnouncementsService.update_announcement(ann_b.pk, {'title': 'New'}, tournament=b)['updated']
    ann_b.refresh_from_db()
    assert ann_b.title == 'New'
    TOCAnnouncementsService.delete_announcement(ann_b.pk, tournament=b)
    assert not TournamentAnnouncement.objects.filter(pk=ann_b.pk).exists()


def test_unknown_announcement_is_404_not_500(setup):
    a, _, _ = setup
    with pytest.raises(Http404):
        TOCAnnouncementsService.update_announcement(999999, {'title': 'x'}, tournament=a)


def test_ideas_follow_the_event_and_players_get_their_own_match(setup):
    from apps.notifications.models import Notification
    from apps.tournaments.models import Match, Registration
    from apps.tournaments.services import message_ideas

    a, _, _ = setup
    start = timezone.now() + timedelta(hours=3)
    players = [User.objects.create_user(username=f'idea_{n}', email=f'idea_{n}@test.test', password='x') for n in range(4)]
    for user in players:
        Registration.objects.create(tournament=a, user=user, status=Registration.CONFIRMED)
    Tournament.objects.filter(pk=a.pk).update(status=Tournament.LIVE)
    a.refresh_from_db()
    soon, late = [Match.objects.create(tournament=a, round_number=1, match_number=n, state=Match.SCHEDULED, scheduled_time=when,
                                       participant1_id=p.id, participant2_id=q.id, participant1_name=p.username, participant2_name=q.username)
                  for n, when, p, q in ((1, start, *players[:2]), (2, start - timedelta(hours=5), *players[2:]))]

    data = message_ideas.build(a)
    assert [idea['notify'] for idea in data['ideas']] == ['late', 'playing']
    assert data['audiences'] | {'late': 2, 'playing': 2, 'all': 4, 'unpaid': 0} == data['audiences']

    idea = data['ideas'][1]
    assert TOCAnnouncementsService.publish(a, idea, user=a.organizer)['notified'] == 2
    note = Notification.objects.get(recipient=players[0])
    assert note.body.startswith('You play idea_1 on ') and note.url.endswith(f'/matches/{soon.id}/')
    assert not Notification.objects.filter(recipient=players[2]).exists()
    assert [idea['notify'] for idea in message_ideas.build(a)['ideas']] == ['late']  # said already
