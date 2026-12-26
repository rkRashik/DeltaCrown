import json

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.games.models import Game
from apps.organizations.choices import TeamStatus
from apps.organizations.models import Organization, Team, TeamMembership
from apps.organizations.models.recruitment import RecruitmentPosition
from apps.user_profile.models import CareerProfile, GameProfile, UserProfile


class TeamDiscoveryF2RecruitmentPostTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username="discovery_f2_user",
            email="discovery-f2@example.com",
            password="testpass123",
        )
        self.game = Game.objects.create(
            name="Discovery F2 Game",
            display_name="Discovery F2",
            slug="discovery-f2",
            short_code="DF2",
            category="FPS",
            game_type="TEAM_VS_TEAM",
            platforms=["PC"],
            is_active=True,
        )

    def _team(self, name, slug, *, description="Generic recruiting description."):
        return Team.objects.create(
            name=name,
            slug=slug,
            tag=f"T{Team.objects.count() + 1:04d}",
            created_by=self.user,
            game_id=self.game.id,
            region="Bangladesh",
            status=TeamStatus.ACTIVE,
            visibility="PUBLIC",
            is_recruiting=True,
            description=description,
        )

    def _position(
        self,
        team,
        title,
        *,
        is_active=True,
        platform="PC",
        sort_order=0,
        short_pitch="Reads site hits before they happen.",
    ):
        return RecruitmentPosition.objects.create(
            team=team,
            title=title,
            role_category=RecruitmentPosition.RoleCategory.INITIATOR,
            rank_requirement="Diamond+",
            region="Bangladesh",
            platform=platform,
            short_pitch=short_pitch,
            sort_order=sort_order,
            is_active=is_active,
        )

    def _lft_player(
        self,
        username,
        *,
        display_name=None,
        lft_enabled=True,
        recruiter_visibility="PUBLIC",
        career_status="LOOKING",
        roles=None,
        passport_visibility=None,
        passport_status=GameProfile.STATUS_ACTIVE,
        passport_rank="Diamond 2",
        passport_platform="PC",
        passport_is_lft=True,
    ):
        user = get_user_model().objects.create_user(
            username=username,
            email=f"{username}@example.com",
            password="testpass123",
        )
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.display_name = display_name or username.replace("_", " ").title()
        profile.save(update_fields=["display_name"])
        CareerProfile.objects.update_or_create(
            user_profile=profile,
            defaults={
                "career_status": career_status,
                "lft_enabled": lft_enabled,
                "primary_roles": roles or ["IGL", "Support"],
                "secondary_roles": ["Flex"],
                "preferred_region": "BD",
                "availability": "WEEKENDS",
                "recruiter_visibility": recruiter_visibility,
            },
        )
        if passport_visibility:
            GameProfile.objects.create(
                user=user,
                game=self.game,
                ign=f"{username}Main",
                in_game_name=f"{username}#123",
                rank_name=passport_rank,
                rank_tier=7,
                main_role="Initiator",
                platform=passport_platform,
                region="BD",
                visibility=passport_visibility,
                status=passport_status,
                is_lft=passport_is_lft,
            )
        return user

    def _hub_html(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("organizations:vnext_hub"))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_hub_scouting_card_renders_active_recruitment_position_summary(self):
        team = self._team("Protocol V", "protocol-v")
        self._position(team, "Tactical Scanner", short_pitch="Please do not flash us.")

        html = self._hub_html()

        self.assertIn("Tactical Scanner", html)
        self.assertIn("Please do not flash us.", html)
        self.assertIn("Diamond+", html)
        self.assertIn('/teams/protocol-v/', html)

    def test_hub_scouting_card_falls_back_to_team_description_without_position(self):
        self._team(
            "Fallback Squad",
            "fallback-squad",
            description="Fallback description for teams without open recruitment posts.",
        )

        html = self._hub_html()

        self.assertIn("Fallback description for teams without open recruitment posts.", html)

    def test_hub_scouting_card_does_not_render_inactive_recruitment_position(self):
        team = self._team(
            "Inactive Position Squad",
            "inactive-position-squad",
            description="Fallback text when inactive recruitment posts are hidden.",
        )
        self._position(team, "Inactive Tactical Scanner", is_active=False)

        html = self._hub_html()

        self.assertNotIn("Inactive Tactical Scanner", html)
        self.assertIn("Fallback text when inactive recruitment posts are hidden.", html)

    def _find(self, **query):
        response = self.client.get(reverse("organizations:team_find"), query)
        self.assertEqual(response.status_code, 200)
        return response

    def _names(self, **query):
        response = self._find(**query)
        return [r["team"].name if "team" in r else r["display_name"] for r in response.context["page"]]

    def _other_game(self):
        return Game.objects.create(
            name="Other Discovery Game", display_name="Other Discovery", slug="other-discovery", short_code="OD",
            category="MOBA", game_type="TEAM_VS_TEAM", platforms=["PC"], is_active=True)

    def test_find_team_shows_the_open_position(self):
        team = self._team("Directory Protocol", "directory-protocol")
        self._position(team, "Directory IGL", short_pitch="Shot-calling role open.")
        self._position(team, "Directory Support", sort_order=1, short_pitch="Utility role open.")

        html = self._find().content.decode()

        for text in ("Directory IGL", "and 1 more", "Shot-calling role open.", "Diamond+", 'href="/teams/directory-protocol/"'):
            self.assertIn(text, html)

    def test_find_team_filters_on_the_server(self):
        igl = self._team("Alpha", "alpha")
        self._position(igl, "Shot caller")
        other = self._team("Bravo", "bravo")
        self._position(other, "Lurker", is_active=False)
        Team.objects.filter(pk=other.pk).update(game_id=self._other_game().id, region="SEA")

        self.assertCountEqual(self._names(game="all"), ["Alpha", "Bravo"])
        self.assertEqual(self._names(game="discovery-f2"), ["Alpha"])
        self.assertEqual(self._names(role="initiator"), ["Alpha"])
        self.assertEqual(self._names(rank="diamond"), ["Alpha"])
        self.assertEqual(self._names(region="sea"), ["Bravo"])
        self.assertEqual(self._names(q="shot"), ["Alpha"])
        self.assertEqual(self._names(q="lurker"), [])          # the position is closed
        self.assertEqual(self._names(sort="name"), ["Alpha", "Bravo"])

    def test_find_team_pages(self):
        Team.objects.bulk_create([
            Team(name=f"Squad {i:02}", slug=f"squad-{i}", tag=f"S{i:03}", created_by=self.user, game_id=self.game.id,
                 region="Bangladesh", status=TeamStatus.ACTIVE, visibility="PUBLIC", is_recruiting=True)
            for i in range(30)])
        self.assertEqual(len(self._names(sort="name")), 24)
        self.assertEqual(self._names(sort="name", page=2)[0], "Squad 24")
        self.assertContains(self._find(sort="name"), "?sort=name&amp;page=2")

    def test_find_team_counts_only_active_members(self):
        team = self._team("Counted", "counted")
        for i, state in enumerate(("ACTIVE", "INACTIVE")):
            user = get_user_model().objects.create(username=f"counted{i}", email=f"counted{i}@example.com")
            TeamMembership.objects.create(team=team, user=user, status=state, role="PLAYER")
        self.assertContains(self._find(), "1 player<")

    def test_find_team_starts_on_the_viewers_own_game(self):
        mine = self._team("Primary Game Team", "primary-game-team")
        other = self._team("Other Game Team", "other-game-team")
        Team.objects.filter(pk=other.pk).update(game_id=self._other_game().id)
        self.assertEqual(len(self._names()), 2)                # signed out: every game
        profile, _ = UserProfile.objects.get_or_create(user=self.user)
        profile.primary_team, profile.primary_game = mine, self.game
        profile.save(update_fields=["primary_team", "primary_game"])
        self.client.force_login(self.user)
        self.assertEqual(self._names(), ["Primary Game Team"])
        self.assertEqual(len(self._names(game="all")), 2)

    def test_find_team_match_score_sorts_first(self):
        player = self._lft_player("matcher", passport_visibility=GameProfile.VISIBILITY_PUBLIC, roles=["Controller"])
        good = self._team("Good Fit", "good-fit")
        self._position(good, "Controller")
        self._position(self._team("Newer", "newer"), "Coach")
        self.client.force_login(player)
        response = self._find()
        self.assertEqual([r["team"].name for r in response.context["page"]], ["Good Fit", "Newer"])
        self.assertContains(response, "% match")

    def test_managers_can_invite_and_are_sent_to_team_hq_to_post(self):
        team = self._team("Modal Protocol", "modal-protocol")
        player = self._lft_player("wanted", display_name="Wanted Player")
        self.assertNotContains(self._find(mode="players"), "data-ft-invite=")
        self.client.force_login(self.user)
        html = self._find(mode="players").content.decode()
        self.assertIn(f'data-ft-invite="{player.pk}"', html)
        self.assertIn("/teams/modal-protocol/manage/#recruiting", html)
        response = self.client.post(f"/api/vnext/teams/{team.slug}/available-players/{player.pk}/invite/",
                                    data="{}", content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(team.vnext_invites.filter(invited_user=player, status="PENDING").exists())

    def test_organization_owner_can_post_for_the_organizations_teams(self):
        owner = get_user_model().objects.create(username="club_owner", email="club_owner@example.com")
        club = Organization.objects.create(name="Club", slug="club", ceo=owner)
        team = self._team("Club Team", "club-team")
        Team.objects.filter(pk=team.pk).update(organization=club)
        self.client.force_login(owner)
        self.assertEqual([t["name"] for t in self._find().context["my_teams"]], ["Club Team"])

    def test_a_player_can_stop_being_listed(self):
        player = self._lft_player("leaver", display_name="Leaver")
        self.client.force_login(player)
        self.assertEqual(self._names(mode="players"), ["Leaver"])
        self.assertContains(self._find(), 'value="IGL, Support"')     # the form keeps what was saved
        response = self.client.post(reverse("organizations_api:discovery_lft_profile_save"),
                                    data=json.dumps({"listed": False}), content_type="application/json")
        self.assertTrue(response.json()["success"])
        self.assertEqual(self._names(mode="players"), [])

    def test_find_team_team_recruitment_post_endpoint_creates_position(self):
        team = Team.objects.create(
            name="Post Modal Team",
            slug="post-modal-team",
            tag="PMT",
            created_by=self.user,
            game_id=self.game.id,
            region="Bangladesh",
            platform="PC",
            status=TeamStatus.ACTIVE,
            visibility="PUBLIC",
            is_recruiting=False,
            description="Created inactive until posting.",
        )
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("organizations_api:team_recruitment_position_save", kwargs={"slug": team.slug}),
            data=json.dumps({
                "title": "Modal Entry",
                "role_category": RecruitmentPosition.RoleCategory.ENTRY,
                "rank_requirement": "Diamond+",
                "region": "BD",
                "platform": "PC",
                "short_pitch": "Direct modal post.",
                "description": "Direct modal post.",
                "is_active": True,
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(RecruitmentPosition.objects.filter(team=team, title="Modal Entry").exists())
        team.refresh_from_db()
        self.assertTrue(team.is_recruiting)

    def test_find_team_team_recruitment_post_endpoint_blocks_non_manager(self):
        team = self._team("Blocked Modal Team", "blocked-modal-team")
        other_user = get_user_model().objects.create_user(
            username="blocked_modal_user",
            email="blocked-modal@example.com",
            password="testpass123",
        )
        self.client.force_login(other_user)

        response = self.client.post(
            reverse("organizations_api:team_recruitment_position_save", kwargs={"slug": team.slug}),
            data=json.dumps({"title": "Blocked Entry"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(RecruitmentPosition.objects.filter(team=team, title="Blocked Entry").exists())

    def test_find_team_lft_publish_endpoint_updates_career_and_public_passport(self):
        player = get_user_model().objects.create_user(
            username="modal_lft_player",
            email="modal-lft@example.com",
            password="testpass123",
        )
        profile, _ = UserProfile.objects.get_or_create(user=player)
        passport = GameProfile.objects.create(
            user=player,
            game=self.game,
            ign="ModalMain",
            in_game_name="ModalMain#BD",
            rank_name="Ascendant 2",
            rank_tier=8,
            main_role="Controller",
            platform="PC",
            region="BD",
            visibility=GameProfile.VISIBILITY_PUBLIC,
            status=GameProfile.STATUS_ACTIVE,
            is_lft=False,
        )
        self.client.force_login(player)

        response = self.client.post(
            reverse("organizations_api:discovery_lft_profile_save"),
            data=json.dumps({
                "career_status": "FREE_AGENT",
                "availability": "WEEKENDS",
                "primary_roles": "Controller, IGL",
                "secondary_roles": "Flex",
                "preferred_region": "BD",
                "passport_id": passport.id,
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        career = CareerProfile.objects.get(user_profile=profile)
        self.assertTrue(career.lft_enabled)
        self.assertEqual(career.career_status, "FREE_AGENT")
        self.assertEqual(career.recruiter_visibility, "PUBLIC")
        self.assertEqual(career.primary_roles, ["Controller", "IGL"])
        passport.refresh_from_db()
        self.assertTrue(passport.is_lft)

    def test_recruiting_directory_does_not_render_inactive_recruitment_position(self):
        team = self._team(
            "Directory Inactive Squad",
            "directory-inactive-squad",
            description="Directory fallback text for inactive recruitment posts.",
        )
        self._position(team, "Directory Inactive IGL", is_active=False)

        response = self.client.get(reverse("organizations:team_find"))

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertNotIn("Directory Inactive IGL", html)
        self.assertIn("Directory fallback text for inactive recruitment posts.", html)

    def test_recruiting_directory_falls_back_to_team_description_without_position(self):
        self._team(
            "Directory Fallback Squad",
            "directory-fallback-squad",
            description="Directory fallback copy for a recruiting team without active posts.",
        )

        response = self.client.get(reverse("organizations:team_find"))

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Directory fallback copy for a recruiting team without active posts.",
            response.content.decode(),
        )

    def test_old_directory_url_redirects_to_find_a_team(self):
        response = self.client.get(reverse("organizations:team_directory") + "?game=valorant")

        self.assertRedirects(
            response, reverse("organizations:team_find") + "?game=valorant", fetch_redirect_response=False
        )

    def test_recruiting_directory_platform_filter_matches_recruitment_position(self):
        pc_team = self._team("PC Protocol", "pc-protocol")
        self._position(pc_team, "PC Controller", platform="PC")
        mobile_team = self._team("Mobile Protocol", "mobile-protocol")
        self._position(mobile_team, "Mobile Scanner", platform="Mobile")

        response = self.client.get(
            reverse("organizations:team_find") + "?platform=Mobile"
        )

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("Mobile Scanner", html)
        self.assertNotIn("PC Controller", html)

    def test_recruiting_directory_available_players_shows_public_profiles_only(self):
        public_user = get_user_model().objects.create_user(
            username="public_lft_player",
            email="public-lft@example.com",
            password="testpass123",
        )
        private_user = get_user_model().objects.create_user(
            username="private_lft_player",
            email="private-lft@example.com",
            password="testpass123",
        )
        public_profile, _ = UserProfile.objects.get_or_create(user=public_user)
        private_profile, _ = UserProfile.objects.get_or_create(user=private_user)
        public_profile.display_name = "Public LFT Player"
        private_profile.display_name = "Private LFT Player"
        public_profile.save(update_fields=["display_name"])
        private_profile.save(update_fields=["display_name"])
        CareerProfile.objects.update_or_create(
            user_profile=public_profile,
            defaults={
                "career_status": "LOOKING",
                "lft_enabled": True,
                "primary_roles": ["IGL", "Support"],
                "preferred_region": "BD",
                "availability": "WEEKENDS",
                "recruiter_visibility": "PUBLIC",
            },
        )
        CareerProfile.objects.update_or_create(
            user_profile=private_profile,
            defaults={
                "career_status": "LOOKING",
                "lft_enabled": True,
                "primary_roles": ["Duelist"],
                "preferred_region": "BD",
                "availability": "WEEKENDS",
                "recruiter_visibility": "PRIVATE",
            },
        )

        response = self.client.get(reverse("organizations:team_find"), {"mode": "players"})

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("Public LFT Player", html)
        self.assertIn("/@public_lft_player/", html)
        self.assertIn("IGL", html)
        self.assertNotIn("Private LFT Player", html)
        self.assertNotIn("/available-players/", html)

    def test_recruiting_directory_available_player_shows_public_passport_summary(self):
        self._lft_player(
            "passport_lft_player",
            display_name="Passport LFT Player",
            passport_visibility=GameProfile.VISIBILITY_PUBLIC,
            passport_rank="Ascendant 1",
            passport_platform="PC",
        )

        response = self.client.get(reverse("organizations:team_find"), {"mode": "players"})

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("Passport LFT Player", html)
        self.assertIn("Discovery F2", html)
        self.assertIn("passport_lft_player#123", html)
        self.assertIn("Ascendant 1", html)
        self.assertIn("Initiator", html)
        self.assertIn("PC", html)

    def test_recruiting_directory_hides_lft_disabled_career_profile(self):
        self._lft_player(
            "not_lft_player",
            display_name="Not LFT Player",
            lft_enabled=False,
            passport_visibility=GameProfile.VISIBILITY_PUBLIC,
            passport_rank="Hidden Rank",
        )

        response = self.client.get(reverse("organizations:team_find"), {"mode": "players"})

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertNotIn("Not LFT Player", html)
        self.assertNotIn("Hidden Rank", html)

    def test_recruiting_directory_hides_private_game_profile_data(self):
        self._lft_player(
            "private_passport_player",
            display_name="Private Passport Player",
            passport_visibility=GameProfile.VISIBILITY_PRIVATE,
            passport_rank="Private Immortal",
        )

        response = self.client.get(reverse("organizations:team_find"), {"mode": "players"})

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("Private Passport Player", html)
        self.assertNotIn("private_passport_player#123", html)
        self.assertNotIn("Private Immortal", html)

    def test_recruiting_directory_hides_protected_game_profile_data(self):
        self._lft_player(
            "protected_passport_player",
            display_name="Protected Passport Player",
            passport_visibility=GameProfile.VISIBILITY_PROTECTED,
            passport_rank="Protected Immortal",
        )

        response = self.client.get(reverse("organizations:team_find"), {"mode": "players"})

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("Protected Passport Player", html)
        self.assertNotIn("protected_passport_player#123", html)
        self.assertNotIn("Protected Immortal", html)

    def test_recruiting_directory_hides_suspended_game_profile_data(self):
        self._lft_player(
            "suspended_passport_player",
            display_name="Suspended Passport Player",
            passport_visibility=GameProfile.VISIBILITY_PUBLIC,
            passport_status=GameProfile.STATUS_SUSPENDED,
            passport_rank="Suspended Radiant",
        )

        response = self.client.get(reverse("organizations:team_find"), {"mode": "players"})

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("Suspended Passport Player", html)
        self.assertNotIn("suspended_passport_player#123", html)
        self.assertNotIn("Suspended Radiant", html)
