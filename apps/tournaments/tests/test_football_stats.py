"""Football result stats (TCR-17) and the Hub Stats leaders (TCR-18)."""
import pytest
from django.utils import timezone

from apps.tournaments.api.toc.matches_service import TOCMatchesService
from apps.tournaments.models import Match
from apps.tournaments.services import tournament_stats
from apps.tournaments.tests.test_playoff_cross_group_e2e import _create_20_player_playoff_cg_tournament


def _match(t, a, b, sa, sb, n, stats=None):
    li = {'football_stats': stats} if stats else {}
    return Match.objects.create(
        tournament=t, round_number=1, match_number=n, participant1_id=a.id, participant1_name=a.username,
        participant2_id=b.id, participant2_name=b.username, participant1_score=sa, participant2_score=sb,
        winner_id=a.id if sa >= sb else b.id, loser_id=b.id if sa >= sb else a.id,
        state='completed', completed_at=timezone.now(), lobby_info=li)


def _side(goals, **kw):
    return {'goals': goals, **kw}


@pytest.mark.django_db
def test_saved_stats_keep_only_entered_rows_and_work_out_pass_accuracy():
    t, _, p = _create_20_player_playoff_cg_tournament('fs-save')
    m = _match(t, p[0], p[1], 2, 2, 1)
    TOCMatchesService._persist_football_stats(m, {
        'decided_by': 'pens',
        'team1': {'possession_pct': 62, 'passes_attempted': 137, 'passes_completed': 115, 'penalties': 4},
        'team2': {'possession_pct': 38, 'penalties': 3},
    }, user_id=1)
    fs = Match.objects.get(pk=m.pk).lobby_info['football_stats']
    assert fs['decided_by'] == 'pens' and fs['has_penalties'] is True
    assert fs['team1']['pass_accuracy_pct'] == 84
    assert 'shots' not in fs['team1'] and 'pass_accuracy_pct' not in fs['team2']
    assert (fs['team1']['penalties'], fs['team2']['penalties']) == (4, 3)

    TOCMatchesService._persist_football_stats(m, {'decided_by': 'aet', 'team1': {'penalties': 5}, 'team2': {}}, user_id=1)
    fs = Match.objects.get(pk=m.pk).lobby_info['football_stats']
    assert fs['decided_by'] == 'aet' and fs['has_penalties'] is False and fs['team1']['penalties'] == 0


@pytest.mark.django_db
def test_hub_stats_rank_leaders_and_ignore_shootout_goals():
    t, _, p = _create_20_player_playoff_cg_tournament('fs-hub')
    a, b, c = p[0], p[1], p[2]
    full = lambda g, att, done, sot, poss: _side(g, shots=sot + 2, shots_on_target=sot, passes_attempted=att,
                                                  passes_completed=done, possession_pct=poss, tackles=3)
    _match(t, a, b, 3, 0, 1, {'team1': full(3, 100, 90, 6, 60), 'team2': full(0, 80, 40, 1, 40), 'decided_by': 'ft'})
    _match(t, a, c, 1, 1, 2, {'team1': full(1, 100, 80, 3, 55), 'team2': full(1, 90, 81, 2, 45), 'decided_by': 'pens',
                              'has_penalties': True})
    _match(t, b, c, 2, 1, 3)  # no stats entered: counts for goals only

    s = tournament_stats.build(t, viewer_ids=[a.id])
    assert s['totals'] == {'matches': 3, 'goals': 8, 'shootouts': 1, 'extra_time': 0, 'with_stats': 2,
                           'goals_per_match': '2.7'}
    top = s['featured']['rows']
    assert top[0]['value'] == 4 and top[0]['me'] is True  # shoot-out goals never count
    boards = {x['key']: x for x in s['boards']}
    assert [r['value'] for r in boards['shots_on_target']['rows']][:1] == [9]
    # Rates need two matches with stats: only the first player qualifies (170 of 200 passes).
    assert [r['value'] for r in boards['pass_accuracy']['rows']] == [85]
    assert boards['clean_sheets']['rows'][0]['value'] == 1
    assert s['records'][0]['label'] == 'Biggest win' and s['records'][0]['score'] == '3–0'


@pytest.mark.django_db
def test_pass_accuracy_never_passes_100_when_some_matches_lack_attempts():
    t, _, p = _create_20_player_playoff_cg_tournament('fs-acc')
    a, b = p[0], p[1]
    # Live bug: completed passes from every match but attempts from one gave 756%.
    _match(t, a, b, 2, 1, 1, {'team1': _side(2, passes_attempted=100, passes_completed=80),
                              'team2': _side(1, passes_completed=50)})
    _match(t, a, b, 1, 0, 2, {'team1': _side(1, passes_completed=90),
                              'team2': _side(0, passes_completed=60, pass_accuracy_pct=75)})
    _match(t, a, b, 0, 0, 3, {'team1': _side(0, passes_completed=70, pass_accuracy_pct=70),
                              'team2': _side(0, passes_attempted=90, passes_completed=99)})  # typo: more done than tried
    rows = {r['name']: r['value'] for r in {x['key']: x for x in tournament_stats.build(t)['boards']}['pass_accuracy']['rows']}
    assert all(0 <= v <= 100 for v in rows.values())
    assert rows[a.username] == 75  # (80 + 70) of (100 + 100); the match without attempts or % is left out
    assert rows[b.username] == 88  # (60 + 90) of (80 + 90)


@pytest.mark.django_db
def test_other_games_get_result_boards_and_battle_royale_gets_none():
    t, _, p = _create_20_player_playoff_cg_tournament('fs-other')
    t.game.slug = 'valorant'
    t.game.category = 'FPS'
    _match(t, p[0], p[1], 13, 7, 1, {'team1': _side(13, shots=40), 'team2': _side(7)})
    s = tournament_stats.build(t)
    assert s['football'] is False
    keys = {b['key'] for b in s['boards'] + [s.get('featured') or {'key': 'goals'}]}
    assert keys <= {'wins', 'win_rate', 'goals', 'score_diff'} and 'wins' in keys  # no football rows elsewhere
    t.format = 'battle_royale'
    assert tournament_stats.build(t) is None


@pytest.mark.django_db
def test_form_guide_and_head_to_head():
    t, _, p = _create_20_player_playoff_cg_tournament('fs-form')
    a, b, c = p[0], p[1], p[2]
    _match(t, a, b, 2, 0, 1)
    _match(t, a, c, 0, 1, 2)
    m3 = _match(t, b, a, 1, 1, 3)
    m3.winner_id = m3.loser_id = None
    m3.save(update_fields=['winner_id', 'loser_id'])
    form = tournament_stats.form_guide(t, a.id)
    assert sorted(f['r'] for f in form) == ['D', 'L', 'W'] and len(form) == 3
    h2h = tournament_stats.head_to_head(t, a.id, b.id)
    assert (h2h['a_wins'], h2h['b_wins'], h2h['draws'], h2h['total']) == (1, 0, 1, 2)
    assert tournament_stats.head_to_head(t, a.id, None) is None
