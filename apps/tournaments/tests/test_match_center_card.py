"""Match Center card: football comparison, Battle Royale lobby points, the Hub sheet fragment and the Hub row payload."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from apps.tournaments.models import Bracket, Game, Match, MatchMedia, Registration, Tournament
from apps.tournaments.views.live import _br_squad_rows, _football_compare_rows

User = get_user_model()


def test_football_compare_rows_split_each_stat_and_skip_empty_ones():
    t1 = [{'possession_pct': 58, 'shots': 14, 'shots_on_target': 0, 'passes_completed': 412, 'pass_accuracy_pct': 86, 'penalties': 0}]
    t2 = [{'possession_pct': 42, 'shots': 6, 'shots_on_target': 0, 'passes_completed': 301, 'pass_accuracy_pct': 79, 'penalties': 0}]
    out = _football_compare_rows(t1, t2)
    assert out['possession'] == {'a': 58, 'b': 42}
    assert [r['label'] for r in out['rows']] == ['Shots', 'Successful passes', 'Pass accuracy']  # 0 v 0 is dropped
    shots = out['rows'][0]
    assert (shots['a'], shots['b'], shots['a_share'], shots['b_share'], shots['lead']) == ('14', '6', 70, 30, 'a')
    assert out['rows'][2]['a'] == '86%'
    assert out['penalties'] is None
    assert _football_compare_rows([], t2) is None


@pytest.fixture
def cup(db):
    now = timezone.now()
    org = User.objects.create_user(username='mcc-org', email='mcc-org@t.test', password='x')
    me = User.objects.create_user(username='mcc-me', email='mcc-me@t.test', password='x')
    rival = User.objects.create_user(username='mcc-rival', email='mcc-rival@t.test', password='x')
    game, _ = Game.objects.get_or_create(slug='efootball', defaults={'name': 'eFootball', 'is_active': True})
    t = Tournament.objects.create(
        name='MCC Cup', slug='mcc-cup', organizer=org, game=game, format=Tournament.SINGLE_ELIM, participation_type=Tournament.SOLO,
        max_participants=8, min_participants=2, registration_start=now - timedelta(days=3), registration_end=now - timedelta(days=2),
        tournament_start=now - timedelta(hours=1), status=Tournament.LIVE)
    for user in (me, rival):
        Registration.objects.create(tournament=t, user=user, status=Registration.CONFIRMED, registration_data={})
    bracket = Bracket.objects.create(tournament=t, format=Bracket.SINGLE_ELIMINATION, total_rounds=2, total_matches=3)
    return t, bracket, me, rival, now


def test_br_lobby_without_a_group_still_uses_the_default_placement_points(cup):
    t, _bracket, me, rival, _now = cup
    m = Match.objects.create(tournament=t, round_number=1, match_number=1, state=Match.COMPLETED,
                             game_scores={'br_results': [{'participant_id': rival.id, 'placement': 2, 'kills': 3},
                                                         {'participant_id': me.id, 'placement': 1, 'kills': 5}]})
    rows = _br_squad_rows(m)
    assert [(r['display_name'], r['placement']) for r in rows] == [('mcc-me', 1), ('mcc-rival', 2)]
    assert rows[0]['placement_points'] == 15 and rows[0]['total_score'] > rows[0]['kills']


def test_match_center_card_fragment_renders_stats_and_stays_private(client, cup):
    t, bracket, me, rival, now = cup
    m = Match.objects.create(
        tournament=t, bracket=bracket, round_number=1, match_number=1, participant1_id=me.id, participant1_name='Alpha',
        participant2_id=rival.id, participant2_name='Bravo', participant1_score=2, participant2_score=1, winner_id=me.id,
        loser_id=rival.id, state=Match.COMPLETED, best_of=1, scheduled_time=now - timedelta(hours=1),
        lobby_info={'football_stats': {'team1': {'possession_pct': 60, 'shots': 9}, 'team2': {'possession_pct': 40, 'shots': 4}}})
    resp = client.get(reverse('tournaments:match_center_card', kwargs={'slug': t.slug, 'match_id': m.id}))
    assert resp.status_code == 200
    body = resp.content.decode()
    assert 'data-mcc' in body and 'Possession' in body and 'Open Match Center' in body
    assert resp['Cache-Control'].startswith('private') and resp['X-Robots-Tag'] == 'noindex'


def test_hub_rows_carry_true_best_of_group_media_flags_and_the_card_url(client, cup):
    t, bracket, me, rival, now = cup
    Tournament.objects.filter(pk=t.pk).update(format=Tournament.GROUP_PLAYOFF)  # bracket-less rows are group matches
    m = Match.objects.create(
        tournament=t, round_number=2, match_number=4, participant1_id=me.id, participant1_name='me', participant2_id=rival.id,
        participant2_name='rival', state=Match.SCHEDULED, best_of=1, scheduled_time=now + timedelta(hours=2),
        stream_url='https://www.youtube.com/watch?v=aqz-KE-bpKQ', lobby_info={'group_name': 'Group C'})
    MatchMedia.objects.create(match=m, uploaded_by_id=me.id, media_type='video', url='https://youtu.be/aqz-KE-bpKQ', is_evidence=False)
    client.force_login(me)
    data = client.get(reverse('tournaments:hub_matches_api', kwargs={'slug': t.slug})).json()
    row = next(r for r in data['active_matches'] if r['id'] == m.id)
    assert row['best_of'] == 1  # was hard-coded to 3 for every match without map data
    assert row['group_name'] == 'Group C'
    assert row['has_stream'] is True and row['has_highlights'] is True
    assert row['card_url'] == reverse('tournaments:match_center_card', kwargs={'slug': t.slug, 'match_id': m.id})
