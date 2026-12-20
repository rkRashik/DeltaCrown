"""EGR-08: the Hub roster API returned 500 for every tournament (`select_related('team')` on a model with no FK)."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.organizations.models import Team
from apps.tournaments.models import Game, Registration, Tournament
from apps.tournaments.models.lobby import CheckIn
from apps.user_profile.models import UserProfile

User = get_user_model()


class HubRosterApiTests(TestCase):
    def _user(self, name):
        u = User.objects.create_user(username=name, email=f"{name}@example.test", password="pw-12345-x")
        UserProfile.objects.get_or_create(user=u)
        return u

    def _tournament(self, slug, kind):
        org, now = self._user(f"{slug}-org"), timezone.now()
        game = Game.objects.create(name=f"G {slug}", slug=f"g-{slug}")
        t = Tournament.objects.create(
            name=slug, slug=slug, game=game, organizer=org, status=Tournament.LIVE, participation_type=kind,
            max_participants=8, min_participants=2, registration_start=now - timedelta(days=3),
            registration_end=now - timedelta(days=1), tournament_start=now - timedelta(hours=1),
            tournament_end=now + timedelta(days=1), published_at=now - timedelta(days=4))
        return t, org, game

    def _get(self, t, org):
        self.client.force_login(org)
        r = self.client.get(f"/tournaments/{t.slug}/hub/api/roster/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_solo_roster_lists_usernames_and_buckets(self):
        t, org, _ = self._tournament("roster-solo", Tournament.SOLO)
        a, b = self._user("roster-a"), self._user("roster-b")
        ra = Registration.objects.create(tournament=t, user=a, status=Registration.CONFIRMED)
        rb = Registration.objects.create(tournament=t, user=b, status=Registration.CONFIRMED)
        CheckIn.objects.create(tournament=t, registration=ra, user=a, is_checked_in=True, checked_in_at=timezone.now())
        CheckIn.objects.create(tournament=t, registration=rb, user=b)
        data = self._get(t, org)
        self.assertEqual((data["total"], data["checked_in_count"], data["not_checked_in_count"]), (2, 1, 1))
        self.assertEqual(data["checked_in"][0]["name"], "roster-a")
        self.assertEqual(data["not_checked_in"][0]["name"], "roster-b")

    def test_team_roster_uses_team_names_without_per_row_queries(self):
        t, org, game = self._tournament("roster-team", Tournament.TEAM)
        captain = self._user("roster-cap")
        teams = [Team.objects.create(name=f"Squad {i}", game_id=game.id, created_by=captain) for i in range(3)]
        for team in teams:
            reg = Registration.objects.create(tournament=t, user=None, team_id=team.pk,
                                              status=Registration.CONFIRMED)
            CheckIn.objects.create(tournament=t, registration=reg, team_id=team.pk)
        self.client.force_login(org)
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.get(f"/tournaments/{t.slug}/hub/api/roster/")
        self.assertEqual(sum('FROM "organizations_team"' in q['sql'] for q in ctx.captured_queries), 1)  # bulk, not per row
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(sorted(p["name"] for p in r.json()["not_checked_in"]), ["Squad 0", "Squad 1", "Squad 2"])
