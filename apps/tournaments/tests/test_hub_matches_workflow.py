"""My matches: every state tells the player what to do next, and Battle Royale shows lobbies, not two-sided matches."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from apps.tournaments.models import Bracket, Game, Match, Registration, Tournament
from apps.tournaments.views.hub import match_next_step

User = get_user_model()


@pytest.mark.parametrize('kwargs,expected', [
    (dict(state='scheduled', opponent_known=False, has_time=False, lobby_open=False), ('opponent_pending', 'wait')),
    (dict(state='scheduled', opponent_known=True, has_time=False, lobby_open=False), ('awaiting_schedule', 'wait')),
    (dict(state='scheduled', opponent_known=True, has_time=True, lobby_open=False), ('scheduled', 'wait')),
    (dict(state='scheduled', opponent_known=True, has_time=True, lobby_open=True), ('enter_room', 'action')),
    (dict(state='check_in', opponent_known=True, has_time=True, lobby_open=False), ('check_in', 'action')),
    (dict(state='ready', opponent_known=True, has_time=True, lobby_open=False), ('enter_room', 'action')),
    (dict(state='live', opponent_known=True, has_time=True, lobby_open=True), ('in_progress', 'live')),
    (dict(state='pending_result', opponent_known=True, has_time=True, lobby_open=True), ('report_result', 'action')),
    (dict(state='pending_result', opponent_known=True, has_time=True, lobby_open=True, i_submitted=True), ('awaiting_opponent_report', 'wait')),
    (dict(state='pending_result', opponent_known=True, has_time=True, lobby_open=True, opponent_submitted=True), ('report_result', 'action')),
    (dict(state='live', opponent_known=True, has_time=True, lobby_open=True, opponent_submitted=True), ('report_result', 'action')),
    (dict(state='disputed', opponent_known=True, has_time=True, lobby_open=False), ('disputed', 'alert')),
    (dict(state='pending_result', opponent_known=True, has_time=True, lobby_open=True, submission_status='disputed'), ('disputed', 'alert')),
    (dict(state='completed', opponent_known=True, has_time=True, lobby_open=False), ('completed', 'done')),
    (dict(state='forfeit', opponent_known=True, has_time=True, lobby_open=False), ('forfeit', 'done')),
    (dict(state='cancelled', opponent_known=False, has_time=False, lobby_open=False), ('cancelled', 'done')),
])
def test_next_step_for_every_match_state(kwargs, expected):
    assert match_next_step(**kwargs) == expected


@pytest.fixture
def cup(db):
    now = timezone.now()
    org = User.objects.create_user(username='mw-org', email='mw-org@t.test', password='x')
    me = User.objects.create_user(username='mw-me', email='mw-me@t.test', password='x')
    rival = User.objects.create_user(username='mw-rival', email='mw-rival@t.test', password='x')
    game = Game.objects.create(name='MW Game', slug='mw-game', is_active=True)
    t = Tournament.objects.create(
        name='MW Cup', slug='mw-cup', organizer=org, game=game, format=Tournament.SINGLE_ELIM, participation_type=Tournament.SOLO,
        max_participants=8, min_participants=2, registration_start=now - timedelta(days=3), registration_end=now - timedelta(days=2),
        tournament_start=now - timedelta(hours=1), status=Tournament.LIVE)
    Registration.objects.create(tournament=t, user=me, status=Registration.CONFIRMED, registration_data={})
    Registration.objects.create(tournament=t, user=rival, status=Registration.CONFIRMED, registration_data={})
    bracket = Bracket.objects.create(tournament=t, format=Bracket.SINGLE_ELIMINATION, total_rounds=2, total_matches=3)
    return t, bracket, me, rival, now


def _matches(client, t):
    return client.get(reverse('tournaments:hub_matches_api', kwargs={'slug': t.slug})).json()


def test_the_matches_api_carries_the_next_step_for_the_player(client, cup):
    t, bracket, me, rival, now = cup
    Match.objects.create(tournament=t, bracket=bracket, round_number=1, match_number=1, participant1_id=me.id, participant1_name='me',
                         participant2_id=None, participant2_name='', state=Match.SCHEDULED)
    client.force_login(me)
    data = _matches(client, t)
    assert [m['next_step']['code'] for m in data['active_matches']] == ['opponent_pending']
    assert data['active_matches'][0]['next_step']['viewer_is_player'] is True


def test_a_disputed_match_stays_in_current_matches_so_the_player_sees_it(client, cup):
    t, bracket, me, rival, now = cup
    Match.objects.create(tournament=t, bracket=bracket, round_number=1, match_number=1, participant1_id=me.id, participant1_name='me',
                         participant2_id=rival.id, participant2_name='rival', state=Match.DISPUTED,
                         scheduled_time=now - timedelta(minutes=30))
    client.force_login(me)
    data = _matches(client, t)
    assert [m['next_step']['code'] for m in data['active_matches']] == ['disputed']
    assert data['match_history'] == []


def test_each_side_sees_whether_it_still_has_to_report(client, cup):
    from apps.tournaments.models.result_submission import MatchResultSubmission
    t, bracket, me, rival, now = cup
    m = Match.objects.create(tournament=t, bracket=bracket, round_number=1, match_number=1, participant1_id=me.id, participant1_name='me',
                             participant2_id=rival.id, participant2_name='rival', state=Match.PENDING_RESULT,
                             scheduled_time=now - timedelta(minutes=30))
    MatchResultSubmission.objects.create(match=m, submitted_by_user=me, raw_result_payload={'score': '2-1'}, status='pending')
    client.force_login(me)
    mine = _matches(client, t)['active_matches'][0]['next_step']
    assert mine['code'] == 'awaiting_opponent_report' and mine['opponent_submitted'] is False
    client.force_login(rival)
    theirs = _matches(client, t)['active_matches'][0]['next_step']
    assert theirs['code'] == 'report_result' and theirs['opponent_submitted'] is True


def test_battle_royale_returns_lobbies_with_the_squads_own_result_not_two_sided_matches(client, db):
    from apps.organizations.models import Team
    from apps.tournaments.services import format_strategy as fs
    from apps.tournaments.services.br_scoring_service import BRScoringService
    now = timezone.now()
    org = User.objects.create_user(username='mwbr-org', email='mwbr-org@t.test', password='x')
    owner = User.objects.create_user(username='mwbr-owner', email='mwbr-owner@t.test', password='x')
    game = Game.objects.create(name='MW BR', slug='mw-br', is_active=True)
    t = Tournament.objects.create(
        name='MW BR Cup', slug='mw-br-cup', organizer=org, game=game, format=Tournament.BATTLE_ROYALE, participation_type=Tournament.TEAM,
        max_participants=8, min_participants=2, registration_start=now - timedelta(days=3), registration_end=now - timedelta(days=2),
        tournament_start=now - timedelta(hours=1), status=Tournament.LIVE)
    teams = [Team.objects.create(name=f'Squad {i}', slug=f'mw-squad-{i}', game_id=game.id, region='BD', status='ACTIVE', visibility='PUBLIC') for i in range(3)]
    for team in teams:
        Registration.objects.create(tournament=t, team_id=team.id, status=Registration.CONFIRMED, registration_data={})
    Registration.objects.filter(tournament=t, team_id=teams[0].id).update()
    from apps.organizations.models import TeamMembership
    TeamMembership.objects.create(team=teams[0], user=owner, role='OWNER', status='ACTIVE')
    fs.BattleRoyaleStrategy().generate_fixtures(t, {'lobbies_per_match_day': 2})
    first = Match.objects.filter(tournament=t).order_by('match_number').first()
    BRScoringService.apply_lobby_results(first, [{'participant_id': teams[i].id, 'placement': i + 1, 'kills': 3 - i} for i in range(3)])
    client.force_login(owner)
    data = _matches(client, t)
    assert data['active_matches'] == [] and data['match_history'] == []
    lobbies = data['br_lobbies']
    assert len(lobbies) == 2
    done = next(l for l in lobbies if l['completed'])
    assert done['my_result']['placement'] == 1 and done['my_result']['kills'] == 3
    assert next(l for l in lobbies if not l['completed'])['my_result'] is None


def test_bracket_standings_name_no_champion_until_the_tournament_is_completed(client, cup):
    t, bracket, me, rival, now = cup
    Match.objects.create(tournament=t, bracket=bracket, round_number=1, match_number=1, participant1_id=me.id, participant1_name='me',
                         participant2_id=rival.id, participant2_name='rival', state=Match.COMPLETED, winner_id=me.id, loser_id=rival.id,
                         participant1_score=2, participant2_score=1)
    client.force_login(me)
    url = reverse('tournaments:hub_standings_api', kwargs={'slug': t.slug})
    assert client.get(url).json()['is_final'] is False
    Tournament.objects.filter(pk=t.pk).update(status=Tournament.COMPLETED)
    assert client.get(url).json()['is_final'] is True
