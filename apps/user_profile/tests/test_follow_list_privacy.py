"""Followers/following lists: privacy is enforced and relationship flags are right."""
import pytest
from django.contrib.auth import get_user_model

from apps.user_profile.models import Follow, PrivacySettings, UserProfile

pytestmark = pytest.mark.django_db
User = get_user_model()


def _user(name):
    u = User.objects.create_user(username=name, email=f'{name}@example.com', password='pw')
    UserProfile.objects.get_or_create(user=u)
    return u


def test_private_account_lists_hidden_from_non_followers(client):
    owner, stranger = _user('fl_owner'), _user('fl_stranger')
    ps, _ = PrivacySettings.objects.get_or_create(user_profile=owner.profile)
    ps.is_private_account = True
    ps.save()
    client.force_login(stranger)
    assert client.get('/api/profile/fl_owner/followers/').status_code == 403
    client.force_login(owner)
    assert client.get('/api/profile/fl_owner/followers/').status_code == 200


def test_anonymous_gets_json_401_not_redirect(client):
    _user('fl_anon_target')
    r = client.get('/api/profile/fl_anon_target/followers/')
    assert r.status_code == 401 and r.json()['success'] is False


def test_mutual_and_follows_you_flags(client):
    owner, viewer, fan = _user('fl_o2'), _user('fl_v2'), _user('fl_fan')
    for a, b in [(viewer, owner), (fan, owner), (viewer, fan), (fan, viewer)]:
        Follow.objects.create(follower=a, following=b)
    client.force_login(viewer)
    users = {u['username']: u for u in client.get('/api/profile/fl_o2/followers/').json()['users']}
    assert users['fl_fan']['is_mutual'] is True and users['fl_fan']['is_following'] is True
    assert users['fl_v2']['is_self'] is True and users['fl_v2']['is_mutual'] is False
