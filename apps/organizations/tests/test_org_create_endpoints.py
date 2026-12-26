"""Creating an organization: the page, the live name and address checks, and what gets saved."""
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from apps.organizations.models import Organization, OrganizationMembership
from apps.organizations.tests.factories import TeamFactory, UserFactory


def png(name='crest.png'):
    buf = BytesIO()
    Image.new('RGB', (32, 32), '#CFA75A').save(buf, 'PNG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')


class CreateOrganizationTests(TestCase):
    def setUp(self):
        self.user = UserFactory()
        self.client.force_login(self.user)
        self.url = reverse('organizations_api:create_organization')

    def create(self, **data):
        return self.client.post(self.url, {'name': 'Syntax Esports', 'slug': 'syntax-esports', **data})

    def test_saves_every_field_the_form_sends(self):
        r = self.create(tag='syn', organization_type='pro', hq_city='Dhaka', region_code='BD', description='We play.', logo=png())
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()['organization_url'], '/orgs/syntax-esports/')
        org = Organization.objects.get(slug='syntax-esports')
        p = org.profile
        self.assertEqual((org.ceo, org.description, p.tag, p.organization_type, p.hq_city, p.region_code),
                         (self.user, 'We play.', 'SYN', 'pro', 'Dhaka', 'BD'))
        self.assertTrue(org.logo)
        self.assertFalse(org.badge)
        self.assertEqual(OrganizationMembership.objects.get(organization=org).role, 'CEO')
        org.logo.delete(save=False)

    def test_crest_must_be_an_image(self):
        r = self.create(logo=SimpleUploadedFile('crest.png', b'<script>1</script>', content_type='image/png'))
        self.assertEqual((r.status_code, r.json()['details']['field']), (400, 'logo'))
        self.assertFalse(Organization.objects.exists())

    def test_settings_crest_must_be_an_image(self):
        self.create()
        r = self.client.post('/api/vnext/orgs/syntax-esports/settings/',
                             {'logo': SimpleUploadedFile('a.svg', b'<svg onload="1"/>', content_type='image/svg+xml')})
        self.assertEqual((r.status_code, r.json()['details']['field']), (400, 'logo'))

    def test_errors_name_the_field(self):
        Organization.objects.create(name='Taken', slug='taken', ceo=UserFactory())
        for data, field in (({'name': 'TAKEN'}, 'name'), ({'slug': 'taken'}, 'slug'), ({'slug': 'settings'}, 'slug'), ({'tag': 'a b'}, 'tag')):
            with self.subTest(data):
                self.assertEqual(self.create(**data).json()['details'].get('field'), field)
        self.assertIn('name', self.client.post(self.url, {}).json()['details'])

    def test_name_without_latin_letters_needs_an_address(self):
        r = self.client.post(self.url, {'name': 'ঢাকা ক্লাব'})
        self.assertEqual(r.json()['details']['field'], 'slug')
        self.assertEqual(self.create(name='ঢাকা ক্লাব', slug='dhaka-club').status_code, 201)

    def test_one_organization_each(self):
        self.create()
        self.assertEqual(self.create(name='Second', slug='second').status_code, 403)
        page = self.client.get(reverse('organizations:org_create'))
        self.assertContains(page, 'You already own Syntax Esports')
        self.assertNotContains(page, 'id="oc-form"')

    def test_live_checks(self):
        Organization.objects.create(name='Taken', slug='taken', ceo=UserFactory())
        for field, value, ok in (('name', 'taken', False), ('name', 'Fresh', True), ('slug', 'taken', False),
                                 ('slug', 'hub', False), ('slug', 'fresh', True)):
            with self.subTest(value):
                r = self.client.get(reverse(f'organizations_api:validate_organization_{field}'), {field: value})
                self.assertIs(r.json()['ok'], ok)

    def test_signed_out(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse('organizations:org_create')).status_code, 302)
        self.assertIn(self.create().status_code, (401, 403))


class DirectoryPagesTests(TestCase):
    def test_every_page_number_is_reachable(self):
        owner = UserFactory()
        Organization.objects.bulk_create([
            Organization(name=f'Org {i}', slug=f'org-{i}', public_id=f'ORG_T{i}', ceo=owner) for i in range(43)])
        r = self.client.get(reverse('organizations:org_directory'))
        self.assertContains(r, 'href="?page=2"')

    def test_a_new_empty_organization_does_not_start_at_the_top(self):
        club = Organization.objects.create(name='Zeta club', slug='zeta', ceo=UserFactory())
        TeamFactory(organization=club)
        Organization.objects.create(name='Brand new', slug='brand-new', ceo=UserFactory())
        r = self.client.get(reverse('organizations:org_directory'))
        self.assertEqual([o.name for o in r.context['top_three_orgs']], ['Zeta club', 'Brand new'])
