"""Organization settings backend: the fields and actions the rebuilt settings page relies on."""
import pytest
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.organizations.models import Organization, OrganizationMembership, Team
from apps.organizations.models.organization_profile import OrganizationProfile
from apps.organizations.services.org_detail_service import get_org_detail_context

User = get_user_model()


@pytest.mark.django_db
class OrgSettingsBackendTests(TestCase):
    def setUp(self):
        self.api = APIClient()
        # The owner deliberately has no OrganizationMembership row, as on many real orgs.
        self.owner = User.objects.create_user(username='owner', email='o@test.com', password='pass')
        self.manager = User.objects.create_user(username='mgr', email='m@test.com', password='pass')
        self.player = User.objects.create_user(username='player_one', email='p@test.com', password='pass')
        self.org = Organization.objects.create(name='Night Owls', slug='night-owls', ceo=self.owner)
        self.mgr_row = OrganizationMembership.objects.create(organization=self.org, user=self.manager, role='MANAGER')

    def post(self, user, path, data, fmt='json'):
        self.api.force_authenticate(user)
        return self.api.post(f'/api/vnext/orgs/{self.org.slug}/{path}', data, format=fmt)

    # ---- settings fields ----
    def test_saves_profile_links_recruiting_and_payout_fields(self):
        r = self.post(self.owner, 'settings/', {
            'tag': 'nwl', 'founded_year': '2021', 'organization_type': 'pro', 'hq_city': 'Dhaka',
            'region_code': 'bd', 'business_email': 'team@owls.gg', 'twitch': 'https://twitch.tv/owls',
            'twitter': '@nightowls', 'is_recruiting': '1', 'recruiting_note': 'IGL wanted',
            'payout_method': 'bank', 'currency': 'USD', 'org_take': '25',
        }, fmt='multipart')
        assert r.status_code == 200, r.content
        p = OrganizationProfile.objects.get(organization=self.org)
        self.org.refresh_from_db()
        assert (p.tag, p.founded_year, p.organization_type, p.region_code) == ('NWL', 2021, 'pro', 'BD')
        assert p.is_recruiting is True and p.recruiting_note == 'IGL wanted'
        assert (p.payout_method, p.currency, p.twitch) == ('bank', 'USD', 'https://twitch.tv/owls')
        assert self.org.twitter == 'nightowls'
        assert self.org.revenue_split_config['org_take'] == 25

    def test_rejects_bad_values_and_names_the_field(self):
        for data, field in [({'website': 'not a link'}, 'website'), ({'tag': 'TOO-LONG!'}, 'tag'),
                            ({'founded_year': '1800'}, 'founded_year'), ({'organization_type': 'cult'}, 'organization_type')]:
            r = self.post(self.owner, 'settings/', data)
            assert r.status_code == 400, data
            assert r.json()['details']['field'] == field

    def test_name_taken_is_a_clean_400(self):
        Organization.objects.create(name='Other Org', slug='other-org', ceo=self.player)
        r = self.post(self.owner, 'settings/', {'name': 'other org'})
        assert r.status_code == 400 and r.json()['error_code'] == 'NAME_TAKEN'

    # ---- staff ----
    def test_owner_without_staff_row_can_add_by_username(self):
        r = self.post(self.owner, 'members/add/', {'username': 'player_one', 'role': 'SCOUT'})
        assert r.status_code == 201, r.content
        assert OrganizationMembership.objects.filter(organization=self.org, user=self.player, role='SCOUT').exists()

    def test_manager_cannot_add_or_promote_managers(self):
        assert self.post(self.manager, 'members/add/', {'username': 'player_one', 'role': 'MANAGER'}).status_code == 403
        row = OrganizationMembership.objects.create(organization=self.org, user=self.player, role='SCOUT')
        assert self.post(self.manager, f'members/{row.id}/role/', {'role': 'MANAGER'}).status_code == 403
        assert self.post(self.manager, f'members/{row.id}/role/', {'role': 'ANALYST'}).status_code == 200

    def test_detail_context_lists_owner_first_even_without_row(self):
        ctx = get_org_detail_context(org_slug=self.org.slug, viewer=self.owner)
        assert [m['username'] for m in ctx['staff_members']] == ['owner', 'mgr']
        assert ctx['staff_members'][0]['is_ceo'] and ctx['staff_members'][0]['id'] is None

    # ---- verification ----
    def test_verification_request_is_recorded_once(self):
        assert self.post(self.owner, 'verification/', {'note': 'short'}).status_code == 400
        r = self.post(self.manager, 'verification/', {'note': 'Playing since 2021, see discord.gg/owls and our results.'})
        assert r.status_code == 200
        assert OrganizationProfile.objects.get(organization=self.org).verification_requested_at is not None

    # ---- transfer ----
    def test_transfer_requires_owner_and_exact_name(self):
        assert self.post(self.manager, 'transfer/', {'membership_id': self.mgr_row.id, 'confirm_name': 'Night Owls'}).status_code == 403
        assert self.post(self.owner, 'transfer/', {'membership_id': self.mgr_row.id, 'confirm_name': 'night owls'}).status_code == 400
        r = self.post(self.owner, 'transfer/', {'membership_id': self.mgr_row.id, 'confirm_name': 'Night Owls'})
        assert r.status_code == 200 and r.json()['new_owner'] == 'mgr'
        self.org.refresh_from_db()
        assert self.org.ceo_id == self.manager.id
        assert OrganizationMembership.objects.get(organization=self.org, user=self.manager).role == 'CEO'
        assert OrganizationMembership.objects.get(organization=self.org, user=self.owner).role == 'MANAGER'

    # ---- delete ----
    def test_delete_blocked_while_org_owns_a_team(self):
        Team.objects.create(name='Owls A', organization=self.org, game_id=1, region='BD', status='ACTIVE', visibility='PUBLIC')
        r = self.post(self.owner, 'delete/', {'confirm_name': 'Night Owls'})
        assert r.status_code == 400 and r.json()['error_code'] == 'HAS_TEAMS'
        assert Organization.objects.filter(id=self.org.id).exists()

    def test_owner_deletes_empty_org_with_exact_name(self):
        assert self.post(self.manager, 'delete/', {'confirm_name': 'Night Owls'}).status_code == 403
        assert self.post(self.owner, 'delete/', {'confirm_name': 'Night'}).status_code == 400
        assert self.post(self.owner, 'delete/', {'confirm_name': 'Night Owls'}).status_code == 200
        assert not Organization.objects.filter(id=self.org.id).exists()

    # ---- page address ----
    def test_slug_change_redirects_old_links_and_has_a_cooldown(self):
        assert self.post(self.manager, 'address/', {'slug': 'owls'}).status_code == 403
        assert self.post(self.owner, 'address/', {'slug': 'Bad Slug!'}).status_code == 400
        assert self.post(self.owner, 'address/', {'slug': 'create'}).status_code == 400
        r = self.post(self.owner, 'address/', {'slug': 'owls'})
        assert r.status_code == 200 and r.json()['slug'] == 'owls'
        self.org.refresh_from_db()
        assert self.org.slug == 'owls'
        old = self.client.get('/orgs/night-owls/?ref=x')
        assert old.status_code == 301 and old['Location'] == '/orgs/owls/?ref=x'
        self.api.force_authenticate(self.owner)
        again = self.api.post('/api/vnext/orgs/owls/address/', {'slug': 'owls-two'}, format='json')
        assert again.status_code == 400 and again.json()['error_code'] == 'SLUG_COOLDOWN'

    def test_old_slug_cannot_be_claimed_by_another_org(self):
        self.post(self.owner, 'address/', {'slug': 'owls'})
        other = Organization.objects.create(name='Hawks', slug='hawks', ceo=self.player)
        self.api.force_authenticate(self.player)
        r = self.api.post(f'/api/vnext/orgs/{other.slug}/address/', {'slug': 'night-owls'}, format='json')
        assert r.status_code == 400

    # ---- activity ----
    def test_actions_are_recorded_in_the_activity_log(self):
        from apps.organizations.models.org_activity import OrganizationActivity
        self.post(self.owner, 'settings/', {'tag': 'NWL', 'description': 'Hello'})
        self.post(self.owner, 'members/add/', {'username': 'player_one', 'role': 'SCOUT'})
        summaries = list(OrganizationActivity.objects.filter(organization=self.org).values_list('summary', flat=True))
        assert 'Added player_one as Scout' in summaries
        assert any(s.startswith('Updated') and 'about' in s and 'tag' in s for s in summaries)

    def test_saving_unchanged_values_logs_nothing(self):
        from apps.organizations.models.org_activity import OrganizationActivity
        self.post(self.owner, 'settings/', {'tag': 'NWL'})
        before = OrganizationActivity.objects.filter(organization=self.org, action='settings').count()
        self.post(self.owner, 'settings/', {'tag': 'NWL', 'is_recruiting': 'false'})
        assert OrganizationActivity.objects.filter(organization=self.org, action='settings').count() == before
