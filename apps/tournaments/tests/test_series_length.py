"""Matches are made with the event's usual length, and a sign-up closed early stays closed."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.games.models import Game, GameTournamentConfig
from apps.tournaments.api.toc.brackets_service import TOCBracketsService
from apps.tournaments.api.toc.matches_service import TOCMatchesService
from apps.tournaments.api.toc.settings_service import TOCSettingsService
from apps.tournaments.models import Match, Registration, Tournament
from apps.tournaments.models.game_config import GameMatchConfig
from apps.tournaments.services.lifecycle_service import TournamentLifecycleService


@pytest.fixture
def event(db, django_user_model):
    game = Game.objects.create(slug='series-game', name='Series', display_name='Series', short_code='SRS', category='FPS')
    GameTournamentConfig.objects.create(game=game, default_match_format='BO3', available_match_formats=['BO1', 'BO3'])
    now = timezone.now()
    users = [django_user_model.objects.create_user(f'series{i}', f'series{i}@example.com', 'x') for i in range(5)]
    event = Tournament.objects.create(
        name='Series', slug='series', game=game, organizer=users[0], format=Tournament.SINGLE_ELIM,
        participation_type=Tournament.SOLO, max_participants=16, min_participants=2, status=Tournament.REGISTRATION_OPEN,
        registration_start=now - timedelta(days=5), registration_end=now + timedelta(days=1), tournament_start=now + timedelta(days=2))
    for user in users[1:]:
        Registration.objects.create(tournament=event, user=user, status=Registration.CONFIRMED)
    return event


def lengths(event):
    return set(Match.objects.filter(tournament=event).values_list('best_of', flat=True))


def test_the_game_decides_until_the_organizer_does(event):
    TOCSettingsService.add_map(event, {'map_name': 'Ascent'})  # makes the settings row; that alone must not change the length
    TOCBracketsService.generate_bracket(event, event.organizer, {})
    assert lengths(event) == {3}


def test_the_organizers_choice_is_used_and_kept(event):
    TOCBracketsService.generate_bracket(event, event.organizer, {'match_format': 'bo5'})
    assert lengths(event) == {5}
    assert GameMatchConfig.objects.get(tournament=event).default_match_format == 'bo5'


def test_sign_up_closed_early_stays_closed(event):
    TournamentLifecycleService.transition(event.id, Tournament.REGISTRATION_CLOSED, actor=event.organizer)
    event.refresh_from_db()
    TournamentLifecycleService.auto_advance(event)
    event.refresh_from_db()
    assert event.status == Tournament.REGISTRATION_CLOSED and event.registration_end <= timezone.now()


def test_a_moba_game_is_won_by_the_named_side_not_by_kills():
    clean = TOCMatchesService._clean_games
    rows, wins = clean(Match(best_of=3), [{'p1': 12, 'p2': 20, 'winner': 1}, {'p1': None, 'p2': None, 'winner': 1}])
    assert wins == [2, 0] and [(row['p1'], row['p2'], row['winner_slot']) for row in rows] == [(12, 20, 1), (1, 0, 1)]
    assert clean(Match(best_of=1), [{'winner': 2}])[1] == [0, 1]
    with pytest.raises(ValueError):
        clean(Match(best_of=1), [{'p1': 2, 'p2': 1}])  # a single game of any other kind keeps its real score


def test_a_best_of_three_veto_runs_to_the_end_and_the_toss_winner_starts():
    from apps.tournaments.services import map_veto

    steps = map_veto.starting_with(map_veto.default_sequence(3, 7), 2)
    assert [step['side'] for step in steps[:2]] == [2, 1]
    pool = list('ABCDEFG')
    workflow = {'phase': 'phase1', 'phase_order': ['phase1', 'lobby_setup'],
                'veto': {'sequence': steps, 'step': 0, 'pool': pool, 'bans': [], 'picks': []}}
    for index, step in enumerate(steps):
        assert not map_veto.settle(workflow, 3) and workflow['phase'] == 'phase1'
        workflow['veto']['bans' if step['action'] == 'ban' else 'picks'].append(pool[index])
        workflow['veto']['step'] += 1
    assert map_veto.settle(workflow, 3)
    assert workflow['phase'] == 'lobby_setup' and workflow['veto']['picks'] == ['C', 'D', 'G']
    assert workflow['credentials']['map'] == 'C'
    assert not map_veto.fits(steps, 1, 7) and map_veto.fits(steps, 3, 7)
    assert [step['action'] for step in map_veto.default_sequence(1, 5)] == ['ban'] * 4


@pytest.mark.django_db
def test_reports_belong_to_the_game_being_played():
    from apps.tournaments.views.match_room import _open_game

    assert _open_game(Match(best_of=1)) == {}
    assert _open_game(Match(best_of=3, state=Match.LIVE, game_scores=[{'game': 1}])) == {'game_number': 2}
    assert _open_game(Match(best_of=3, state=Match.COMPLETED, game_scores=[{}, {}])) == {}
