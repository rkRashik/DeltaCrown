"""Group stage + playoffs for the attendance counts of a 24-player eFootball event."""
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from apps.brackets.models import Bracket
from apps.games.models import Game, GameTournamentConfig
from apps.tournaments.api.toc.brackets_service import TOCBracketsService
from apps.tournaments.api.toc.matches_service import TOCMatchesService
from apps.tournaments.consumers.group_draw_consumer import GroupDrawConsumer
from apps.tournaments.models import Group, GroupStage, GroupStanding, Match, Registration, Tournament
from apps.tournaments.services.tournament_service import TournamentService
from apps.tournaments.services.group_stage_service import GroupStageService

pytestmark = pytest.mark.django_db
User = get_user_model()


@pytest.fixture
def efootball():
    game = Game.objects.create(name='eFootball', slug='efootball', default_team_size=1,
                               profile_id_field='ingame_id', default_result_type='map_score', is_active=True)
    # Same scoring configuration seed_games installs: points are not listed as a tiebreaker.
    GameTournamentConfig.objects.create(game=game, default_scoring_type='GOALS',
                                        default_tiebreakers=['goal_difference', 'goals_scored'])
    return game


def _event(game, players, groups):
    now = timezone.now()
    organizer = User.objects.create_user(username='gp-org', email='gp-org@example.test')
    t = Tournament.objects.create(
        name='Kickoff', slug='kickoff', organizer=organizer, game=game, format=Tournament.GROUP_PLAYOFF,
        participation_type=Tournament.SOLO, max_participants=24, min_participants=8, status=Tournament.LIVE,
        registration_start=now - timedelta(days=2), registration_end=now - timedelta(days=1),
        tournament_start=now - timedelta(hours=1), tournament_end=now + timedelta(days=1))
    users = [User.objects.create_user(username=f'gp{i:02d}', email=f'gp{i:02d}@example.test') for i in range(players)]
    for u in users:
        Registration.objects.create(tournament=t, user=u, status=Registration.CONFIRMED, registration_data={})
    GroupStageService.configure_groups(t.id, groups)
    GroupStage.objects.create(tournament=t, name='Group Stage', num_groups=groups, group_size=4,
                              format='round_robin', advancement_count_per_group=2)
    ordered = list(Group.objects.filter(tournament=t, is_deleted=False).order_by('display_order'))
    for i, u in enumerate(users):
        GroupStanding.objects.create(group=ordered[i % groups], user=u, rank=0, points=0)
    return organizer, t


def _score(t, organizer, match, a, b):
    TOCMatchesService.submit_score(match.id, t, p1_score=a, p2_score=b, user_id=organizer.id)


def _knockout(t):
    return Match.objects.filter(tournament=t, bracket__isnull=False, is_deleted=False)


@pytest.mark.parametrize('players,groups', [(8, 2), (10, 3), (12, 3), (16, 4), (20, 5), (24, 6)])
def test_group_stage_to_champion(efootball, players, groups):
    organizer, t = _event(efootball, players, groups)
    GroupStageService.generate_group_matches(GroupStage.objects.get(tournament=t).id)
    # The earlier-registered player always wins 2-0, so every table is unambiguous.
    for m in list(Match.objects.filter(tournament=t)):
        first_is_stronger = m.participant1_id < m.participant2_id
        _score(t, organizer, m, *((2, 0) if first_is_stronger else (0, 2)))

    groups_qs = list(Group.objects.filter(tournament=t, is_deleted=False).order_by('display_order'))
    winners, runners = set(), set()
    for g in groups_qs:
        members = sorted(g.standings.filter(is_deleted=False).values_list('user_id', flat=True))
        winners.add(members[0])
        runners.add(members[1])

    bracket = Bracket.objects.get(tournament=t)  # generated when the last group result lands
    first_round = list(_knockout(t).filter(round_number=1))
    playing = {p for m in first_round for p in (m.participant1_id, m.participant2_id)}
    assert playing <= winners | runners
    byes = (winners | runners) - playing
    slots = 2 ** bracket.total_rounds
    assert len(byes) == slots - 2 * groups
    assert len(byes & winners) == min(len(byes), groups), 'group winners get byes first'

    group_of = {s.user_id: s.group_id for s in GroupStanding.objects.filter(group__tournament=t, is_deleted=False)}
    played = 0
    for round_number in range(1, bracket.total_rounds + 1):
        matches = list(_knockout(t).filter(round_number=round_number))
        for m in matches:
            if groups % 2 == 0 and round_number < bracket.total_rounds:
                assert group_of[m.participant1_id] != group_of[m.participant2_id], 'group rematch before the final'
            _score(t, organizer, m, 2, 1)
            played += 1
    assert played == 2 * groups - 1
    final = _knockout(t).get(round_number=bracket.total_rounds)
    assert final.winner_id


