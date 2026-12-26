"""One set of rules for getting on (and off) a team, whichever way a player comes in."""
import json
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from apps.notifications.models import Notification
from apps.organizations.choices import MembershipRole, MembershipStatus
from apps.organizations.models import OrganizationMembership, TeamInvite, TeamMembership
from apps.organizations.models.join_request import TeamJoinRequest
from apps.organizations.models.training import PracticeSession, ScrimRequest, TryoutApplication
from apps.organizations.services.training_service import TeamTrainingService
from apps.organizations.tests.factories import OrganizationFactory, TeamFactory, TeamMembershipFactory, UserFactory


class Base(TestCase):
    def setUp(self):
        self.owner, self.player = UserFactory(username='boss'), UserFactory(username='newbie')
        self.team = self.make_team('Alpha', self.owner)

    def make_team(self, name, owner, **kw):
        team = TeamFactory(name=name, created_by=owner, invite_code=name.lower() + 'code', **{'organization': None, **kw})
        team.refresh_from_db()
        TeamMembershipFactory(team=team, user=owner, role=MembershipRole.OWNER)
        return team

    def api(self, user, path, body=None, team=None):
        self.client.force_login(user)
        r = self.client.post(f'/api/vnext/teams/{(team or self.team).slug}/{path}', json.dumps(body or {}), content_type='application/json')
        return r.status_code, r.json()

    def on_team(self, user, team=None):
        return TeamMembership.objects.filter(team=team or self.team, user=user, status=MembershipStatus.ACTIVE).exists()


class JoinLinkTests(Base):
    def test_the_link_lets_a_player_join_and_tells_the_team(self):
        self.assertContains(self.client.get('/teams/join/alphacode/'), 'Sign in to join')
        self.assertEqual(self.client.post('/teams/join/alphacode/').status_code, 302)
        self.client.force_login(self.player)
        self.assertContains(self.client.get('/teams/join/alphacode/'), 'Join as newbie')
        TeamInvite.objects.create(team=self.team, invited_user=self.player, inviter=self.owner)
        TeamJoinRequest.objects.create(team=self.team, user=self.player)
        self.assertRedirects(self.client.post('/teams/join/alphacode/'), self.team.get_absolute_url(), fetch_redirect_response=False)
        self.assertTrue(self.on_team(self.player))
        self.assertTrue(Notification.objects.filter(recipient=self.owner, title__contains='newbie joined').exists())
        self.assertFalse(TeamInvite.objects.filter(status='PENDING').exists())
        self.assertFalse(TeamJoinRequest.objects.filter(status__in=TeamJoinRequest.OPEN).exists())

    def test_a_reset_link_stops_working(self):
        status, body = self.api(self.owner, 'invite-link/', {'regenerate': True})
        self.assertEqual(status, 200)
        self.assertEqual(self.client.get('/teams/join/alphacode/').status_code, 404)
        self.client.force_login(self.player)
        self.assertEqual(self.client.get(body['invite_url']).status_code, 200)

    def test_the_link_does_not_get_around_the_rules(self):
        self.client.force_login(self.player)
        other = self.make_team('Beta', self.player, game_id=self.team.game_id)
        self.assertContains(self.client.post('/teams/join/alphacode/'), 'Beta', status_code=400)
        TeamMembership.objects.filter(team=other).delete()
        self.team.roster_locked = True
        self.team.save()
        self.assertContains(self.client.post('/teams/join/alphacode/'), 'locked', status_code=400)
        self.team.roster_locked = False
        self.team.save()
        TeamMembershipFactory(team=self.team, user=self.player, status=MembershipStatus.SUSPENDED)
        self.assertContains(self.client.post('/teams/join/alphacode/'), 'suspended', status_code=400)
        self.assertFalse(self.on_team(self.player))

    def test_a_returning_player_starts_fresh(self):
        old = TeamMembershipFactory(team=self.team, user=self.player, status=MembershipStatus.INACTIVE)
        TeamMembership.objects.filter(pk=old.pk).update(joined_at=timezone.now() - timedelta(days=400), left_at=timezone.now(), left_reason='Kicked')
        self.client.force_login(self.player)
        self.client.post('/teams/join/alphacode/')
        old.refresh_from_db()
        self.assertEqual((old.status, old.left_at, old.left_reason), (MembershipStatus.ACTIVE, None, ''))
        self.assertLess(timezone.now() - old.joined_at, timedelta(minutes=5))


