"""Legal identity and KYC state are server-owned once verified. Synthetic accounts only."""
from datetime import date
from io import BytesIO

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image
from rest_framework.test import APIClient

from apps.user_profile.models import UserProfile
from apps.user_profile.models_main import KYCSubmission

pytestmark = pytest.mark.django_db

LOCKED = {"real_full_name": "Synthetic Legal", "date_of_birth": date(2000, 1, 2), "nationality": "BD"}
FORGED = {"real_full_name": "Someone Else", "date_of_birth": "1980-05-05", "nationality": "US"}


def make(status="verified"):
    user = get_user_model().objects.create_user(username="kyclock", email="kyclock@example.test")
    UserProfile.objects.filter(user=user).update(kyc_status=status, **LOCKED)
    return user


MOBILE = {f: FORGED[f] for f in ("real_full_name", "date_of_birth")}


def assert_locked(user):
    profile = UserProfile.objects.get(user=user)
    assert {f: getattr(profile, f) for f in LOCKED} == LOCKED
    assert profile.kyc_status == "verified"


def test_mobile_patch(client):
    user = make()
    api = APIClient()
    api.force_authenticate(user)
    url = reverse("mobile_api_v1:profile:profile")
    response = api.patch(url, MOBILE, format="json")
    assert response.status_code == 400 and "Locked after KYC" in response.content.decode()
    assert api.patch(url, {"city": "Dhaka", "real_full_name": "Synthetic Legal"}, format="json").status_code == 200
    assert_locked(user)


def test_legacy_edit_form(client):
    user = make()
    client.force_login(user)
    client.post(reverse("user_profile:edit"), {**FORGED, "display_name": "Edited", "kyc_status": "unverified",
                "region": "BD", "preferred_language": "en", "timezone_pref": "Asia/Dhaka", "time_format": "12h",
                "theme_preference": "dark"})
    assert_locked(user)


@pytest.mark.parametrize("tab", ["identity", "connections", "platform"])
def test_settings_tabs(client, tab):
    user = make()
    client.force_login(user)
    client.post(reverse("user_profile:settings"), {**FORGED, "settings_tab": tab, "display_name": "Edited",
                "preferred_language": "en", "timezone_pref": "Asia/Dhaka", "time_format": "12h"})
    assert_locked(user)


def test_basic_info(client):
    user = make()
    client.force_login(user)
    response = client.post(reverse("user_profile:update_basic_info"), {**FORGED, "display_name": "Edited"},
                           content_type="application/json")
    assert response.status_code == 200, response.content
    assert_locked(user)
    assert UserProfile.objects.get(user=user).display_name == "Edited"


def _doc(name="front.png"):
    data = BytesIO()
    Image.new("RGB", (8, 8)).save(data, "PNG")
    return SimpleUploadedFile(name, data.getvalue(), content_type="image/png")


def test_verified_account_cannot_reopen_kyc(client):
    user = make()
    rejected = KYCSubmission.objects.create(user_profile=user.profile, document_type="national_id",
                                            document_front=_doc(), status="rejected")
    client.force_login(user)
    for url in (reverse("user_profile:kyc_upload"), reverse("user_profile:kyc_resubmit", args=[rejected.id])):
        response = client.post(url, {"document_type": "national_id", "document_front": _doc()})
        assert response.status_code == 400
    assert_locked(user)


def test_unverified_account_can_still_edit_and_submit(client):
    user = make(status="unverified")
    api = APIClient()
    api.force_authenticate(user)
    assert api.patch(reverse("mobile_api_v1:profile:profile"), MOBILE, format="json").status_code == 200
    client.force_login(user)
    response = client.post(reverse("user_profile:kyc_upload"), {"document_type": "national_id", "document_front": _doc()})
    assert response.status_code == 200, response.content
