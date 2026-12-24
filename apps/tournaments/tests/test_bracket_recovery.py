"""Worker-independent bracket advancement recovery (advance_pending_matches)."""
import threading
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import OperationalError, connection, transaction
from django.utils import timezone

from apps.brackets.models import Bracket, BracketNode
from apps.games.models.game import Game
from apps.tournaments.models import Match, Tournament
from apps.tournaments.services.bracket_recovery import advance_pending_matches
from apps.tournaments.services.bracket_service import BracketService

pytestmark = pytest.mark.django_db


@pytest.fixture
def tree(db):
    cache.clear()
    organizer = get_user_model().objects.create_user(  # no password: unusable, login not needed
        username='rec-org', email='rec-org@test.com'
    )
    game = Game.objects.create(
        name='Recovery Game', slug='recovery-game', default_team_size=1,
        profile_id_field='ingame_id', default_result_type='map_score', is_active=True,
    )
    now = timezone.now()
    tournament = Tournament.objects.create(
        name='Recovery Cup', slug='recovery-cup', organizer=organizer, game=game,
        format=Tournament.SINGLE_ELIM, participation_type=Tournament.SOLO,
        max_participants=4, min_participants=2,
        registration_start=now - timedelta(days=2), registration_end=now - timedelta(days=1),
        tournament_start=now - timedelta(hours=3), tournament_end=now + timedelta(days=1),
        status=Tournament.LIVE,
    )
    bracket = Bracket.objects.create(
        tournament=tournament, bracket_type=Bracket.SINGLE_ELIMINATION,
        seeding_method=Bracket.SLOT_ORDER, status=Bracket.ACTIVE,
    )
    final = BracketNode.objects.create(
        bracket=bracket, position=3, round_number=2, match_number_in_round=1, parent_slot=None
    )
    semis = []
    for n, (p1, p2) in enumerate([(1, 2), (3, 4)], start=1):
        match = Match.objects.create(
            tournament=tournament, round_number=1, match_number=n,
            participant1_id=p1, participant2_id=p2, state=Match.SCHEDULED,
        )
        node = BracketNode.objects.create(
            bracket=bracket, position=n, round_number=1, match_number_in_round=n,
            participant1_id=p1, participant1_name=f'P{p1}',
            participant2_id=p2, participant2_name=f'P{p2}',
            parent_node=final, parent_slot=n, match=match,
        )
        semis.append((match, node))
    return tournament, final, semis


def _finish(match, winner_id, age=timedelta(days=30)):
    """Complete without the post-save signal chain, as if the signal failed."""
    Match.objects.filter(pk=match.pk).update(
        state=Match.COMPLETED, winner_id=winner_id, loser_id=winner_id + 100,
        updated_at=timezone.now() - age,
    )


def test_worker_off_progression(tree):
    _, final, semis = tree
    _finish(semis[0][0], winner_id=1)

    assert advance_pending_matches()['advanced'] == 1

    final.refresh_from_db()
    semis[0][1].refresh_from_db()
    assert final.participant1_id == 1
    assert semis[0][1].winner_id == 1


def test_retry_after_failure(tree):
    _, final, semis = tree
    _finish(semis[0][0], winner_id=1)

    with patch(
        'apps.tournaments.services.bracket_service.BracketService.update_bracket_after_match',
        side_effect=RuntimeError('boom'),
    ):
        assert advance_pending_matches()['failed'] == 1
    semis[0][1].refresh_from_db()
    assert semis[0][1].winner_id is None  # still pending, nothing half-written

    assert advance_pending_matches()['advanced'] == 0  # backoff holds it back
    cache.clear()
    assert advance_pending_matches()['advanced'] == 1
    final.refresh_from_db()
    assert final.participant1_id == 1


def test_idempotent_and_no_duplicate_final_match(tree):
    tournament, final, semis = tree
    _finish(semis[0][0], winner_id=1)
    _finish(semis[1][0], winner_id=4)

    assert advance_pending_matches()['advanced'] == 2
    assert advance_pending_matches() == {'advanced': 0, 'skipped': 0, 'failed': 0}

    assert Match.objects.filter(tournament=tournament, round_number=2).count() == 1


def test_ignores_recent_invalid_and_non_live(tree):
    tournament, final, semis = tree
    _finish(semis[0][0], winner_id=1, age=timedelta(seconds=5))  # inside grace period
    _finish(semis[1][0], winner_id=99)  # winner is not a participant
    assert advance_pending_matches()['advanced'] == 0

    _finish(semis[0][0], winner_id=1)
    Tournament.objects.filter(pk=tournament.pk).update(status=Tournament.COMPLETED)
    assert advance_pending_matches()['advanced'] == 0


def test_recovery_runs_even_when_parent_slot_prefilled_and_drops_loser(tree):
    tournament, final, semis = tree
    Bracket.objects.filter(pk=final.bracket_id).update(
        format=Bracket.DOUBLE_ELIMINATION,
        bracket_structure={'loser_drops': {'main_R1_M1': {'lb_round': 1, 'lb_match': 1, 'lb_slot': 1}}},
    )
    lb = BracketNode.objects.create(
        bracket_id=final.bracket_id, position=4, round_number=1, match_number_in_round=1,
        bracket_type=BracketNode.LOSERS,
    )
    BracketNode.objects.filter(pk=final.pk).update(participant1_id=1)  # winner already in parent slot
    _finish(semis[0][0], winner_id=1)

    assert advance_pending_matches()['advanced'] == 1
    lb.refresh_from_db()
    assert lb.participant1_id == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_sibling_advancement_keeps_both_slots(tree):
    """A runner that waits on the parent must re-read it, not overwrite the sibling's slot."""
    _, final, semis = tree
    _finish(semis[0][0], winner_id=1)
    match = Match.objects.get(pk=semis[0][0].pk)
    held, release = threading.Event(), threading.Event()

    def sibling():  # the other semifinal's advancement, mid-transaction
        try:
            with transaction.atomic():
                list(BracketNode.objects.select_for_update().filter(pk=final.pk))
                BracketNode.objects.filter(pk=final.pk).update(
                    participant2_id=4, participant2_name='P4'
                )
                held.set()
                release.wait(10)
        finally:
            connection.close()

    def runner():
        try:
            BracketService.update_bracket_after_match(match)
        finally:
            connection.close()

    t1 = threading.Thread(target=sibling)
    t1.start()
    assert held.wait(10)
    t2 = threading.Thread(target=runner)
    t2.start()
    t2.join(1)  # let it reach the parent row while the sibling still holds it
    release.set()
    t1.join()
    t2.join()

    final.refresh_from_db()
    assert (final.participant1_id, final.participant2_id) == (1, 4)