class InviteTests(Base):
    def test_an_invite_reaches_the_player_and_can_be_accepted_on_the_page(self):
        self.assertEqual(self.api(self.owner, 'invite/', {'username_or_email': 'NEWBIE', 'role': 'PLAYER'})[0], 200)
        self.assertTrue(Notification.objects.filter(recipient=self.player, title__icontains='Alpha').exists())
        self.assertEqual(self.api(self.owner, 'invite/', {'username_or_email': 'newbie', 'role': 'PLAYER'})[0], 400)
        self.client.force_login(self.player)
        self.assertContains(self.client.get('/teams/invites/'), 'Alpha')
        membership = TeamMembership.objects.get(team=self.team, user=self.player)
        self.assertFalse(self.on_team(self.player))
        self.assertEqual(self.client.post(f'/api/vnext/teams/invites/membership/{membership.pk}/accept/').status_code, 200)
        self.assertTrue(self.on_team(self.player))

    def test_a_blank_address_never_matches_somebody_elses_invite(self):
        TeamInvite.objects.create(team=self.team, invited_user=self.player, inviter=self.owner, invited_email='')
        stranger = UserFactory(username='no_mail')
        type(stranger).objects.filter(pk=stranger.pk).update(email='')
        self.client.force_login(stranger)
        self.assertNotContains(self.client.get('/teams/invites/'), 'Alpha')

    def test_player_search_does_not_give_away_names_or_addresses(self):
        type(self.player).objects.filter(pk=self.player.pk).update(first_name='Secret', last_name='Realname', email='private.person@example.com')
        self.client.force_login(self.owner)
        url = f'/api/vnext/teams/{self.team.slug}/search-players/?q='
        self.assertNotContains(self.client.get(url + 'private.person'), 'newbie')
        self.assertContains(self.client.get(url + 'private.person@example.com'), 'newbie')
        found = self.client.get(url + 'newb')
        self.assertContains(found, 'newbie')
        self.assertNotContains(found, 'Realname')

    def test_status_cannot_put_somebody_on_the_team(self):
        self.api(self.owner, 'invite/', {'username_or_email': 'newbie', 'role': 'PLAYER'})
        m = TeamMembership.objects.get(team=self.team, user=self.player)
        self.client.force_login(self.owner)
        url = f'/api/vnext/teams/{self.team.slug}/members/{m.pk}/status/'
        self.assertEqual(self.client.post(url, {'status': 'ACTIVE'}).status_code, 400)
        TeamMembership.objects.filter(pk=m.pk).update(status=MembershipStatus.ACTIVE)
        self.assertEqual(self.client.post(url, {'status': 'SUSPENDED', 'reason': 'Late'}).status_code, 200)
        self.make_team('Gamma', self.player, game_id=self.team.game_id)
        self.assertContains(self.client.post(url, {'status': 'ACTIVE'}), 'Gamma', status_code=400)


