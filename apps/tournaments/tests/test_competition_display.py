"""Public display switches, stats settings, Hub planned fixtures and player-entered stats (TCR-19 to TCR-24)."""
import pytest
from django.urls import reverse

from apps.tournaments.services import competition_display
from apps.tournaments.tests.test_playoff_cross_group_e2e import _create_20_player_playoff_cg_tournament
from apps.tournaments.views.match_room import _merge_player_stats


@pytest.mark.django_db
def test_defaults_and_save_ignore_unknown_values():
    t, _, _ = _create_20_player_playoff_cg_tournament('cd-save')
    assert competition_display.public_display(t) == {
        'private': False, 'bracket': True, 'standings': True, 'results': True, 'stats': True}
    assert competition_display.stats_settings(t) == {'boards': None, 'extra_time': True, 'player_stats': 'off'}

    out = competition_display.save(t, {
        'public_display': {'stats': False, 'nonsense': True},
        'match_stats': {'boards': ['goals', 'shots'], 'extra_time': False, 'player_stats': 'sometimes'},
    })
    assert out['public_display']['stats'] is False and 'nonsense' not in out['public_display']
    assert out['match_stats'] == {'boards': ['goals', 'shots'], 'extra_time': False, 'player_stats': 'off'}
    assert competition_display.is_public(t, 'bracket') and not competition_display.is_public(t, 'stats')
    competition_display.save(t, {'public_display': {'private': True}})
    assert not competition_display.is_public(t, 'bracket')


@pytest.mark.django_db
def test_private_event_pages_send_outsiders_back_but_not_players(client):
    t, organizer, players = _create_20_player_playoff_cg_tournament('cd-gate')
    competition_display.save(t, {'public_display': {'private': True}})
    url = reverse('tournaments:leaderboard', args=[t.slug])
    detail = reverse('tournaments:detail', args=[t.slug])

    def sent_back():
        resp = client.get(url)
        return resp.status_code == 302 and resp['Location'] == detail

    assert sent_back()
    client.force_login(players[0])
    assert not sent_back()
    client.force_login(organizer)
    assert not sent_back()


def test_player_stats_never_overwrite_organizer_stats_and_first_report_wins():
    li = {}
    _merge_player_stats(li, 1, {'mine': {'goals': 2, 'passes_attempted': 100, 'passes_completed': 80},
                                'theirs': {'goals': 1}}, user_id=5)
    fs = li['football_stats']
    assert fs['source'] == 'player' and fs['team1']['pass_accuracy_pct'] == 80 and fs['team2']['goals'] == 1
    _merge_player_stats(li, 2, {'mine': {'goals': 9, 'shots': 4}, 'theirs': {'goals': 7}}, user_id=6)
    assert li['football_stats']['team2'] == {'goals': 1, 'shots': 4}  # first report kept, new rows added
    assert li['football_stats']['team1']['goals'] == 2

    organizer = {'football_stats': {'team1': {'goals': 3}, 'team2': {}, 'decided_by': 'ft', 'updated_by': 1}}
    _merge_player_stats(organizer, 1, {'mine': {'goals': 5}, 'theirs': {}}, user_id=5)
    assert organizer['football_stats']['team1'] == {'goals': 3} and 'source' not in organizer['football_stats']


@pytest.mark.django_db
def test_detail_stats_tab_follows_the_public_stats_switch(client):
    from django.utils import timezone
    from apps.tournaments.models import Match
    t, _, p = _create_20_player_playoff_cg_tournament('cd-tab')
    t.status = 'live'
    t.save(update_fields=['status'])
    Match.objects.create(tournament=t, round_number=1, match_number=1, participant1_id=p[0].id,
                         participant1_name=p[0].username, participant2_id=p[1].id, participant2_name=p[1].username,
                         participant1_score=3, participant2_score=1, winner_id=p[0].id, loser_id=p[1].id,
                         state='completed', completed_at=timezone.now())
    url = reverse('tournaments:detail', args=[t.slug])
    assert 'id="dx-p-stats"' in client.get(url).content.decode()
    competition_display.save(t, {'public_display': {'stats': False}})
    assert 'id="dx-p-stats"' not in client.get(url).content.decode()
