"""Hub wording per game family and the four-step match-day tracker on the Home pass."""
from types import SimpleNamespace

from apps.tournaments.views.hub import _match_day_steps, hub_terms


def test_hub_terms_follow_the_game_family():
    assert hub_terms(SimpleNamespace(slug='efootball')) == {'fixtures': 'Fixtures', 'table': 'Table'}
    assert hub_terms(SimpleNamespace(slug='valorant'))['fixtures'] == 'Matches'
    assert hub_terms(SimpleNamespace(slug='pubg-mobile'))['fixtures'] == 'Lobbies'
    assert hub_terms(SimpleNamespace(slug='unknown-game', category='SPORTS'))['table'] == 'Table'


def test_match_day_steps_mark_done_now_and_todo():
    steps = _match_day_steps('live')
    assert [s['key'] for s in steps] == ['check_in', 'room', 'play', 'result']
    assert [s['status'] for s in steps] == ['done', 'done', 'now', 'todo']
    assert [s['status'] for s in _match_day_steps('check_in')] == ['now', 'todo', 'todo', 'todo']
    assert [s['status'] for s in _match_day_steps('result_pending')] == ['done', 'done', 'done', 'now']


def test_match_day_steps_are_empty_without_a_match_day():
    assert _match_day_steps('no_match') == []
    assert _match_day_steps('operations') == []