class RequestTests(Base):
    def test_accepting_a_request_adds_the_player_once(self):
        self.team.is_recruiting = True
        self.team.save()
        self.assertEqual(self.api(self.player, 'apply/', {'message': 'Hi'})[0], 200)
        self.assertTrue(Notification.objects.filter(recipient=self.owner, title__contains='newbie').exists())
        jr = TeamJoinRequest.objects.get()
        self.assertEqual(self.api(self.owner, f'join-requests/{jr.pk}/review/', {'action': 'accept'})[0], 200)
        self.assertTrue(self.on_team(self.player))

    def test_an_offer_can_be_accepted(self):
        app = TeamTrainingService.apply_for_tryout(team=self.team, applicant=self.player)
        TeamTrainingService.review_tryout_application(application=app, actor=self.owner, status='ACCEPTED')
        self.assertTrue(Notification.objects.filter(recipient=self.player, title__contains='passed the tryout').exists())
        self.assertEqual(self.api(self.owner, f'training/tryouts/{app.pk}/offer/')[0], 200)
        jr = TeamJoinRequest.objects.get()
        status, body = self.api(self.player, f'apply/offers/{jr.pk}/', {'action': 'accept'})
        self.assertEqual((status, body.get('status')), (200, 'ACCEPTED'))
        self.assertTrue(self.on_team(self.player))


class OwnershipTests(Base):
    def org_team(self):
        ceo = UserFactory(username='ceo')
        org = OrganizationFactory(ceo=ceo)
        OrganizationMembership.objects.get_or_create(organization=org, user=ceo, defaults={'role': 'CEO'})
        return ceo, self.make_team('Orgside', UserFactory(username='captain'), organization=org)

    def test_an_organization_ceo_can_lock_read_activity_and_hand_over(self):
        ceo, team = self.org_team()
        TeamMembershipFactory(team=team, user=self.player)
        self.assertEqual(self.api(ceo, 'roster/lock/', {'locked': True}, team)[0], 200)
        self.assertEqual(self.client.get(f'/api/vnext/teams/{team.slug}/activity/?page=x').status_code, 200)
        self.api(ceo, 'roster/lock/', {'locked': False}, team)
        target = TeamMembership.objects.get(team=team, user=self.player)
        status, body = self.api(ceo, 'transfer-ownership/', {'member_id': target.pk, 'confirm': True}, team)
        self.assertEqual(status, 200, body)
        roles = dict(TeamMembership.objects.filter(team=team).values_list('user__username', 'role'))
        self.assertEqual(roles, {'captain': 'MANAGER', 'newbie': 'OWNER'})
        team.refresh_from_db()
        self.assertEqual(team.created_by, self.player)

    def test_a_manager_cannot_lock_the_roster(self):
        TeamMembershipFactory(team=self.team, user=self.player, role=MembershipRole.MANAGER)
        self.assertEqual(self.api(self.player, 'roster/lock/', {'locked': True})[0], 403)

    def test_a_new_name_keeps_the_page_address(self):
        slug = self.team.slug
        self.assertEqual(self.api(self.owner, 'profile/', {'name': 'Alpha Prime'})[0], 200)
        self.team.refresh_from_db()
        self.assertEqual((self.team.name, self.team.slug), ('Alpha Prime', slug))
        self.assertEqual(self.api(self.owner, 'profile/', {'preferred_server': 'x' * 400})[0], 400)

    def test_disbanding_closes_everything_that_was_open(self):
        TeamMembershipFactory(team=self.team, user=self.player)
        TeamJoinRequest.objects.create(team=self.team, user=UserFactory(username='hopeful'))
        status, body = self.api(self.owner, 'disband/', {'confirm': self.team.name})
        self.assertEqual(status, 200, body)
        self.assertFalse(TeamJoinRequest.objects.filter(status__in=TeamJoinRequest.OPEN).exists())
        self.assertTrue(Notification.objects.filter(recipient=self.player, title__contains='disbanded').exists())


