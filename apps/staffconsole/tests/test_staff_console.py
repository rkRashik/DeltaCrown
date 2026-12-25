import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.urls import reverse

from apps.staffconsole.models import DailyVisit

BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"


def _user(username, superuser=False):
    User = get_user_model()
    make = User.objects.create_superuser if superuser else User.objects.create_user
    return make(username=username, email=f"{username}@example.test", password="x")


def _support_staff():
    """A Support Staff member who may view registrations but nothing about money."""
    user = _user("sc_support")
    group, _ = Group.objects.get_or_create(name="Support Staff")
    group.permissions.add(Permission.objects.get(codename="view_registration", content_type__app_label="tournaments"))
    user.groups.add(group)  # the accounts signal turns on is_staff for staff groups
    user.refresh_from_db()
    assert user.is_staff
    return user


@pytest.mark.django_db
def test_control_signed_out_goes_to_site_login_and_non_staff_get_404(client):
    url = reverse("control:overview")
    resp = client.get(url)
    assert resp.status_code == 302 and resp["Location"].startswith(reverse("account:login"))

    client.force_login(_user("sc_player"))
    assert client.get(url).status_code == 404
    assert client.get("/admin/").status_code == 404


@pytest.mark.django_db
def test_superuser_sees_everything_and_the_database(client):
    client.force_login(_user("sc_root", superuser=True))
    resp = client.get(reverse("control:overview"))
    assert resp.status_code == 200
    for text in (b"Needs you", b"Real visitors", b"Withdrawals", b"Super admin", b"?db=1"):
        assert text in resp.content


@pytest.mark.django_db
def test_menus_follow_the_role(client):
    client.force_login(_support_staff())
    resp = client.get(reverse("control:overview"))
    assert resp.status_code == 200
    assert b"Registrations" in resp.content
    assert b"Withdrawals" not in resp.content and b"Payment checks" not in resp.content


@pytest.mark.django_db
def test_admin_door_and_login(client):
    resp = client.get("/admin/login/?next=/admin/accounts/user/")
    assert resp.status_code == 302
    assert resp["Location"].startswith(reverse("account:login")) and "next=" in resp["Location"]

    client.force_login(_user("sc_root2", superuser=True))
    resp = client.get("/admin/")
    assert resp.status_code == 302 and resp["Location"] == reverse("control:overview")
    assert client.get("/admin/?db=1").status_code == 200  # Database home


@pytest.mark.django_db
def test_staff_session_ends_within_12_hours(client):
    client.force_login(_user("sc_root3", superuser=True))  # force_login sends user_logged_in too
    assert client.session.get_expiry_age() <= 12 * 60 * 60


@pytest.mark.django_db
def test_hit_counts_each_browser_once_a_day_and_skips_bots(client):
    url = reverse("control:hit")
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
    url = reverse("control:hit")
    client.post(url, {"p": "/"}, HTTP_USER_AGENT=BROWSER, REMOTE_ADDR="10.0.0.9")
    user = _user("sc_guest")
    client.force_login(user)
    client.post(url, {"p": "/"}, HTTP_USER_AGENT=BROWSER, REMOTE_ADDR="10.0.0.9")
    assert DailyVisit.objects.get().user_id == user.pk
