"""OLUX-24: an expired, cancelled or foreign team invitation must never grant membership."""
import threading
from datetime import timedelta

import pytest
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.organizations.choices import MembershipRole, MembershipStatus, TeamStatus
from apps.organizations.models import TeamInvite, TeamMembership
from apps.organizations.services.team_invite_service import TeamInviteService
from apps.organizations.tests.factories import GameFactory, TeamFactory, TeamMembershipFactory, UserFactory


def _team(game=None):
    owner = UserFactory()
    game = game or GameFactory()
    team = TeamFactory.create_independent(created_by=owner, game_id=game.id)
    TeamMembershipFactory(team=team, user=owner, role=MembershipRole.OWNER)
    return team, owner


def _invite(client, team, owner, player):
    """The real HQ invite: a TeamInvite plus an INVITED membership."""
    client.force_login(owner)
    response = client.post(
        reverse('organizations_api:team_manage_send_invite', kwargs={'slug': team.slug}),
        data={'username_or_email': player.username}, content_type='application/json',
    )
    assert response.status_code == 200, response.content
    client.logout()
    return (TeamInvite.objects.filter(team=team, invited_user=player).latest('created_at'),
            TeamMembership.objects.get(team=team, user=player))


def _expire(invite):
    TeamInvite.objects.filter(pk=invite.pk).update(expires_at=timezone.now() - timedelta(minutes=1))


def _accept(client, user, membership):
    client.force_login(user)
    return client.post(f'/api/vnext/teams/invites/membership/{membership.pk}/accept/')


def _listed(client, user):
    client.force_login(user)
    return client.get('/api/vnext/teams/invites/').json()['data']['membership_invites']


class InviteExpiryTests(TestCase):
    def setUp(self):
        self.team, self.owner = _team()
        self.player = UserFactory()
        self.invite, self.membership = _invite(self.client, self.team, self.owner, self.player)

    def _state(self):
        self.invite.refresh_from_db()
        status = TeamMembership.objects.filter(pk=self.membership.pk).values_list('status', flat=True).first()
        return status, self.invite.status

    def test_valid_invite_activates_once_and_closes_both_records(self):
        self.assertEqual(_accept(self.client, self.player, self.membership).status_code, 200)
        self.assertEqual(self._state(), (MembershipStatus.ACTIVE, 'ACCEPTED'))
        again = _accept(self.client, self.player, self.membership)
        self.assertEqual(again.json()['error_code'], 'INVITE_ALREADY_ACCEPTED')

    def test_expired_invite_is_refused_with_a_way_to_recover(self):
        _expire(self.invite)
        response = _accept(self.client, self.player, self.membership)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error_code'], 'INVITE_EXPIRED')
        self.assertIn('new invitation', response.json()['safe_message'])
        self.assertEqual(self._state(), (MembershipStatus.INVITED, 'EXPIRED'))  # the expiry is persisted
        # a second try after it has been marked EXPIRED is still refused
        self.assertEqual(_accept(self.client, self.player, self.membership).json()['error_code'], 'INVITE_EXPIRED')
        self.assertEqual([row['status'] for row in _listed(self.client, self.player)], ['EXPIRED'])
        self.assertFalse(TeamMembership.objects.filter(
            team=self.team, user=self.player, status=MembershipStatus.ACTIVE).exists())

    def test_sending_a_new_invite_recovers_an_expired_one(self):
        _expire(self.invite)
        _accept(self.client, self.player, self.membership)
        self.client.logout()
        _new_invite, membership = _invite(self.client, self.team, self.owner, self.player)
        self.assertEqual(_accept(self.client, self.player, membership).status_code, 200)

    def test_revoked_invite_cannot_activate_a_leftover_membership(self):
        TeamInvite.objects.filter(pk=self.invite.pk).update(status='CANCELLED')
        response = _accept(self.client, self.player, self.membership)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self._state()[0], MembershipStatus.INVITED)
        self.assertEqual(_listed(self.client, self.player), [])

    def test_only_the_invited_user_can_accept(self):
        response = _accept(self.client, UserFactory(), self.membership)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self._state()[0], MembershipStatus.INVITED)

    def test_invite_to_a_team_that_is_no_longer_active_is_refused(self):
        type(self.team).objects.filter(pk=self.team.pk).update(status=TeamStatus.DISBANDED)
        self.assertEqual(_accept(self.client, self.player, self.membership).status_code, 404)
        self.assertEqual(self._state()[0], MembershipStatus.INVITED)

    def test_decline_closes_both_records(self):
        self.client.force_login(self.player)
        self.client.post(f'/api/vnext/teams/invites/membership/{self.membership.pk}/decline/')
        self.assertEqual(self._state(), (MembershipStatus.INACTIVE, 'DECLINED'))

    def test_the_token_of_a_direct_invite_is_useless_to_anyone_else(self):
        stranger = UserFactory()
        type(stranger).objects.filter(pk=stranger.pk).update(email='')  # blank e-mail used to match the blank invited_email
        self.client.force_login(stranger)
        response = self.client.post(f'/api/vnext/teams/invites/email/{self.invite.token}/accept/')
        self.assertEqual(response.status_code, 403)
        self.assertFalse(TeamMembership.objects.filter(team=self.team, user=stranger).exists())


