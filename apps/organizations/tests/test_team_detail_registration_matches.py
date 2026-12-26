import uuid

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from apps.organizations.event_handlers import counts_for_rankings
from apps.organizations.services.team_detail_context import get_team_detail_context
from apps.organizations.tests.factories import GameFactory, TeamFactory, UserFactory
from apps.organizations.event_handlers import counts_for_rankings
from apps.tournaments.models import Match, Registration, Tournament


class TeamDetailRegistrationMatchTests(TestCase):
    def setUp(self):
        cache.clear()
        self.game = GameFactory()
        self.owner = UserFactory(username=f"tdrm_owner_{uuid.uuid4().hex[:8]}")
        self.opponent_owner = UserFactory(username=f"tdrm_opp_owner_{uuid.uuid4().hex[:8]}")
        self.team = TeamFactory.create_independent(
            created_by=self.owner,
            game_id=self.game.id,
            name=f"Registration Match Team {uuid.uuid4().hex[:8]}",
        )
        self.opponent = TeamFactory.create_independent(
            created_by=self.opponent_owner,
            game_id=self.game.id,
            name=f"Registration Opponent {uuid.uuid4().hex[:8]}",
        )
        self.tournament = self._make_tournament()

    def _make_tournament(self):
        now = timezone.now()
        return Tournament.objects.create(
            name=f"Registration Match Cup {uuid.uuid4().hex[:8]}",
            slug=f"registration-match-cup-{uuid.uuid4().hex[:12]}",
            organizer=UserFactory(username=f"tdrm_organizer_{uuid.uuid4().hex[:8]}"),
            game=self.game,
            participation_type=Tournament.TEAM,
            status=Tournament.REGISTRATION_OPEN,
            registration_start=now - timezone.timedelta(days=2),
            registration_end=now + timezone.timedelta(days=1),
            tournament_start=now + timezone.timedelta(days=2),
        )

    def _register(self, team):
        return Registration.objects.create(
            tournament=self.tournament,
            team_id=team.id,
            status=Registration.CONFIRMED,
        )

    def test_a_solo_players_matches_never_show_on_the_team_with_the_same_number(self):
        solo = self._make_tournament()
        Tournament.objects.filter(pk=solo.pk).update(participation_type=Tournament.SOLO)
        sides = {"participant1_id": self.team.id, "participant1_name": "Player A",
                 "participant2_id": self.opponent.id, "participant2_name": "Player B"}
        Match.objects.create(tournament=solo, round_number=1, match_number=1, state=Match.SCHEDULED,
                             scheduled_time=timezone.now() + timezone.timedelta(hours=2), **sides)
        Match.objects.create(tournament=solo, round_number=1, match_number=2, state=Match.COMPLETED,
                             participant1_score=2, participant2_score=1, winner_id=self.team.id, loser_id=self.opponent.id, **sides)

        context = get_team_detail_context(team_slug=self.team.slug)

        self.assertEqual((context["upcoming_matches"], context["match_history"], context["operations_log"]), ([], [], []))

    def test_only_team_matches_move_team_rankings(self):
        def played(tournament, number, **extra):
            return Match.objects.create(tournament=tournament, round_number=1, match_number=number, state=Match.COMPLETED,
                                        participant1_id=self.team.id, participant2_id=self.opponent.id,
                                        participant1_score=2, participant2_score=1,
                                        winner_id=self.team.id, loser_id=self.opponent.id, **extra)
        solo = self._make_tournament()
        Tournament.objects.filter(pk=solo.pk).update(participation_type=Tournament.SOLO)
        solo.refresh_from_db()
        self.assertFalse(counts_for_rankings(played(solo, 1)))
        self.assertFalse(counts_for_rankings(played(self.tournament, 1, lobby_info={"kind": "training_scrim", "no_reward": True})))
        self.assertTrue(counts_for_rankings(played(self.tournament, 2)))

    def test_only_team_matches_move_team_rankings(self):
        def played(tournament, number, **extra):
            return Match.objects.create(tournament=tournament, round_number=1, match_number=number, state=Match.COMPLETED,
                                        participant1_id=self.team.id, participant2_id=self.opponent.id,
                                        participant1_score=2, participant2_score=1,
                                        winner_id=self.team.id, loser_id=self.opponent.id, **extra)
        solo = self._make_tournament()
        Tournament.objects.filter(pk=solo.pk).update(participation_type=Tournament.SOLO)
        solo.refresh_from_db()
        self.assertFalse(counts_for_rankings(played(solo, 1)))
        self.assertFalse(counts_for_rankings(played(self.tournament, 1, lobby_info={"kind": "training_scrim", "no_reward": True})))
        self.assertTrue(counts_for_rankings(played(self.tournament, 2)))

    def test_direct_team_id_matches_still_appear(self):
        Match.objects.create(
            tournament=self.tournament,
            round_number=1,
            match_number=3,
            participant1_id=self.team.id,
            participant1_name=self.team.name,
            participant2_id=self.opponent.id,
            participant2_name=self.opponent.name,
            state=Match.COMPLETED,
            participant1_score=3,
            participant2_score=0,
            winner_id=self.team.id,
            loser_id=self.opponent.id,
        )

        context = get_team_detail_context(team_slug=self.team.slug)

        self.assertEqual(len(context["match_history"]), 1)
        self.assertEqual(context["match_history"][0]["opponent_name"], self.opponent.name)
        self.assertEqual(context["match_history"][0]["score"], "3-0")
        self.assertEqual(context["match_history"][0]["format"], "")  # one game: no "BO1"
        self.assertEqual(context["leaderboard_stats"]["tournaments_played"], 1)

    def test_empty_registration_team_does_not_crash(self):
        context = get_team_detail_context(team_slug=self.team.slug)

        self.assertIsInstance(context["upcoming_matches"], list)
        self.assertIsInstance(context["match_history"], list)
        self.assertIsInstance(context["operations_log"], list)