def test_points_outrank_goal_difference(efootball):
    organizer, t = _event(efootball, 8, 2)
    stage = GroupStage.objects.get(tournament=t)
    GroupStageService.generate_group_matches(stage.id)
    group = Group.objects.filter(tournament=t, is_deleted=False).order_by('display_order').first()
    a, b, c, d = sorted(group.standings.values_list('user_id', flat=True))
    # a: three 1-0 wins (9 pts, +3). d: one 9-0 win and two 0-1 defeats (3 pts, +7).
    results = {(a, b): (1, 0), (a, c): (1, 0), (a, d): (1, 0), (d, b): (9, 0), (b, c): (1, 1), (c, d): (1, 0)}
    for m in Match.objects.filter(tournament=t, lobby_info__group_id=group.id):
        p1, p2 = m.participant1_id, m.participant2_id
        x, y = results[(p1, p2)] if (p1, p2) in results else tuple(reversed(results[(p2, p1)]))
        _score(t, organizer, m, x, y)
    GroupStageService.calculate_group_standings(stage.id)
    ranked = list(group.standings.filter(is_deleted=False).order_by('rank').values_list('user_id', flat=True))
    assert ranked[:2] == [a, c]  # c has 4 points; d has 3 despite the better goal difference


def test_goals_scored_breaks_a_points_and_difference_tie(efootball):
    organizer, t = _event(efootball, 8, 2)
    stage = GroupStage.objects.get(tournament=t)
    GroupStageService.generate_group_matches(stage.id)
    group = Group.objects.filter(tournament=t, is_deleted=False).order_by('display_order').first()
    a, b, c, d = sorted(group.standings.values_list('user_id', flat=True))
    # a and b: 7 pts, +2; b scored more.
    results = {(a, b): (0, 0), (a, c): (1, 0), (a, d): (1, 0), (b, c): (3, 2), (b, d): (4, 3), (c, d): (0, 0)}
    for m in Match.objects.filter(tournament=t, lobby_info__group_id=group.id):
        p1, p2 = m.participant1_id, m.participant2_id
        x, y = results[(p1, p2)] if (p1, p2) in results else tuple(reversed(results[(p2, p1)]))
        _score(t, organizer, m, x, y)
    GroupStageService.calculate_group_standings(stage.id)
    ranked = list(group.standings.filter(is_deleted=False).order_by('rank').values_list('user_id', flat=True))
    assert ranked[:2] == [b, a]


def test_a_finalized_live_draw_cannot_be_drawn_again(efootball, monkeypatch):
    monkeypatch.setattr('channels.db.close_old_connections', lambda: None)  # keeps the test transaction open
    organizer, t = _event(efootball, 8, 2)
    GroupStanding.objects.filter(group__tournament=t).delete()
    users = list(Registration.objects.filter(tournament=t).values_list('user_id', flat=True))
    consumer = GroupDrawConsumer()
    consumer.tournament_id, consumer.user = t.id, organizer
    consumer.send_json = AsyncMock()
    assignments = {letter: [{'user_id': u, 'registration_id': None} for u in users[i::2]]
                   for i, letter in enumerate('AB')}
    result = async_to_sync(consumer._commit_assignments)(assignments, [])
    assert result['total_matches'] == Match.objects.filter(tournament=t).count() == 12  # 2 groups of 4
    late = async_to_sync(consumer._committed_snapshot)()
    assert late['total_matches'] == 12 and late['seed_hash']
    assert late['finalized'] and sorted(map(len, late['assignments'].values())) == [4, 4]
    assert GroupStage.objects.get(tournament=t).state == 'active'  # blocks the console's re-draw too

    async_to_sync(consumer._handle_init_draw)({'group_architecture': {'num_groups': 2, 'group_size': 4}})
    assert consumer.send_json.await_args.args[0]['type'] == 'error'
    assert GroupStanding.objects.filter(group__tournament=t, is_deleted=False).count() == 8


@pytest.mark.django_db
def test_a_player_can_find_and_use_withdraw_on_a_free_event(efootball, client):
    _, t = _event(efootball, players=4, groups=2)
    Tournament.objects.filter(pk=t.pk).update(  # back to before the event
        status=Tournament.REGISTRATION_OPEN, tournament_start=timezone.now() + timedelta(days=3))
    player = Registration.objects.filter(tournament=t).first().user
    client.force_login(player)
    url = reverse('tournaments:withdraw_registration', args=[t.slug])
    assert url in client.get(reverse('tournaments:detail', args=[t.slug])).content.decode()
    page = client.post(url, {'reason': 'busy'}, follow=True).content.decode()
    assert 'withdrawn successfully' in page and 'refund' not in page.split('withdrawn successfully')[1][:120]


