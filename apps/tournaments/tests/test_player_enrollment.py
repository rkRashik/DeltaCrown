"""Admin "Add player": account, team and tournament in one transaction (CL-02)."""
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from apps.organizations.models import TeamMembership
from apps.tournaments.models import Registration, Tournament
from apps.tournaments.services import player_enrollment as pe
from apps.tournaments.tests.test_adapter_integration import create_game, create_team_with_roster, create_tournament
from apps.tournaments.tests.test_quick_join import _game, _tournament

User = get_user_model()


@pytest.fixture
def admin_user(db):
    return User.objects.create_superuser(username='boss', email='boss@example.com', password='x')


@pytest.fixture
def solo(admin_user):
    return _tournament(_game(slug='efootball-adm'), admin_user, slug='adm-cup')


def test_new_player_without_email_is_created_registered_and_confirmed(admin_user, solo):
    result = pe.enroll(admin_user, username='Rafi10', tournament=solo, game_id='ABCD-123-456-789', ign='Rafi')
    user = result['user']
    assert result['created'] and not user.has_usable_password() and not user.is_verified
    assert user.email.endswith('@' + pe.NO_EMAIL_DOMAIN)
    reg = result['registration']
    assert reg.status == Registration.CONFIRMED
    assert reg.registration_data['source'] == 'admin' and reg.registration_data['game_id'] == 'ABCD-123-456-789'


def test_existing_player_is_found_by_email_not_duplicated(admin_user, solo):
    existing = User.objects.create_user(username='known', email='known@example.com', password='pw')
    result = pe.enroll(admin_user, username='whatever', email='KNOWN@example.com', tournament=solo, confirm=False)
    assert result['user'] == existing and not result['created']
    assert result['registration'].status == Registration.PENDING
    again = pe.enroll(admin_user, email='known@example.com', tournament=solo)
    assert again['already_registered'] and Registration.objects.filter(user=existing).count() == 1


def test_username_owned_by_other_email_is_refused(admin_user):
    User.objects.create_user(username='taken', email='a@example.com', password='x')
    with pytest.raises(pe.EnrollError):
        pe.enroll(admin_user, username='taken', email='b@example.com')
    assert not User.objects.filter(email='b@example.com').exists()


def test_failure_rolls_back_the_new_account(admin_user, solo):
    solo.status = Tournament.REGISTRATION_CLOSED
    solo.save(update_fields=['status'])
    with pytest.raises(pe.EnrollError):
        pe.enroll(admin_user, username='ghost', tournament=solo)
    assert not User.objects.filter(username='ghost').exists()


def test_player_joins_team_and_team_is_registered_with_lineup(admin_user):
    game = create_game(slug='duo-adm', min_team_size=2, max_team_size=2)
    tournament = create_tournament(game, slug='duo-adm-cup')
    owner = User.objects.create_user(username='cap', email='cap@example.com')
    team = create_team_with_roster(game, owner, active_players=1, slug='duo-adm-team')
    result = pe.enroll(admin_user, username='mate', email='mate@example.com', team=team, tournament=tournament)
    assert result['joined_team']
    assert TeamMembership.objects.filter(team=team, user=result['user'], status='ACTIVE').exists()
    reg = result['registration']
    assert reg.team_id == team.id
    assert reg.status == Registration.CONFIRMED
    assert {e['username'] for e in reg.lineup_snapshot} == {'cap', 'mate'}


def test_team_tournament_needs_a_team(admin_user):
    tournament = create_tournament(create_game(slug='t-adm'), slug='t-adm-cup')
    with pytest.raises(pe.EnrollError, match='team tournament'):
        pe.enroll(admin_user, username='solo_guy', tournament=tournament)


def test_admin_page_requires_admin_and_adds_player(admin_user, solo):
    url = reverse('control:add_player')
    plain = User.objects.create_user(username='plain', email='plain@example.com', password='x')
    client = Client()
    client.force_login(plain)
    assert client.get(url).status_code == 404  # Control hides itself from people who are not staff
    client.force_login(admin_user)
    assert client.get(url).status_code == 200
    name = f'newbie{uuid.uuid4().hex[:8]}'  # unique, so rows left by an aborted earlier run cannot turn "new" into "existing"
    resp = client.post(url, {'username': name, 'tournament': solo.pk, 'confirm': 'on'})
    assert resp.status_code == 302
    page = client.get(resp['Location']).content.decode()
    assert name in page and 'new account created' in page
    assert Registration.objects.get(tournament=solo, user__username=name).status == Registration.CONFIRMED
