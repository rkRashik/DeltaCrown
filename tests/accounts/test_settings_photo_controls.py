"""Phones hide the avatar overlay and the cover block, so the photo controls must not depend on them."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_settings_identity_has_phone_safe_photo_controls():
    user = get_user_model().objects.create_user(username="photo_u", email="photo_u@example.com", password=None)
    client = Client()
    client.force_login(user)
    html = client.get(reverse("user_profile:profile_settings")).content.decode()
    assert 'class="dc-cover-change hidden"' in html
    assert "document.querySelector('.group\\\\/avatar');" in html  # bound to the avatar block, not the hidden overlay
