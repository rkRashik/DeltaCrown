import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.staffconsole.models import DailyVisit

BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"


@pytest.mark.django_db
def test_overview_is_staff_only(client):
    url = reverse("staff:overview")
    assert client.get(url).status_code == 302

    User = get_user_model()
    player = User.objects.create_user(username="sc_player", email="sc_player@example.test", password="x")
    client.force_login(player)
    assert client.get(url).status_code == 302

    staff = User.objects.create_superuser(username="sc_staff", email="sc_staff@example.test", password="x")
    client.force_login(staff)
    resp = client.get(url)
    assert resp.status_code == 200
    assert b"Needs you" in resp.content and b"Real visitors" in resp.content


@pytest.mark.django_db
def test_hit_counts_each_browser_once_a_day_and_skips_bots(client):
    url = reverse("staff:hit")
    client.post(url, {"p": "/tournaments/"}, HTTP_USER_AGENT=BROWSER, REMOTE_ADDR="10.0.0.1")
    client.post(url, {"p": "/arena/"}, HTTP_USER_AGENT=BROWSER, REMOTE_ADDR="10.0.0.1")
    assert DailyVisit.objects.count() == 1
    assert DailyVisit.objects.get().landing == "/tournaments/"

    client.post(url, {"p": "/"}, HTTP_USER_AGENT="Googlebot/2.1 (+http://www.google.com/bot.html)", REMOTE_ADDR="10.0.0.2")
    client.post(url, {"p": "/"}, REMOTE_ADDR="10.0.0.3")  # no user agent
    assert DailyVisit.objects.count() == 1
    assert "10.0.0.1" not in DailyVisit.objects.get().visitor  # only a hash is stored


@pytest.mark.django_db
def test_guest_who_signs_in_is_marked_signed_in(client):
    url = reverse("staff:hit")
    client.post(url, {"p": "/"}, HTTP_USER_AGENT=BROWSER, REMOTE_ADDR="10.0.0.9")
    user = get_user_model().objects.create_user(username="sc_guest", email="sc_guest@example.test", password="x")
    client.force_login(user)
    client.post(url, {"p": "/"}, HTTP_USER_AGENT=BROWSER, REMOTE_ADDR="10.0.0.9")
    visit = DailyVisit.objects.get()
    assert visit.user_id == user.pk
