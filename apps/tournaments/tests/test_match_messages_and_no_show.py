"""Match messages reach the people who play, and a missing side ends a match only when the organizer asked for it."""
import threading
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.common.background import run_task
from apps.notifications.models import Notification
from apps.organizations.models import Team
from apps.tournaments.api.toc.announcements_service import TOCAnnouncementsService
from apps.tournaments.api.toc.brackets_service import TOCBracketsService
from apps.tournaments.api.toc.checkin_service import TOCCheckinService
from apps.tournaments.api.toc.notifications_service import TOCNotificationsService
from apps.tournaments.models import Game, Match, Registration, Tournament
from apps.tournaments.services.lifecycle_service import TournamentLifecycleService
from apps.tournaments.services.match_service import MatchService
from apps.tournaments.services.notification_service import TournamentNotificationService
from apps.tournaments.tasks.no_show_timer import check_no_show_matches

User = get_user_model()
DISCORD = "apps.tournaments.services.discord_webhook.DiscordWebhookService.send_event_async"


class Base(TestCase):
    kind = Tournament.SOLO

    def setUp(self):
        now = timezone.now()
        self.org = self.user("mm-org")
        self.game = Game.objects.create(name="MM", slug="mm-game")
        self.t = Tournament.objects.create(
            name="MM Cup", slug="mm-cup", game=self.game, organizer=self.org, status=Tournament.LIVE,
            participation_type=self.kind, max_participants=8, min_participants=2,
            registration_start=now - timedelta(days=3), registration_end=now - timedelta(days=1),
            tournament_start=now - timedelta(hours=1), tournament_end=now + timedelta(days=1))

    def user(self, name):
        return User.objects.create_user(username=name, email=f"{name}@example.test", password="pw-12345-x")

    def match(self, one, two, **extra):
        number = Match.objects.count() + 1
        return Match.objects.create(**{
            "tournament": self.t, "round_number": 1, "match_number": number, "state": Match.SCHEDULED,
            "participant1_id": one, "participant2_id": two, "participant1_name": "One", "participant2_name": "Two",
            "scheduled_time": timezone.now() - timedelta(minutes=30), "lobby_info": {}, **extra})

    def told(self):
        return set(Notification.objects.values_list("recipient__username", flat=True))


class TeamMessages(Base):
    kind = Tournament.TEAM

    def test_a_team_match_message_goes_to_the_line_ups_not_to_users_with_the_same_number(self):
        sides = []
        for letter in "ab":
            players = [self.user(f"mm-{letter}{i}") for i in range(2)]
            team = Team.objects.create(name=f"MM {letter}", game_id=self.game.id, created_by=players[0])
            Registration.objects.create(
                tournament=self.t, team_id=team.pk, status=Registration.CONFIRMED,
                lineup_snapshot=[{"user_id": p.pk, "username": p.username} for p in players])
            sides.append(team.pk)
        for pk in sides:  # strangers whose user number equals a team number
            if not User.objects.filter(pk=pk).exists():
                User.objects.create(pk=pk, username=f"mm-stranger-{pk}", email=f"s{pk}@example.test")
        match = self.match(*sides)
        Notification.objects.all().delete()
        MatchService.cancel_match(match, reason="Server down", cancelled_by_id=self.org.pk)
        self.assertEqual(self.told(), {"mm-a0", "mm-a1", "mm-b0", "mm-b1"})
        self.assertEqual({u.username for u in TournamentNotificationService.match_players(match, sides[0])}, {"mm-a0", "mm-a1"})


class EventMessages(Base):
    def setUp(self):
        super().setUp()
        for i in range(4):
            Registration.objects.create(tournament=self.t, user=self.user(f"mm-p{i}"), status=Registration.CONFIRMED)

    def test_the_end_of_an_event_is_told_once(self):
        TournamentLifecycleService.transition(self.t.pk, Tournament.COMPLETED, actor=self.org, force=True)
        self.assertEqual(sorted(Notification.objects.values_list("recipient__username", flat=True)), [f"mm-p{i}" for i in range(4)])

    def test_players_hear_about_the_bracket_when_it_is_published(self):
        Tournament.objects.filter(pk=self.t.pk).update(status=Tournament.REGISTRATION_CLOSED, format=Tournament.SINGLE_ELIM)
        self.t.refresh_from_db()
        TOCBracketsService.generate_bracket(self.t, self.org)
        self.assertEqual(self.told(), set())
        TOCBracketsService.publish_bracket(self.t, self.org)
        self.assertEqual(self.told(), {f"mm-p{i}" for i in range(4)})