@pytest.mark.django_db
def test_open_check_in_is_the_next_step_before_any_match_exists(efootball):
    from apps.tournaments.views.hub import _resolve_hub_command_center
    _, t = _event(efootball, players=4, groups=2)
    reg = Registration.objects.filter(tournament=t).first()
    card = _resolve_hub_command_center(t, reg, reg.user, check_in_status='open')
    assert (card['show'], card['state_key'], card['cta_action']) == (True, 'check_in', 'check_in')
    closed = _resolve_hub_command_center(t, reg, reg.user, check_in_status='closed')
    assert closed['cta_action'] != 'check_in'


@pytest.mark.django_db
def test_the_public_draw_counts_only_confirmed_players(efootball, client):
    _, t = _event(efootball, players=4, groups=2)
    Registration.objects.filter(pk=Registration.objects.filter(tournament=t).first().pk).update(status=Registration.CANCELLED)
    assert client.get(reverse('tournaments:group_draw_live', args=[t.slug])).context['player_count'] == 3


@pytest.mark.django_db
def test_draw_pages_load_the_script_behind_their_buttons(efootball, client):
    organizer, t = _event(efootball, players=4, groups=2)
    client.force_login(organizer)
    for name in ('group_draw_director', 'group_draw_live'):
        assert 'js/csp-delegator' in client.get(reverse(f'tournaments:{name}', args=[t.slug])).content.decode()


@pytest.mark.django_db
def test_conflicting_reports_reach_the_dispute_queue(efootball, client):
    from apps.tournaments.models.dispute import DisputeRecord
    _, t = _event(efootball, players=4, groups=2)
    a, b = [r.user for r in Registration.objects.filter(tournament=t)[:2]]
    match = Match.objects.create(tournament=t, round_number=1, match_number=1, state=Match.LIVE,
                                 participant1_id=a.id, participant2_id=b.id, scheduled_time=timezone.now())
    url = reverse('tournaments:match_room_workflow', args=[t.slug, match.id])

    def report(user, mine, theirs):
        client.force_login(user)
        r = client.post(url, {'action': 'submit_result', 'score_for': mine, 'score_against': theirs},
                        content_type='application/json')
        assert r.status_code == 200, r.content

    report(a, 2, 0)
    report(b, 3, 1)  # both claim the win
    queue = DisputeRecord.objects.filter(submission__match=match)
    assert [d.status for d in queue] == [DisputeRecord.OPEN]


@pytest.mark.django_db
def test_a_playoff_match_cannot_end_level(efootball):
    organizer, t = _event(efootball, players=8, groups=2)
    GroupStageService.generate_group_matches(GroupStage.objects.get(tournament=t).id)
    for m in Match.objects.filter(tournament=t, bracket__isnull=True):
        _score(t, organizer, m, 1, 1)  # group matches may be drawn
    # Every group is dead level, so nothing is drawn until the organizer decides.
    assert not _knockout(t).exists()
    for group in TOCBracketsService.get_groups(t)['groups']:
        TOCBracketsService.resolve_group_tie(
            t, organizer, group_id=group['id'], reason='Deciding matches played',
            order=[row['participant_id'] for row in group['unresolved_ties'][0]],
        )
    TournamentService.transition_to_knockout_stage(t.id)
    match = _knockout(t).order_by('round_number', 'match_number').first()
    with pytest.raises(ValueError, match='Tied scores require'):
        _score(t, organizer, match, 1, 1)
    TOCMatchesService.submit_score(match.id, t, p1_score=1, p2_score=1, user_id=organizer.id, winner_side=2)
    match.refresh_from_db()
    assert match.winner_id == match.participant2_id


@pytest.mark.django_db
def test_public_results_show_zero_scores_and_count_only_players(efootball, client):
    organizer, t = _event(efootball, players=4, groups=2)
    GroupStageService.generate_group_matches(GroupStage.objects.get(tournament=t).id)
    for m in Match.objects.filter(tournament=t):
        _score(t, organizer, m, 0, 0)
    Registration.objects.create(tournament=t, user=organizer, status=Registration.CANCELLED, registration_data={})
    Tournament.objects.filter(pk=t.pk).update(status=Tournament.COMPLETED)
    page = client.get(reverse('tournaments:results', args=[t.slug]))
    assert page.context['stats']['total_participants'] == 4
    assert '0 - 0' in ' '.join(page.content.decode().split())


