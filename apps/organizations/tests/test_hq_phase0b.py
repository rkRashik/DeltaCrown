"""Team HQ Phase 0b: manager hierarchy, no self slot changes, roster lock enforcement."""
import json

from django.test import Client, TestCase

from apps.organizations.choices import MembershipRole, MembershipStatus
from apps.organizations.services.roster_capacity import roster_locked_message
from apps.organizations.tests.factories import TeamFactory, TeamMembershipFactory, UserFactory


class HqPhase0bTests(TestCase):
    def setUp(self):
        self.owner = UserFactory(username="p0b_owner")
        self.team = TeamFactory.create_independent(created_by=self.owner, name="Phase0b Team")
        self.m_owner = self._member(self.owner, MembershipRole.OWNER)
        self.manager = UserFactory(username="p0b_manager")
        self.m_manager = self._member(self.manager, MembershipRole.MANAGER)
        self.manager2 = UserFactory(username="p0b_manager2")
        self.m_manager2 = self._member(self.manager2, MembershipRole.MANAGER)
        self.player = UserFactory(username="p0b_player")
        self.m_player = self._member(self.player, MembershipRole.SUBSTITUTE, roster_slot="SUBSTITUTE")
        self.client = Client()

    def _member(self, user, role, **kw):
        return TeamMembershipFactory(team=self.team, user=user, role=role, status=MembershipStatus.ACTIVE, **kw)

    def _post(self, user, path, body=None):
        self.client.force_login(user)
        return self.client.post(
            f"/api/vnext/teams/{self.team.slug}/{path}", data=json.dumps(body or {}), content_type="application/json"
        )

    def _role(self, user, membership, body):
        return self._post(user, f"members/{membership.id}/role/", body)

    def test_manager_cannot_change_another_manager(self):
        r = self._role(self.manager, self.m_manager2, {"role": MembershipRole.PLAYER})
        self.assertEqual(r.status_code, 403)
        self.m_manager2.refresh_from_db()
        self.assertEqual(self.m_manager2.role, MembershipRole.MANAGER)

    def test_only_owner_can_make_a_manager(self):
        self.assertEqual(self._role(self.manager, self.m_player, {"role": MembershipRole.MANAGER}).status_code, 403)
        self.assertEqual(self._role(self.owner, self.m_player, {"role": MembershipRole.MANAGER}).status_code, 200)

    def test_manager_can_still_edit_players(self):
        r = self._role(self.manager, self.m_player, {"roster_slot": "STARTER"})
        self.assertEqual(r.status_code, 200)

    def test_manager_cannot_remove_manager_but_owner_can(self):
        self.assertEqual(self._post(self.manager, f"members/{self.m_manager2.id}/remove/").status_code, 403)
        self.assertEqual(self._post(self.owner, f"members/{self.m_manager2.id}/remove/").status_code, 200)

    def test_player_cannot_change_own_slot(self):
        r = self._role(self.player, self.m_player, {"roster_slot": "STARTER"})
        self.assertEqual(r.status_code, 400)
        self.m_player.refresh_from_db()
        self.assertEqual(self.m_player.roster_slot, "SUBSTITUTE")
        self.assertEqual(self._role(self.player, self.m_player, {"display_name": "Sub"}).status_code, 200)

    def test_locked_roster_blocks_manager_and_player_but_not_owner(self):
        self.team.roster_locked = True
        self.team.save(update_fields=["roster_locked"])
        r = self._role(self.manager, self.m_player, {"roster_slot": "STARTER"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error_code"], "ROSTER_LOCKED")
        self.assertEqual(self._post(self.player, "leave/").status_code, 400)
        self.assertEqual(self._post(self.manager, f"members/{self.m_player.id}/remove/").status_code, 400)
        # Non-roster fields still save while locked
        self.assertEqual(self._role(self.manager, self.m_player, {"display_name": "Bench"}).status_code, 200)
        self.assertEqual(self._role(self.owner, self.m_player, {"roster_slot": "STARTER"}).status_code, 200)

    def test_lock_message_helper(self):
        self.assertIsNone(roster_locked_message(self.team, self.player))
        self.team.roster_locked = True
        self.assertIsNone(roster_locked_message(self.team, self.owner))
        self.assertIn("locked", roster_locked_message(self.team, self.player))
