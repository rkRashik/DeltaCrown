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
        bad = c.post(f'/api/toc/{t.slug}/groups/configure/', {'num_groups': 3, 'group_size': 4, 'advancement_count': 2}, format='json')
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
        assert r.status_code == 302

    def test_drawn_groups_without_results_render(self, client, organizer, game):
        t = self._configured(organizer, game, 'it-st-drawn')
        r = client.get(reverse('tournaments:group_standings', kwargs={'slug': t.slug}))
        assert r.status_code == 200
        assert b'it-st-drawn-p0' in r.content

    def test_standings_follow_completed_results(self, client, organizer, game):
        from apps.tournaments.models import Group
        t = self._configured(organizer, game, 'it-st-played')
        group = Group.objects.filter(tournament=t, is_deleted=False).order_by('display_order').first()
        standings = list(group.standings.filter(is_deleted=False).select_related('user'))
        winner, loser = standings[0], standings[1]
        Match.objects.create(
            tournament=t, round_number=1, match_number=1, state=Match.COMPLETED,
            participant1_id=winner.user_id, participant1_name=winner.user.username,
            participant2_id=loser.user_id, participant2_name=loser.user.username,
            participant1_score=2, participant2_score=0, winner_id=winner.user_id, loser_id=loser.user_id,
            lobby_info={'group_id': group.id, 'group_name': group.name})
        r = client.get(reverse('tournaments:group_standings', kwargs={'slug': t.slug}))
        assert r.status_code == 200
        winner.refresh_from_db()
        assert winner.matches_won == 1 and winner.points == 3