class NoShow(Base):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.user("mm-a"), self.user("mm-b")
        self.match(self.a.pk, self.b.pk, scheduled_time=timezone.now() + timedelta(hours=3))  # keeps the event open

    def state(self, **extra):
        match = self.match(self.a.pk, self.b.pk, **extra)
        check_no_show_matches.run()
        match.refresh_from_db()
        return match

    def test_nothing_ends_unless_the_organizer_turned_it_on(self):
        self.assertEqual(self.state().state, Match.SCHEDULED)

    def test_the_side_that_came_wins_and_two_missing_sides_cancel_the_match(self):
        Tournament.objects.filter(pk=self.t.pk).update(enable_no_show_timer=True, no_show_timeout_minutes=10)
        won = self.state(participant2_checked_in=True)
        self.assertEqual((won.state, won.winner_id), (Match.FORFEIT, self.b.pk))
        Notification.objects.all().delete()
        self.assertEqual(self.state().state, Match.CANCELLED)
        self.assertEqual(self.told(), {"mm-a", "mm-b"})

    def test_matches_being_played_ready_to_start_or_without_players_are_left_alone(self):
        Tournament.objects.filter(pk=self.t.pk).update(enable_no_show_timer=True, no_show_timeout_minutes=10)
        self.assertEqual(self.state(state=Match.LIVE).state, Match.LIVE)
        both = {"participant1_checked_in": True, "participant2_checked_in": True}
        self.assertEqual(self.state(state=Match.READY, **both).state, Match.READY)
        lobby = self.match(None, None, lobby_info={"br_session": True})
        check_no_show_matches.run()
        lobby.refresh_from_db()
        self.assertEqual(lobby.state, Match.SCHEDULED)


class Messages(Base):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.user("mm-a"), self.user("mm-b")
        Registration.objects.create(tournament=self.t, user=self.a, status=Registration.CONFIRMED, checked_in=True)
        Registration.objects.create(tournament=self.t, user=self.b, status=Registration.CONFIRMED)
        Notification.objects.all().delete()

    def test_the_check_in_reminder_reaches_only_those_who_have_not_checked_in(self):
        with self.assertRaisesMessage(Exception, "Open check-in first."):
            TOCCheckinService.blast_reminder(self.t)
        self.t.config = {"checkin": {"open": True}}
        self.t.save(update_fields=["config"])
        self.assertEqual(TOCCheckinService.blast_reminder(self.t), {"sent": 1})
        self.assertEqual(self.told(), {"mm-b"})

    def test_discord_gets_each_public_message_once_and_no_private_ones(self):
        with patch(DISCORD) as post:
            TOCNotificationsService.fire_auto_event(self.t, "bracket_published")
            self.assertEqual([c.args[1] for c in post.call_args_list], ["bracket_published"])
            post.reset_mock()
            TOCNotificationsService.send_notification(
                self.t, {"event": "announcement", "subject": "Your Game ID", "body": "Missing", "target": [self.b.pk]})
            post.assert_not_called()
            TOCAnnouncementsService.create_announcement(self.t, {"title": "Final tonight", "message": "9 PM"})
            self.assertEqual(post.call_args.args[1:], ("announcement", {"subject": "Final tonight", "body": "9 PM"}))


class WithoutAWorker(TestCase):
    @override_settings(CELERY_TASK_ALWAYS_EAGER=False, CELERY_BROKER_URL="memory://")
    def test_a_task_still_runs_after_the_data_is_saved(self):
        done = threading.Event()

        class Task:
            name = "probe"

            def apply(self, args, kwargs):
                self.got = (args, kwargs)
                done.set()

        task = Task()
        with self.captureOnCommitCallbacks() as callbacks:
            run_task(task, 1, two=2)
        self.assertFalse(done.is_set())
        with patch("apps.common.background.close_old_connections"):
            callbacks[0]()
            self.assertTrue(done.wait(5))
        self.assertEqual(task.got, ((1,), {"two": 2}))