def _de_tree(tree):
    tournament, final, semis = tree
    Bracket.objects.filter(pk=final.bracket_id).update(
        format=Bracket.DOUBLE_ELIMINATION,
        bracket_structure={'loser_drops': {'main_R1_M1': {'lb_round': 1, 'lb_match': 1, 'lb_slot': 1}}},
    )
    lb = BracketNode.objects.create(
        bracket_id=final.bracket_id, position=4, round_number=1, match_number_in_round=1,
        bracket_type=BracketNode.LOSERS,
    )
    return tournament, final, semis, lb


@pytest.mark.django_db(transaction=True)
def test_concurrent_loser_drops_into_same_lb_node_create_match(tree):
    """The runner must wait for the sibling's LB slot, then see both ready and create the match."""
    tournament, final, semis, lb = _de_tree(tree)
    _finish(semis[0][0], winner_id=1)
    match = Match.objects.get(pk=semis[0][0].pk)
    held, release = threading.Event(), threading.Event()

    def sibling():  # the other WB match dropping its loser into slot 2, mid-transaction
        try:
            with transaction.atomic():
                list(BracketNode.objects.select_for_update().filter(pk=lb.pk))
                BracketNode.objects.filter(pk=lb.pk).update(participant2_id=4, participant2_name='P4')
                held.set()
                release.wait(10)
        finally:
            connection.close()

    def runner():
        try:
            BracketService.update_bracket_after_match(match)
        finally:
            connection.close()

    t1 = threading.Thread(target=sibling)
    t1.start()
    assert held.wait(10)
    t2 = threading.Thread(target=runner)
    t2.start()
    t2.join(1)
    release.set()
    t1.join()
    t2.join()

    lb.refresh_from_db()
    assert (lb.participant1_id, lb.participant2_id) == (2, 4)
    assert lb.match_id is not None
    assert Match.objects.filter(tournament=tournament, round_number=1, match_number=1).count() == 2


@pytest.mark.parametrize('winner_id, reset_expected', [(2, True), (1, False)])
def test_grand_final_reset_is_recovered_once(tree, winner_id, reset_expected):
    tournament, final, semis, _ = _de_tree(tree)
    gfr = BracketNode.objects.create(
        bracket_id=final.bracket_id, position=6, round_number=4, match_number_in_round=1, is_bye=True,
    )
    gf_match = Match.objects.create(
        tournament=tournament, round_number=3, match_number=1,
        participant1_id=1, participant2_id=2, state=Match.SCHEDULED,
    )
    BracketNode.objects.create(  # participant1 = WB finalist, participant2 = LB finalist
        bracket_id=final.bracket_id, position=5, round_number=3, match_number_in_round=1,
        participant1_id=1, participant1_name='P1', participant2_id=2, participant2_name='P2',
        parent_node=gfr, parent_slot=1, match=gf_match,
    )
    _finish(gf_match, winner_id=winner_id)

    assert advance_pending_matches()['advanced'] == 1
    assert advance_pending_matches()['advanced'] == 0
    gfr.refresh_from_db()
    resets = Match.objects.filter(tournament=tournament, round_number=4).count()
    if reset_expected:
        assert (gfr.participant1_id, gfr.participant2_id, gfr.is_bye) == (2, 1, False)
        assert resets == 1
    else:
        assert (gfr.participant1_id, gfr.participant2_id, gfr.is_bye) == (None, None, True)
        assert resets == 0


def test_empty_lower_bracket_node_never_borrows_the_upper_match(tree):
    """WB R1 M1 and LB R1 M1 share coordinates; an empty LB node must not show the WB match (TA-04)."""
    from apps.tournaments.services.match_classification import resolve_match_for_node
    from apps.tournaments.services.match_read_model import MatchReadModel

    tournament, final, semis, lb = _de_tree(tree)
    Tournament.objects.filter(pk=tournament.pk).update(format=Tournament.DOUBLE_ELIM)
    tournament.refresh_from_db()
    assert resolve_match_for_node(lb, tournament=tournament) is None
    upper = BracketNode.objects.get(match=semis[0][0])
    assert resolve_match_for_node(upper, tournament=tournament) == semis[0][0]
    view = MatchReadModel.for_tournament(tournament).by_id(semis[0][0].pk)
    assert view['bracket_node_id'] == upper.pk and view['round_label'] == 'WB R1'


def test_next_round_match_keeps_the_series_length(tree):
    """A match created when a winner advances copies the feeder's best-of instead of resetting to 1 (TA-10)."""
    tournament, final, semis = tree
    Match.objects.filter(pk__in=[m.pk for m, _ in semis]).update(best_of=3)
    _finish(semis[0][0], winner_id=1)
    _finish(semis[1][0], winner_id=4)
    advance_pending_matches()
    assert Match.objects.get(tournament=tournament, round_number=2).best_of == 3