class EmailInviteTests(TestCase):
    def setUp(self):
        self.team, self.owner = _team()
        self.player = UserFactory(email='late@example.test')
        self.invite = TeamInvite.objects.create(
            team=self.team, invited_email='late@example.test', inviter=self.owner, role=MembershipRole.PLAYER)
        self.client.force_login(self.player)
        self.url = f'/api/vnext/teams/invites/email/{self.invite.token}/accept/'

    def test_expired_token_is_refused_and_marked(self):
        _expire(self.invite)
        self.assertEqual(self.client.post(self.url).json()['error_code'], 'INVITE_EXPIRED')
        self.invite.refresh_from_db()
        self.assertEqual(self.invite.status, 'EXPIRED')
        self.assertEqual(self.client.post(self.url).json()['error_code'], 'INVITE_EXPIRED')
        self.assertFalse(TeamMembership.objects.filter(team=self.team, user=self.player).exists())

    def test_valid_token_still_works(self):
        self.assertEqual(self.client.post(self.url).status_code, 200)
        self.assertTrue(TeamMembership.objects.filter(
            team=self.team, user=self.player, status=MembershipStatus.ACTIVE).exists())

    def test_a_suspended_member_cannot_reinstate_themselves_with_an_old_token(self):
        TeamMembershipFactory(team=self.team, user=self.player, status=MembershipStatus.SUSPENDED)
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.assertEqual(TeamMembership.objects.get(team=self.team, user=self.player).status,
                         MembershipStatus.SUSPENDED)


class InvitesWithoutAPairedRecordTests(TestCase):
    """Older invitations have only the INVITED membership. They stay usable; new ones are always paired."""

    def test_legacy_unpaired_invite_still_works(self):
        team, _owner = _team()
        player = UserFactory()
        membership = TeamMembershipFactory(team=team, user=player, status=MembershipStatus.INVITED)
        self.assertEqual(_accept(self.client, player, membership).status_code, 200)

    def test_invite_made_through_add_team_member_gets_an_expiry(self):
        from apps.organizations.services.team_service import TeamService

        team, owner = _team()
        player = UserFactory()
        TeamService.add_team_member(
            team_id=team.id, user_lookup=player.username, role=MembershipRole.PLAYER,
            added_by_user_id=owner.id, is_active=False)
        invite = TeamInvite.objects.get(team=team, invited_user=player)
        _expire(invite)
        membership = TeamMembership.objects.get(team=team, user=player)
        self.assertEqual(_accept(self.client, player, membership).json()['error_code'], 'INVITE_EXPIRED')


@pytest.mark.django_db(transaction=True)
def test_two_simultaneous_accepts_join_once():
    from apps.organizations.models import TeamMembershipEvent

    team, owner = _team()
    player = UserFactory()
    TeamInvite.objects.create(team=team, invited_user=player, inviter=owner, role=MembershipRole.PLAYER)
    membership = TeamMembershipFactory(team=team, user=player, status=MembershipStatus.INVITED)
    start, results = threading.Barrier(2), []

    def accept():
        try:
            start.wait(timeout=10)
            TeamInviteService.accept_membership_invite(membership.pk, player.pk)
            results.append('joined')
        except Exception as exc:  # noqa: BLE001 - the loser's error is the thing under test
            results.append(type(exc).__name__)
        finally:
            connection.close()

    threads = [threading.Thread(target=accept) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(results) == ['InviteAlreadyAcceptedError', 'joined']
    assert TeamMembershipEvent.objects.filter(team=team, user=player, event_type='JOINED').count() == 1
