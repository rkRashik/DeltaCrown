"""Reconciliation of mis-credited match events, on synthetic data only."""
import json
from datetime import timedelta
from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import connection
from django.utils import timezone

from apps.tournaments.models import Game, Match, Registration, Tournament
from apps.user_profile.models.activity import EventType, UserActivity

User = get_user_model()
pytestmark = pytest.mark.django_db

SHARED_WINNER, SHARED_LOSER, TEAM_NUMBER = 930001, 930002, 930003


def user(name, pk=None):
    extra = {'id': pk} if pk else {}
    return User.objects.create_user(username=name, email=f'{name}@example.test', password=None, **extra)


@pytest.fixture
def world():
    now = timezone.now()
    organizer = user('rec-org')
    game = Game.objects.create(name='Rec Game', slug='rec-game', is_active=True)

    def tournament(slug, participation, fmt=Tournament.SINGLE_ELIM):
        return Tournament.objects.create(
            name=slug, slug=slug, organizer=organizer, game=game, format=fmt, participation_type=participation,
            max_participants=8, min_participants=2, registration_start=now - timedelta(days=3),
            registration_end=now - timedelta(days=2), tournament_start=now - timedelta(days=1),
            status=Tournament.LIVE)

    winner, loser = user('rec-winner'), user('rec-loser')
    # Accounts that never played, holding the same numbers as the registrations and the team.
    user('rec-bystander-a', SHARED_WINNER), user('rec-bystander-b', SHARED_LOSER), user('rec-bystander-c', TEAM_NUMBER)
    solo = tournament('rec-solo', Tournament.SOLO)
    for player, number in ((winner, SHARED_WINNER), (loser, SHARED_LOSER)):
        Registration.objects.create(id=number, tournament=solo, user=player, status=Registration.CONFIRMED,
                                    registration_data={})
    team = tournament('rec-team', Tournament.TEAM)

    def match(of, first, second, names=('', '')):
        row = Match.objects.create(
            tournament=of, round_number=1, match_number=1, state=Match.SCHEDULED,
            participant1_id=first, participant1_name=names[0], participant2_id=second, participant2_name=names[1],
            participant1_score=2, participant2_score=1)
        # update() so no signal records anything: the rows under test are planted by hand
        Match.objects.filter(pk=row.pk).update(state=Match.COMPLETED, winner_id=first, loser_id=second,
                                               completed_at=now)
        return row

    return {
        'winner': winner, 'loser': loser,
        'solo': match(solo, SHARED_WINNER, SHARED_LOSER, ('rec-winner', 'rec-loser')),
        'team': match(team, TEAM_NUMBER, TEAM_NUMBER + 1),
    }


def plant(match, user_id, event_type=EventType.MATCH_WON):
    return UserActivity.objects.create(user_id=user_id, event_type=event_type, source_model='match',
                                       source_id=match.id, metadata={'match_id': match.id})


def match_rows():
    return UserActivity.objects.filter(source_model='match')


def snapshot():
    return sorted(match_rows().values_list('id', 'user_id', 'event_type', 'source_id', 'timestamp'))


def run(*args):
    out = StringIO()
    call_command('reconcile_match_activity', *args, stdout=out)
    return out.getvalue()


def test_dry_run_apply_repeat_and_rollback(world, tmp_path):
    solo, team = world['solo'], world['team']
    plant(solo, SHARED_WINNER)
    plant(solo, SHARED_LOSER, EventType.MATCH_LOST)
    plant(team, TEAM_NUMBER)
    before = snapshot()
    name = connection.settings_dict['NAME']

    report = tmp_path / 'report.json'
    assert 'nothing was written' in run('--report', str(report))
    assert snapshot() == before
    assert sorted(c['action'] for c in json.loads(report.read_text())['changes']) == ['move', 'move', 'remove']

    backup = tmp_path / 'backup.json'
    run('--apply', '--backup-file', str(backup), '--confirm-database', name)
    assert sorted(match_rows().values_list('user_id', 'event_type')) == sorted([
        (world['winner'].id, EventType.MATCH_WON), (world['loser'].id, EventType.MATCH_LOST)])
    assert match_rows().get(user=world['winner']).timestamp == before[0][4]
    assert Match.objects.get(pk=solo.pk).winner_id == SHARED_WINNER  # history untouched

    again = tmp_path / 'again.json'
    assert 'Nothing to change' in run('--apply', '--backup-file', str(again), '--confirm-database', name)
    assert not again.exists()

    run('--rollback', str(backup), '--confirm-database', name)
    assert snapshot() == before


def test_correct_and_unexplained_rows_are_left_alone(world, tmp_path):
    plant(world['solo'], world['winner'].id)                      # already right
    plant(world['solo'], world['winner'].id, EventType.MATCH_LOST)  # wrong, but not the known defect
    plant(world['team'], world['winner'].id)                      # not the known defect either
    report = tmp_path / 'report.json'

    run('--report', str(report))

    found = json.loads(report.read_text())
    assert found['changes'] == [] and len(found['review']) == 2


def test_writing_needs_the_database_named_and_remote_authorization(world, tmp_path, monkeypatch):
    plant(world['team'], TEAM_NUMBER)
    backup = str(tmp_path / 'backup.json')
    with pytest.raises(CommandError, match='confirm-database'):
        run('--apply', '--backup-file', backup)
    name = connection.settings_dict['NAME']
    monkeypatch.setitem(connection.settings_dict, 'HOST', 'db.example.test')
    with pytest.raises(CommandError, match='authorization'):
        run('--apply', '--backup-file', backup, '--confirm-database', name)
    assert match_rows().count() == 1
