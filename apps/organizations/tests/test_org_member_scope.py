"""Member role changes and removals act only inside the organization named in the route."""

from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.organizations.models import Organization, OrganizationMembership

User = get_user_model()


class OrgMemberScopeTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.boss = self._user("scope_boss")  # CEO of both organizations
        self.outsider = self._user("scope_outsider")  # CEO of neither
        self.org_a = Organization.objects.create(name="Scope A", slug="scope-a", ceo=self.boss)
        self.org_b = Organization.objects.create(name="Scope B", slug="scope-b", ceo=self.boss)
        for org in (self.org_a, self.org_b):
            OrganizationMembership.objects.create(organization=org, user=self.boss, role="CEO")
        self.scout_b = OrganizationMembership.objects.create(
            organization=self.org_b, user=self._user("scope_scout"), role="SCOUT")

    def _user(self, name):
        return User.objects.create_user(username=name, email=f"{name}@example.test", password="x")

    def _post(self, actor, slug, membership_id, action, **body):
        self.client.force_authenticate(user=actor)
        return self.client.post(f"/api/vnext/orgs/{slug}/members/{membership_id}/{action}/", body)

    def _role(self):
        return OrganizationMembership.objects.get(pk=self.scout_b.pk).role

    def test_role_change_through_another_organizations_route_is_refused(self):
        response = self._post(self.boss, "scope-a", self.scout_b.pk, "role", role="ANALYST")

        self.assertEqual(response.json()["error_code"], "MEMBERSHIP_NOT_FOUND", response.content)
        self.assertEqual(self._role(), "SCOUT")

    def test_removal_through_another_organizations_route_is_refused(self):
        response = self._post(self.boss, "scope-a", self.scout_b.pk, "remove")

        self.assertEqual(response.status_code, 404, response.content)
        self.assertTrue(OrganizationMembership.objects.filter(pk=self.scout_b.pk).exists())

    def test_unknown_organization_changes_nothing(self):
        for action in ("role", "remove"):
            response = self._post(self.boss, "scope-missing", self.scout_b.pk, action, role="ANALYST")
            self.assertEqual(response.status_code, 404, response.content)
        self.assertEqual(self._role(), "SCOUT")

    def test_no_authority_in_the_organization_is_refused(self):
        for action in ("role", "remove"):
            response = self._post(self.outsider, "scope-b", self.scout_b.pk, action, role="ANALYST")
            self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(self._role(), "SCOUT")

    def test_matching_route_still_works_and_the_ceo_stays_protected(self):
        self.assertEqual(self._post(self.boss, "scope-b", self.scout_b.pk, "role", role="ANALYST").status_code, 200)
        self.assertEqual(self._role(), "ANALYST")
        ceo = OrganizationMembership.objects.get(organization=self.org_b, role="CEO")
        self.assertEqual(self._post(self.boss, "scope-b", ceo.pk, "remove").status_code, 403)
        self.assertEqual(self._post(self.boss, "scope-b", self.scout_b.pk, "remove").status_code, 200)
        self.assertFalse(OrganizationMembership.objects.filter(pk=self.scout_b.pk).exists())

    def test_control_plane_sends_the_membership_id(self):
        # The settings script moved to org-settings.js; each staff row carries the membership id
        # (org_detail_service builds rows with 'id': membership.id) and the script reads that attribute.
        template = Path(settings.BASE_DIR, "templates/organizations/org/org_control_plane.html").read_text("utf-8")
        script = Path(settings.BASE_DIR, "static/organizations/js/org-settings.js").read_text("utf-8")

        self.assertIn('data-member="{{ m.id|default_if_none:\'\' }}"', template)
        self.assertEqual(script.count("/members/${row.dataset.member}/"), 2)
        self.assertNotIn("userId", script)
        self.assertNotIn("user_id", script)
