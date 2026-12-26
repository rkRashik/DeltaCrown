"""OL-001..OL-004 regression tests: winner identity, BR lobby results, group configuration, group standings."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from apps.games.models import Game
from apps.tournaments.models import Match, Registration, Tournament
from apps.tournaments.services.bracket_service import BracketService
from apps.tournaments.models.result import TournamentResult
from apps.tournaments.services.placement_service import PlacementService
from apps.tournaments.services.winner_service import WinnerDeterminationService

User = get_user_model()


def _tournament(organizer, game, slug, *, fmt=Tournament.SINGLE_ELIMINATION, ptype=Tournament.SOLO, status=Tournament.LIVE):
    now = timezone.now()
    return Tournament.objects.create(
        name=f'IT {slug}', slug=slug, organizer=organizer, game=game, format=fmt, participation_type=ptype,
        max_participants=16, min_participants=2, prize_pool=Decimal('0'), prize_currency='BDT',
        registration_start=now - timedelta(days=10), registration_end=now - timedelta(days=5),
        tournament_start=now - timedelta(days=1), status=status)


@pytest.fixture
def organizer(db):
    return User.objects.create_user(username='it_org', email='it_org@test.test', password='x')


@pytest.fixture
def game(db):
    return Game.objects.create(slug='it-game', name='IT Game', is_active=True)


def _solo_registrations(tournament, names):
    """Each registration's primary key equals the NEXT player's user id, so a mixed-up id convention names the wrong person."""
    users = [User.objects.create_user(username=n, email=f'{n}@t.test', password='x') for n in names]
    regs = [Registration.objects.create(id=u.id + 1, tournament=tournament, user=u, status=Registration.CONFIRMED, registration_data={})
            for u in users]
    assert all(r.id != r.user_id for r in regs)
    return regs


def _play_to_final(tournament, regs, *, id_of):
    """Generate a 4-player bracket whose participant ids follow ``id_of`` and play it to the final; return (final, champion name)."""
    from apps.tournaments.services.match_service import MatchService
    participants = [{'id': id_of(r), 'name': r.user.username, 'seed': i} for i, r in enumerate(regs, 1)]
    bracket = BracketService.generate_bracket(tournament.id, 'single-elimination', 'manual', participants=participants)
    BracketService.create_matches_from_bracket(bracket)
    for m in list(Match.objects.filter(bracket=bracket, round_number=1).order_by('match_number')):
        MatchService.organizer_submit_score(m, 2, 1)
        BracketService.update_bracket_after_match(m)
    final = Match.objects.filter(bracket=bracket).order_by('-round_number', 'match_number').first()
    assert final.round_number == 2
    champion = final.participant2_name
    MatchService.organizer_submit_score(final, 1, 3)  # the second named finalist wins
    BracketService.update_bracket_after_match(final)
    final.refresh_from_db()
    return final, champion


@pytest.mark.django_db
@pytest.mark.parametrize('convention', ['registration_id', 'user_id'])
class TestOL001WinnerIdentity:
    """The champion is the person who won the final, whichever id convention the generator stored."""

    def _setup(self, organizer, game, convention):
        t = _tournament(organizer, game, f'it-champion-{convention}')
        regs = _solo_registrations(t, ['aria', 'bruno', 'chen', 'dara'])
        id_of = (lambda r: r.id) if convention == 'registration_id' else (lambda r: r.user_id)
        final, champion = _play_to_final(t, regs, id_of=id_of)
        TournamentResult.objects.filter(tournament=t).delete()  # recompute from the played final, not from a hook's earlier write
        Tournament.objects.filter(pk=t.pk).update(status=Tournament.LIVE)
        t.refresh_from_db()
        return t, final, champion

    def test_winner_determination_names_the_final_winner(self, organizer, game, convention):
        t, final, champion = self._setup(organizer, game, convention)
        result = WinnerDeterminationService(t, organizer).determine_winner()
        assert result.winner.user.username == champion
        assert result.runner_up.user.username == final.participant1_name

    def test_placement_backfill_names_the_final_winner(self, organizer, game, convention):
        t, final, champion = self._setup(organizer, game, convention)
        result = PlacementService._backfill_result_from_completed_final(t)
        assert result.winner.user.username == champion
        assert result.runner_up.user.username == final.participant1_name


def _group_tournament(organizer, game, slug, players=8):
    t = _tournament(organizer, game, slug, fmt=Tournament.GROUP_PLAYOFF, status=Tournament.REGISTRATION_CLOSED)
    _solo_registrations(t, [f'{slug}-p{i}' for i in range(players)])
    return t


@pytest.mark.django_db
class TestOL003ConfigureGroups:
    """Configure Groups crashed on a field GroupStanding does not have (deleted_at)."""

    def test_service_configures_and_reconfigures(self, organizer, game):
        from apps.tournaments.models import Group
        from apps.tournaments.services.group_stage_service import GroupStageService
        t = _group_tournament(organizer, game, 'it-cfg')
        groups = GroupStageService.configure_groups(t.id, num_groups=2, advancement_count=2)
        assert [g.name for g in groups] == ['Group A', 'Group B']
        GroupStageService.draw_groups(t.id)
        again = GroupStageService.configure_groups(t.id, num_groups=4, advancement_count=1)  # re-configure after a draw
        assert len(again) == 4
        live = Group.objects.filter(tournament=t, is_deleted=False)
        assert live.count() == 4 and all(not g.standings.filter(is_deleted=False).exists() for g in live)

    def test_toc_endpoint_saves_and_returns_groups(self, organizer, game):
        from rest_framework.test import APIClient
        t = _group_tournament(organizer, game, 'it-cfg-api')
        c = APIClient()
        c.force_authenticate(organizer)
        r = c.post(f'/api/toc/{t.slug}/groups/configure/', {'num_groups': 2, 'group_size': 4, 'advancement_count': 2}, format='json')
        assert r.status_code == 200, r.content
        bad = c.post(f'/api/toc/{t.slug}/groups/configure/', {'num_groups': 17, 'group_size': 4, 'advancement_count': 2}, format='json')
        assert bad.status_code == 400

    def test_unsupported_format_is_refused_cleanly(self, organizer, game):
        from django.core.exceptions import ValidationError
        from apps.tournaments.services.group_stage_service import GroupStageService
        t = _tournament(organizer, game, 'it-cfg-se')
        _solo_registrations(t, [f'se{i}' for i in range(4)])
        with pytest.raises(ValidationError):
            GroupStageService.configure_groups(t.id, num_groups=2)


@pytest.mark.django_db
class TestOL004GroupStandings:
    """The public group standings page returned HTTP 500 (invalid prefetch of a non-relation)."""

    def _configured(self, organizer, game, slug):
        from apps.tournaments.services.group_stage_service import GroupStageService
        t = _group_tournament(organizer, game, slug)
        GroupStageService.configure_groups(t.id, num_groups=2, advancement_count=2)
        GroupStageService.draw_groups(t.id)
        return t

    def test_unconfigured_groups_redirect_not_500(self, client, organizer, game):
        t = _group_tournament(organizer, game, 'it-st-none')
        r = client.get(reverse('tournaments:group_standings', kwargs={'slug': t.slug}))
        assert r.status_code == 302 and r['Location'] == reverse('tournaments:detail', kwargs={'slug': t.slug}) + '#standings'

    def test_drawn_groups_open_the_detail_table(self, client, organizer, game):
        t = self._configured(organizer, game, 'it-st-drawn')
        r = client.get(reverse('tournaments:group_standings', kwargs={'slug': t.slug}))
        assert r.status_code == 302 and r['Location'].endswith('/#standings')

    def test_standings_follow_completed_results(self, client, organizer, game):
        from apps.tournaments.models import Group
        t = self._configured(organizer, game, 'it-st-played')
        group = Group.objects.filter(tournament=t, is_deleted=False).order_by('display_order').first()
        standings = list(group.standings.filter(is_deleted=False).select_related('user'))
        winner, loser = standings[0], standings[1]
        match = Match.objects.create(
            tournament=t, round_number=1, match_number=1, state=Match.SCHEDULED,
            participant1_id=winner.user_id, participant1_name=winner.user.username,
            participant2_id=loser.user_id, participant2_name=loser.user.username,
            lobby_info={'group_id': group.id, 'group_name': group.name})
        match.state, match.participant1_score, match.participant2_score = Match.COMPLETED, 2, 0
        match.winner_id, match.loser_id = winner.user_id, loser.user_id
        match.save()
        # the completion signal recalculates the group; no page visit is needed
        winner.refresh_from_db()
        assert winner.matches_won == 1 and winner.points == 3


def _br_event(organizer, game, slug, squads=4, lobbies=2):
    from apps.tournaments.services.format_strategy import BattleRoyaleStrategy
    t = _tournament(organizer, game, slug, fmt=Tournament.BATTLE_ROYALE, ptype=Tournament.TEAM)
    for team_id in range(901, 901 + squads):
        Registration.objects.create(tournament=t, team_id=team_id, status=Registration.CONFIRMED, registration_data={})
    BattleRoyaleStrategy().generate_fixtures(t, {'lobbies_per_match_day': lobbies})
    return t, list(Match.objects.filter(tournament=t).order_by('match_number'))


def _rows(*triples):
    return [{'participant_id': p, 'placement': pl, 'kills': k} for p, pl, k in triples]


@pytest.mark.django_db
class TestOL002BattleRoyaleLobbyResults:
    """Every BR lobby result violated chk_match_completed_has_winner (winner set, loser missing)."""

    def test_valid_lobby_completes_and_scores_the_leaderboard(self, organizer, game):
        from apps.tournaments.models import GroupStanding
        from apps.tournaments.services.br_scoring_service import BRScoringService
        t, (lobby1, lobby2) = _br_event(organizer, game, 'it-br-ok')
        BRScoringService.apply_lobby_results(lobby1, _rows((901, 2, 5), (902, 1, 3), (903, 4, 0), (904, 3, 7)))
        lobby1.refresh_from_db()
        assert lobby1.state == Match.COMPLETED
        assert (lobby1.winner_id, lobby1.loser_id) == (902, 903)  # best and worst placed squads
        BRScoringService.apply_lobby_results(lobby2, _rows((901, 1, 10), (902, 5, 1), (903, 2, 2), (904, 3, 4)))
        board = {s.team_id: s for s in GroupStanding.objects.filter(group__tournament=t, is_deleted=False)}
        # default matrix 1st=15 2nd=12 3rd=10 4th=8 5th=6, 1 point per kill
        assert board[901].points == (12 + 5) + (15 + 10)
        assert board[902].points == (15 + 3) + (6 + 1)
        assert board[901].rank == 1 and board[901].matches_played == 2
        teams = dict(Registration.objects.filter(tournament=t).values_list('pk', 'team_id'))
        assert [teams[row['registration_id']] for row in PlacementService.build_final_standings(t)] == [
            s.team_id for s in sorted(board.values(), key=lambda s: s.rank)]

    def test_lobby_may_have_gaps_in_placements(self, organizer, game):
        from apps.tournaments.services.br_scoring_service import BRScoringService
        t, (lobby1, _) = _br_event(organizer, game, 'it-br-gaps')
        BRScoringService.apply_lobby_results(lobby1, _rows((901, 3, 1), (902, 9, 0), (903, 14, 2)))  # other squads outside the event
        lobby1.refresh_from_db()
        assert (lobby1.winner_id, lobby1.loser_id) == (901, 903)

    @pytest.mark.parametrize('rows,fragment', [
        (_rows((901, 1, 0), (902, 1, 0)), 'placement'),          # two squads cannot share a finish
        (_rows((901, 1, 0), (999, 2, 0)), 'leaderboard'),        # a squad that is not in the event
        (_rows((901, 1, 0)), 'at least two'),                    # a lobby needs a field
        (_rows((901, 0, 0), (902, 2, 0)), 'placement'),
        (_rows((901, 1, -1), (902, 2, 0)), 'kills'),
    ])
    def test_invalid_results_are_refused_and_leave_nothing_behind(self, organizer, game, rows, fragment):
        from django.core.exceptions import ValidationError
        from apps.tournaments.models import GroupStanding
        from apps.tournaments.services.br_scoring_service import BRScoringService
        t, (lobby1, _) = _br_event(organizer, game, 'it-br-bad')
        with pytest.raises(ValidationError) as exc:
            BRScoringService.apply_lobby_results(lobby1, rows)
        assert fragment in str(exc.value).lower()
        lobby1.refresh_from_db()
        assert lobby1.state == Match.SCHEDULED and not lobby1.game_scores and lobby1.winner_id is None
        assert not GroupStanding.objects.filter(group__tournament=t, matches_played__gt=0).exists()

    def test_resubmitting_a_lobby_replaces_it_without_double_counting(self, organizer, game):
        from apps.tournaments.models import GroupStanding
        from apps.tournaments.services.br_scoring_service import BRScoringService
        t, (lobby1, _) = _br_event(organizer, game, 'it-br-redo')
        first = _rows((901, 1, 4), (902, 2, 2), (903, 3, 1), (904, 4, 0))
        BRScoringService.apply_lobby_results(lobby1, first)
        BRScoringService.apply_lobby_results(lobby1, first)
        assert GroupStanding.objects.get(group__tournament=t, team_id=901).points == 15 + 4
        BRScoringService.apply_lobby_results(lobby1, _rows((901, 2, 4), (902, 1, 2), (903, 3, 1), (904, 4, 0)))  # correction
        assert GroupStanding.objects.get(group__tournament=t, team_id=901).points == 12 + 4
        assert GroupStanding.objects.get(group__tournament=t, team_id=901).matches_played == 1

    def test_toc_endpoint_accepts_valid_and_explains_invalid(self, organizer, game):
        from rest_framework.test import APIClient
        t, (lobby1, _) = _br_event(organizer, game, 'it-br-api')
        c = APIClient()
        c.force_authenticate(organizer)
        url = f'/api/toc/{t.slug}/brackets/br-score-entry/'
        bad = c.post(url, {'match_id': lobby1.id, 'results': _rows((901, 1, 0), (902, 1, 0))}, format='json')
        assert bad.status_code == 400 and 'placement' in bad.json()['error'].lower()
        ok = c.post(url, {'match_id': lobby1.id, 'results': _rows((901, 1, 3), (902, 2, 0), (903, 3, 0), (904, 4, 0))}, format='json')
        assert ok.status_code == 200, ok.content


@pytest.mark.django_db
def test_second_finalization_returns_the_first_result_unchanged(organizer, game):
    t = _tournament(organizer, game, 'it-final-twice')
    final, champion = _play_to_final(t, _solo_registrations(t, ['aria', 'bruno', 'chen', 'dara']), id_of=lambda r: r.id)
    TournamentResult.objects.filter(tournament=t).delete()
    Tournament.objects.filter(pk=t.pk).update(status=Tournament.LIVE)
    t.refresh_from_db()
    first = WinnerDeterminationService(t, organizer).determine_winner()
    again = WinnerDeterminationService(t, organizer).determine_winner()
    assert first.pk == again.pk and TournamentResult.objects.filter(tournament=t).count() == 1
    assert again.winner.user.username == champion


@pytest.mark.django_db
def test_incomplete_final_is_never_presented_as_a_champion(organizer, game):
    from django.core.exceptions import ValidationError
    t = _tournament(organizer, game, 'it-unfinished')
    regs = _solo_registrations(t, ['aria', 'bruno', 'chen', 'dara'])
    BracketService.generate_bracket(t.id, 'single-elimination', 'manual',
                                    participants=[{'id': r.id, 'name': r.user.username, 'seed': i} for i, r in enumerate(regs, 1)])
    with pytest.raises(ValidationError):
        WinnerDeterminationService(t, organizer).determine_winner()
    assert not TournamentResult.objects.filter(tournament=t).exists()


@pytest.mark.django_db
class TestOL005NoEarlyFinalization:
    """A format that creates later rounds or stages on demand must not be finalized when only the existing ones are done."""

    def _finish_all(self, t):
        from apps.tournaments.services.match_service import MatchService
        for _ in range(3):  # later matches can appear as earlier ones complete
            for m in Match.objects.filter(tournament=t, is_deleted=False).exclude(state=Match.COMPLETED):
                try:
                    MatchService.organizer_submit_score(m, 2, 1)
                except Exception as exc:
                    raise AssertionError(f'{m.id} {m.state} {exc!r}')
                if m.bracket_id:
                    BracketService.update_bracket_after_match(m)

    def test_swiss_is_not_finalized_after_round_one(self, organizer, game):
        from apps.tournaments.services import format_strategy as fs
        t = _tournament(organizer, game, 'it-swiss-early', fmt=Tournament.SWISS)
        _solo_registrations(t, [f'sw{i}' for i in range(8)])
        fs.SwissStrategy().generate_fixtures(t, {})
        self._finish_all(t)
        t.refresh_from_db()
        assert t.status == Tournament.LIVE
        assert not TournamentResult.objects.filter(tournament=t).exists()

    def test_group_stage_alone_is_not_a_finished_group_playoff_event(self, organizer, game):
        from apps.tournaments.services.lifecycle_service import TournamentLifecycleService
        t = _group_tournament(organizer, game, 'it-group-early')
        Tournament.objects.filter(pk=t.pk).update(status=Tournament.LIVE)
        t.refresh_from_db()
        Match.objects.create(tournament=t, round_number=1, match_number=1, state=Match.COMPLETED, participant1_id=1, participant2_id=2,
                             participant1_score=2, participant2_score=0, winner_id=1, loser_id=2, lobby_info={'group_id': 1})
        ok, reason = TournamentLifecycleService.can_transition(t, Tournament.COMPLETED)
        assert not ok and 'knockout bracket' in reason.lower()


@pytest.mark.django_db
def test_listing_renders_recent_winner_with_a_prize_pool(client, organizer, game):
    """OL-006: the recent-winners rail passed a dict to a model-only filter, so the public listing returned HTTP 500."""
    from django.core.cache import cache
    cache.clear()
    t = _tournament(organizer, game, 'it-paid-done', status=Tournament.COMPLETED)
    Tournament.objects.filter(pk=t.pk).update(prize_pool=Decimal('500'))
    winner = User.objects.create_user(username='paid-winner', email='paid-winner@t.test', password='x')
    reg = Registration.objects.create(tournament=t, user=winner, status=Registration.CONFIRMED, registration_data={})
    TournamentResult.objects.create(tournament=t, winner=reg, determination_method='normal', rules_applied={'rule': 'test'})
    response = client.get(reverse('tournaments:list'))
    assert response.status_code == 200
    assert 'paid-winner' in response.content.decode()
    cache.clear()


@pytest.mark.django_db
def test_final_standings_keep_the_runner_up_when_the_saved_result_has_none(organizer, game):
    """A result row without runner_up used to lose the real finalist (a derived 4th place hid it, then was sanitised away)."""
    t = _tournament(organizer, game, 'it-no-runner-up')
    regs = _solo_registrations(t, ['aria', 'bruno', 'chen', 'dara'])
    final, champion = _play_to_final(t, regs, id_of=lambda r: r.id)
    TournamentResult.objects.filter(tournament=t).delete()
    winner = next(r for r in regs if r.user.username == champion)
    TournamentResult.objects.create(tournament=t, winner=winner, determination_method='normal', rules_applied={'rule': 'test'})
    rows = PlacementService.build_final_standings(t)
    assert [r['placement'] for r in rows][:2] == [1, 2]
    assert rows[0]['team_name'] == champion and rows[1]['team_name'] == final.participant1_name


# ── Double elimination: finalization needs the grand final (and the reset only when it was activated) ──────────────

def _double_elimination(organizer, game, slug, n=4):
    from apps.tournaments.services import format_strategy as fs
    t = _tournament(organizer, game, slug, fmt=Tournament.DOUBLE_ELIM)
    for r in _solo_registrations(t, [f'{slug}{i}' for i in range(n)]):
        assert r.tournament_id == t.id
    fs.DoubleEliminationStrategy().generate_fixtures(t, {})
    return t


def _play_pending(t, *, lb_finalist_wins_final=False, limit=1, skip_reset=False):
    """Play up to ``limit`` ready matches (first-listed side wins; in the grand final the lower-bracket side when asked)."""
    from apps.brackets.models import BracketNode
    from apps.tournaments.services.match_service import MatchService
    played = 0
    top = BracketNode.objects.filter(bracket__tournament=t, bracket_type='main').order_by('-round_number').first()
    for m in Match.objects.filter(tournament=t, is_deleted=False).exclude(state__in=['completed', 'cancelled']).order_by('round_number', 'match_number'):
        if not (m.participant1_id and m.participant2_id) or played >= limit:
            continue
        node = BracketNode.objects.filter(match=m).first()
        if skip_reset and node is not None and node.id == top.id:
            continue
        is_final = node is not None and node.parent_node_id == top.id
        MatchService.organizer_submit_score(m, *((0, 1) if is_final and lb_finalist_wins_final else (1, 0)))
        BracketService.update_bracket_after_match(m)
        played += 1
    return played


def _guard(t):
    from apps.tournaments.services.lifecycle_service import _guard_complete
    return _guard_complete(t)


def test_double_elimination_cannot_finish_after_only_the_winners_first_round(organizer, game):
    t = _double_elimination(organizer, game, 'de-early')
    assert _play_pending(t, limit=10) >= 1          # every currently-created match is now completed
    assert _guard(t)                                # grand final not played yet → refused


def test_double_elimination_finishes_when_the_undefeated_finalist_wins_the_grand_final(organizer, game):
    t = _double_elimination(organizer, game, 'de-clean')
    for _ in range(20):
        if not _play_pending(t, limit=1):
            break
    assert _guard(t) is None


def test_double_elimination_needs_the_reset_when_the_lower_bracket_finalist_wins_the_grand_final(organizer, game):
    t = _double_elimination(organizer, game, 'de-reset')
    for _ in range(20):
        if not _play_pending(t, lb_finalist_wins_final=True, limit=1, skip_reset=True):
            break
    from apps.brackets.models import BracketNode
    reset = BracketNode.objects.filter(bracket__tournament=t, bracket_type='main').order_by('-round_number').first()
    assert reset.is_bye is False and not reset.winner_id
    assert _guard(t)                                # the reset match exists and is unplayed
    assert _play_pending(t, limit=1) == 1
    assert _guard(t) is None


@pytest.mark.parametrize('players', range(3, 12))
def test_double_elimination_with_free_rounds_plays_to_the_end(organizer, game, players):
    """Any number of players: everyone but the champion goes out after exactly two losses."""
    from collections import Counter
    t = _double_elimination(organizer, game, f'de-free-{players}', n=players)
    while _play_pending(t, limit=1):
        pass
    assert _guard(t) is None
    losses = Counter(Match.objects.filter(tournament=t).values_list('loser_id', flat=True))
    assert len(losses) == players - 1 and set(losses.values()) == {2}


def test_double_elimination_needs_three_players(organizer, game):
    from django.core.exceptions import ValidationError
    with pytest.raises(ValidationError):
        _double_elimination(organizer, game, 'de-two', n=2)


def test_a_corrected_upper_bracket_result_changes_the_lower_bracket_until_it_is_played(organizer, game):
    from apps.tournaments.services.match_service import MatchService
    t = _double_elimination(organizer, game, 'de-correct')
    assert _play_pending(t, limit=2) == 2
    first = Match.objects.filter(tournament=t, state='completed').order_by('match_number').first()
    lower = Match.objects.get(tournament=t, bracket__isnull=False, state='scheduled', participant1_id=first.loser_id)
    winner, loser = first.winner_id, first.loser_id
    MatchService.organizer_override_score(first, 0, 1, 'typed the wrong way round', 'org')
    BracketService.update_bracket_after_match(first)
    lower.refresh_from_db()
    assert first.winner_id == loser and lower.participant1_id == winner
    MatchService.organizer_submit_score(lower, 1, 0)
    assert MatchService.winner_correction_block_reason(first, first.winner_id, winner)


@pytest.mark.parametrize('players', [5, 7, 8, 11])
def test_every_swiss_round_has_matches_to_play(organizer, game, players):
    from apps.brackets.models import Bracket
    from apps.tournaments.services import format_strategy as fs
    from apps.tournaments.services.swiss_service import SwissService
    t = _tournament(organizer, game, f'sw-{players}', fmt=Tournament.SWISS)
    list(_solo_registrations(t, [f'sw{players}{i}' for i in range(players)]))
    fs.SwissStrategy().generate_fixtures(t, {})
    bracket = Bracket.objects.get(tournament=t)
    for number in range(1, bracket.total_rounds + 1):
        assert _play_pending(t, limit=99) == players // 2
        if number < bracket.total_rounds:
            bracket = SwissService.generate_next_round(bracket)
            assert _guard(t)                        # a new round is waiting, so the event is not over
    assert _guard(t) is None
    pairs = [frozenset(pair) for pair in Match.objects.filter(tournament=t).values_list('participant1_id', 'participant2_id')]
    assert len(pairs) == len(set(pairs))            # nobody meets the same opponent twice
    table = SwissService.get_standings(bracket)     # and the places are the table, not the last match
    assert _placed(t) == [row['id'] for row in table]
    keys = [(-row['wins'], -row['buchholz']) for row in table]
    assert keys == sorted(keys)
    rests = list(bracket.nodes.filter(is_bye=True).values_list('participant1_id', flat=True))
    assert len(rests) == len(set(rests)) == (bracket.total_rounds if players % 2 else 0)


def _placed(t):
    """User ids in final order."""
    users = dict(Registration.objects.filter(tournament=t).values_list('pk', 'user_id'))
    return [users[row['registration_id']] for row in PlacementService.build_final_standings(t)]


def test_a_league_is_won_by_the_table_not_by_the_last_match(organizer, game):
    from apps.tournaments.services import format_strategy as fs
    from apps.tournaments.services.match_service import MatchService
    t = _tournament(organizer, game, 'lg-table', fmt=Tournament.ROUND_ROBIN)
    order = [reg.user_id for reg in _solo_registrations(t, ['lga', 'lgb', 'lgc', 'lgd'])]
    fs.RoundRobinStrategy().generate_fixtures(t, {})
    matches = list(Match.objects.filter(tournament=t).order_by('round_number', 'match_number'))
    for m in matches:                               # the entrant listed first in ``order`` always wins
        assert _placed(t) == []                     # no places before the last match
        MatchService.organizer_submit_score(m, *((2, 0) if order.index(m.participant1_id) < order.index(m.participant2_id) else (0, 2)))
    assert _placed(t) == order
    t.refresh_from_db()
    t.status = Tournament.COMPLETED
    t.save()
    result = PlacementService.persist_standings(t)
    assert [r.user_id for r in (result.winner, result.runner_up, result.third_place, result.fourth_place)] == order


def test_a_walkover_does_not_stop_an_event_from_finishing(organizer, game):
    t = _double_elimination(organizer, game, 'de-walkover')
    while _play_pending(t, limit=9):
        pass
    assert _guard(t) is None
    Match.objects.filter(tournament=t, round_number=1).update(state=Match.FORFEIT)
    assert _guard(t) is None


@pytest.mark.django_db
def test_an_id_that_fits_two_entrants_is_refused_for_finalization_not_guessed(organizer, game):
    """Registration ids and user ids that mirror each other, with a stored label naming neither: nothing says who won."""
    from django.core.exceptions import ValidationError
    from apps.tournaments.services.result_identity import AmbiguousParticipant, resolve_registration
    t = _tournament(organizer, game, 'it-ambiguous')
    ua = User.objects.create_user(id=3001, username='mirror_a', email='ma@t.test', password='x')
    ub = User.objects.create_user(id=3000, username='mirror_b', email='mb@t.test', password='x')
    Registration.objects.create(id=3000, tournament=t, user=ua, status=Registration.CONFIRMED, registration_data={})
    Registration.objects.create(id=3001, tournament=t, user=ub, status=Registration.CONFIRMED, registration_data={})
    Match.objects.create(tournament=t, round_number=1, match_number=1, participant1_id=3000, participant1_name='Alias',
                         participant2_id=3001, participant2_name='Other', state=Match.SCHEDULED)
    with pytest.raises(AmbiguousParticipant) as exc:
        resolve_registration(t, 3000, 'Alias', strict=True)
    assert isinstance(exc.value, ValidationError)
    assert resolve_registration(t, 3000, 'mirror_a', strict=True).user_id == 3001  # a matching name still settles it
    assert resolve_registration(t, 3000, 'Alias') is not None                       # display paths keep their fallback


@pytest.mark.django_db
def test_ambiguous_final_blocks_completion_instead_of_crowning_a_guess(organizer, game):
    """Through the real finalize path: no champion, no result row, no error; the organizer gets the reason."""
    from apps.brackets.models import Bracket
    from apps.tournaments.models.result import TournamentResult
    from apps.tournaments.services.lifecycle_service import TournamentLifecycleService
    t = _tournament(organizer, game, 'it-ambiguous-final')
    ua = User.objects.create_user(id=3101, username='mirror_c', email='mc@t.test', password='x')
    ub = User.objects.create_user(id=3100, username='mirror_d', email='md@t.test', password='x')
    Registration.objects.create(id=3100, tournament=t, user=ua, status=Registration.CONFIRMED, registration_data={})
    Registration.objects.create(id=3101, tournament=t, user=ub, status=Registration.CONFIRMED, registration_data={})
    bracket = Bracket.objects.create(tournament=t, format=Bracket.SINGLE_ELIMINATION, total_rounds=1, total_matches=1)
    Match.objects.create(tournament=t, bracket=bracket, round_number=1, match_number=1, participant1_id=3100, participant1_name='Alias',
                         participant2_id=3101, participant2_name='Other', winner_id=3100, loser_id=3101,
                         participant1_score=2, participant2_score=1, state=Match.COMPLETED)
    ok, reason = TournamentLifecycleService.maybe_finalize_tournament(t.id)
    t.refresh_from_db()
    assert ok is False and 'Cannot tell which entrant won' in reason
    assert t.status == Tournament.LIVE
    assert not TournamentResult.objects.filter(tournament=t).exists()


@pytest.mark.django_db
def test_team_registration_status_change_logs_no_error_and_creates_no_personal_activity(settings, caplog):
    """Team registrations have no user (registration_user_xor_team): the old call tried UserActivity(user_id=None) and logged an error."""
    import logging
    from apps.user_profile.integrations.tournaments import on_registration_status_change
    from apps.user_profile.models import UserActivity
    settings.USER_PROFILE_INTEGRATION_ENABLED = True
    with caplog.at_level(logging.ERROR):
        on_registration_status_change(user_id=None, tournament_id=1, registration_id=1, status='approved', actor_user_id=None)
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert not UserActivity.objects.exists()


@pytest.mark.django_db
def test_confirmed_team_registration_logs_no_error_from_the_join_signal(organizer, game, caplog):
    """The join signal handed user_id=None to the activity table (NOT NULL) and logged an error for every confirmed team.
    The table allows one join event per registration, so a team registration (no user) records none until that changes."""
    import logging
    from apps.user_profile.models import UserActivity
    t = _tournament(organizer, game, 'it-team-join', ptype=Tournament.TEAM, status=Tournament.REGISTRATION_OPEN)
    with caplog.at_level(logging.ERROR):
        reg = Registration.objects.create(tournament=t, team_id=777, status=Registration.CONFIRMED, registration_data={})
        reg.save()
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert not UserActivity.objects.filter(source_id=reg.id).exists()


@pytest.mark.django_db
def test_hub_group_standings_follow_the_persisted_rank_that_decides_qualification(client, organizer, game):
    """The hub re-sorted rows by its own tiebreak (wins, name) and renumbered them, so a rank-3 row could show 'Qualified'
    above a rank-2 row marked 'Eliminated'. Rank and qualification come from the group service's tiebreakers."""
    from apps.tournaments.models import Group, GroupStanding
    t = _group_tournament(organizer, game, 'it-hub-rank', players=4)
    regs = list(Registration.objects.filter(tournament=t).order_by('id'))
    group = Group.objects.create(tournament=t, name='Group A', display_order=1, max_participants=4, advancement_count=2)
    # Equal on points; the persisted rank (head-to-head, goals scored...) says zed > amy, the name sort says the opposite.
    rows = [(regs[0].user, 1, 9, True), (regs[1].user, 2, 3, True), (regs[2].user, 3, 3, False), (regs[3].user, 4, 0, False)]
    for user, rank, pts, adv in rows:
        GroupStanding.objects.create(group=group, user=user, rank=rank, points=pts, matches_played=3,
                                     matches_won=1, goal_difference=0, is_advancing=adv, is_eliminated=not adv)
    # make the alphabetical order disagree with the persisted order for the tied pair
    # the table shows the profile display name, so that is what the alphabetical order would sort by
    for uid, nm in ((regs[1].user_id, 'zed'), (regs[2].user_id, 'amy')):
        User.objects.filter(pk=uid).update(username=nm)
        User.objects.get(pk=uid).profile.__class__.objects.filter(user_id=uid).update(display_name=nm)
    client.force_login(regs[0].user)
    data = client.get(reverse('tournaments:hub_standings_api', kwargs={'slug': t.slug})).json()
    table = data['groups'][0]['standings']
    assert [r['name'] for r in table][1:3] == ['zed', 'amy']
    assert [(r['rank'], r['is_advancing']) for r in table] == [(1, True), (2, True), (3, False), (4, False)]