class TrainingCancelTests(Base):
    def test_plans_can_be_called_off(self):
        soon = timezone.now() + timedelta(days=1)
        rival_boss = UserFactory(username='rival')
        rival = self.make_team('Rivals', rival_boss, game_id=self.team.game_id)
        scrim = ScrimRequest.objects.create(requesting_team=self.team, created_by=self.owner, title='Friday', scheduled_at=soon)
        TeamTrainingService.accept_scrim_request(scrim_request=scrim, accepting_team=rival, actor=rival_boss)
        self.assertTrue(Notification.objects.filter(recipient=self.owner, title__contains='accepted your scrim').exists())
        self.assertEqual(self.api(self.player, f'training/scrims/{scrim.pk}/cancel/')[0], 403)
        self.assertEqual(self.api(self.owner, f'training/scrims/{scrim.pk}/cancel/')[0], 200)
        scrim.refresh_from_db()
        self.assertEqual((scrim.status, scrim.booking.status), ('CANCELLED', 'CANCELLED'))
        self.assertTrue(Notification.objects.filter(recipient=rival_boss, title__contains='cancelled your scrim').exists())
        self.assertEqual(self.api(self.owner, f'training/scrims/{scrim.pk}/cancel/')[0], 400)
        practice = PracticeSession.objects.create(team=self.team, created_by=self.owner, title='Aim', scheduled_at=soon)
        self.assertEqual(self.api(self.owner, f'training/practice/{practice.pk}/cancel/')[0], 200)
        practice.refresh_from_db()
        self.assertEqual(practice.status, 'CANCELLED')
        self.assertEqual(TryoutApplication.objects.count(), 0)


class TeamFeedTests(Base):
    def test_a_post_is_shared_only_when_asked_and_can_be_deleted(self):
        from apps.organizations.models import TeamAnnouncement
        from apps.siteui.models import CommunityPost
        self.team.visibility = 'PUBLIC'
        self.team.save()
        self.assertEqual(self.api(self.owner, 'community/posts/', {'content': 'Practice at 9', 'share': False})[0], 200)
        self.assertEqual(CommunityPost.objects.count(), 0)
        self.api(self.owner, 'community/posts/', {'content': 'We won', 'share': True})
        self.assertEqual(CommunityPost.objects.count(), 1)
        self.team.visibility = 'PRIVATE'
        self.team.save()
        self.api(self.owner, 'community/posts/', {'content': 'Secret', 'share': True})
        self.assertEqual(CommunityPost.objects.count(), 1)
        post = TeamAnnouncement.objects.first()
        self.assertEqual(self.api(self.player, f'community/posts/{post.pk}/delete/')[0], 403)
        rival = self.make_team('Rivals', UserFactory(username='rival'))
        self.client.force_login(rival.created_by)
        self.assertEqual(self.client.post(f'/api/vnext/teams/{rival.slug}/community/posts/{post.pk}/delete/').status_code, 404)
        self.assertEqual(self.api(self.owner, f'community/posts/{post.pk}/delete/')[0], 200)
        self.assertFalse(TeamAnnouncement.objects.filter(pk=post.pk).exists())


class HqEditRightsTests(Base):
    def test_the_page_offers_only_what_the_server_allows(self):
        import re
        from html import unescape
        manager, coach = UserFactory(username='mgr'), UserFactory(username='coachy')
        TeamMembershipFactory(team=self.team, user=manager, role=MembershipRole.MANAGER)
        TeamMembershipFactory(team=self.team, user=coach, role=MembershipRole.COACH)
        TeamMembershipFactory(team=self.team, user=self.player, role=MembershipRole.PLAYER)

        def rights(user):
            self.client.force_login(user)
            html = self.client.get(f'/teams/{self.team.slug}/manage/', follow=True).content.decode()
            rows = [json.loads(unescape(x)) for x in re.findall(r'data-hq-member="([^"]+)"', html)]
            return {r['id']: r['edit'] for r in rows}
        ids = dict(TeamMembership.objects.filter(team=self.team).values_list('user__username', 'pk'))
        self.assertEqual(rights(self.owner), {ids['boss']: 'lineup', ids['mgr']: 'full', ids['coachy']: 'full', ids['newbie']: 'full'})
        self.assertEqual(rights(manager), {ids['mgr']: 'lineup', ids['coachy']: 'full', ids['newbie']: 'full'})
        self.assertEqual(rights(self.player), {ids['newbie']: 'self'})
