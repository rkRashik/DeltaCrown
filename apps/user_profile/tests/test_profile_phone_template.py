"""Phones get the responsive public profile page; ?ui=mobile keeps the old phone page during the soak."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client

IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1'


@pytest.mark.django_db
def test_phone_gets_responsive_profile_unless_old_page_requested():
    user = get_user_model().objects.create_user(username='phone_tester', email='phone@example.com', password='x')
    c = Client(HTTP_USER_AGENT=IPHONE)
    names = lambda r: [t.name for t in r.templates if t.name and 'public_profile' in t.name]
    assert names(c.get(f'/@{user.username}/')) == ['user_profile/profile/public_profile.html']
    assert names(c.get(f'/@{user.username}/?ui=mobile')) == ['user_profile/profile/public_profile_mobile.html']