@pytest.mark.django_db
def test_an_oversized_prize_is_refused_and_nothing_is_stored(efootball):
    from django.core.exceptions import ValidationError
    from apps.tournaments.services.prize_config_service import PrizeConfigService
    _, t = _event(efootball, players=4, groups=2)
    with pytest.raises(ValidationError, match='below'):
        PrizeConfigService.save_config(t, {'currency': 'BDT', 'fiat_pool': 1500, 'coin_pool': 15001000500})
    t.refresh_from_db()
    assert 'prizes' not in (t.config or {})


def test_the_event_cannot_be_drawn_or_go_live_below_its_minimum(efootball, monkeypatch):
    from apps.tournaments.services.lifecycle_service import TournamentLifecycleService
    monkeypatch.setattr('channels.db.close_old_connections', lambda: None)
    organizer, t = _event(efootball, 8, 2)
    GroupStanding.objects.filter(group__tournament=t).delete()
    Registration.objects.filter(pk=Registration.objects.filter(tournament=t).first().pk).update(
        status=Registration.CANCELLED)
    Tournament.objects.filter(pk=t.pk).update(status=Tournament.REGISTRATION_CLOSED)
    t.refresh_from_db()
    allowed, why = TournamentLifecycleService.can_transition(t, Tournament.LIVE)
    assert not allowed and 'minimum is 8' in why
    consumer = GroupDrawConsumer()
    consumer.tournament_id, consumer.user = t.id, organizer
    consumer.send_json = AsyncMock()
    async_to_sync(consumer._handle_init_draw)({'group_architecture': {'num_groups': 2, 'group_size': 4}})
    assert 'at least 8' in consumer.send_json.await_args.args[0]['message']


def _outage_match(efootball, require_evidence):
    from django.db.models import Sum
    _, t = _event(efootball, players=4, groups=2)
    Tournament.objects.filter(pk=t.pk).update(config={'lobby_policy': {'require_match_evidence': require_evidence}})
    a, b = [r.user for r in Registration.objects.filter(tournament=t)[:2]]
    match = Match.objects.create(tournament=t, round_number=1, match_number=1, state=Match.LIVE,
                                 participant1_id=a.id, participant2_id=b.id, scheduled_time=timezone.now())
    played = GroupStanding.objects.aggregate(n=Sum('matches_played'))['n']
    return t, match, a, b, reverse('tournaments:match_room_workflow', args=[t.slug, match.id]), played


def _report_with_proof(client, url, user, mine, theirs):
    from django.core.files.uploadedfile import SimpleUploadedFile
    client.force_login(user)
    proof = SimpleUploadedFile('proof.png', b'\x89PNG\r\n\x1a\n' + b'0' * 64, content_type='image/png')
    r = client.post(url, {'action': 'submit_result', 'score_for': mine, 'score_against': theirs, 'proof': proof})
    assert r.status_code == 200, r.content
    return r.json()


@pytest.mark.django_db
def test_storage_outage_cannot_bypass_required_evidence(efootball, client):
    """Matching scores, evidence required, image could not be stored: held for the organizer, nothing finalized."""
    from unittest.mock import patch
    from django.db.models import Sum
    from apps.tournaments.models.dispute import DisputeRecord
    t, match, a, b, url, played = _outage_match(efootball, require_evidence=True)
    with patch('apps.common.media.origin.is_open', return_value=True):
        _report_with_proof(client, url, a, 2, 0)
        reply = _report_with_proof(client, url, b, 0, 2)  # exactly mirrored
    assert 'organizer must approve' in reply['message']
    match.refresh_from_db()
    assert match.state == Match.PENDING_RESULT and match.winner_id is None
    assert [d.status for d in DisputeRecord.objects.filter(submission__match=match)] == [DisputeRecord.OPEN]
    assert not any(s.proof_screenshot for s in match.result_submissions.all())
    assert GroupStanding.objects.aggregate(n=Sum('matches_played'))['n'] == played
    assert not _knockout(t).exists()


@pytest.mark.django_db
def test_storage_outage_still_finalizes_when_evidence_is_optional(efootball, client):
    from unittest.mock import patch
    t, match, a, b, url, _ = _outage_match(efootball, require_evidence=False)
    with patch('apps.common.media.origin.is_open', return_value=True):
        _report_with_proof(client, url, a, 2, 0)
        reply = _report_with_proof(client, url, b, 0, 2)
    assert 'temporarily unavailable' in reply['message']
    match.refresh_from_db()
    assert match.state == Match.COMPLETED and match.winner_id == a.id
