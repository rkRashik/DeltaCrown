from apps.tournaments.services.match_read_model import shootout_score


def fs(decided_by, p1, p2):
    return {'football_stats': {'decided_by': decided_by, 'team1': {'penalties': p1}, 'team2': {'penalties': p2}}}


def test_shootout_score_only_for_penalty_decisions():
    assert shootout_score(fs('pens', 7, 8)) == [7, 8]
    assert shootout_score({'football_stats': {'has_penalties': True, 'team1': {'penalties': '5'}, 'team2': {'penalties': 4}}}) == [5, 4]
    assert shootout_score(fs('ft', 0, 0)) is None
    assert shootout_score(fs('pens', 3, 3)) is None  # unfinished or bad data: show nothing rather than a level shoot-out
    assert shootout_score(fs('pens', 'x', 2)) is None
    assert shootout_score(None) is None and shootout_score({}) is None
