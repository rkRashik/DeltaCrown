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
    for text in (b"Needs you", b"Real visitors", b"Wallets and payouts", b"Super admin", b"?db=1"):
        assert text in resp.content


@pytest.mark.django_db
def test_menus_follow_the_role(client):
    client.force_login(_support_staff())
    resp = client.get(reverse("control:overview"))
    assert resp.status_code == 200
    assert b"Registrations" in resp.content
    for hidden in (b"Wallets and payouts", b"Payment checks", b"?db=1"):
        assert hidden not in resp.content
    # Every menu item is a Control page, never the raw Database.
    assert b'href="/admin/' not in resp.content.split(b"<main")[0]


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


@pytest.mark.django_db
def test_sections_follow_the_role_and_database_is_super_admin_only(client):
    client.force_login(_support_staff())
    assert client.get(reverse("control:section", args=["registrations"])).status_code == 200
    assert client.get(reverse("control:section", args=["payments"])).status_code == 404
    assert client.get(reverse("control:section", args=["nope"])).status_code == 404
    # Staff who are not super admins are sent back to Control from any Database page.
    for url in ("/admin/?db=1", "/admin/tournaments/registration/"):
        resp = client.get(url, follow=True)
        assert resp.redirect_chain and resp.redirect_chain[-1][0] == reverse("control:overview")


@pytest.mark.django_db
def test_section_action_runs_once_logs_and_checks_permission(client):
    from django.contrib.admin.models import LogEntry
    from apps.organizations.models import Organization

    ceo = _user("sc_ceo")
    org = Organization.objects.create(name="Sc Club", slug="sc-club", ceo=ceo)
    url = reverse("control:section_action", args=["organizations", "verify"])

    client.force_login(_support_staff())  # may not view organizations
    assert client.post(url, {"ids": [org.pk]}).status_code == 404

    client.force_login(_user("sc_root4", superuser=True))
    resp = client.post(url, {"ids": [org.pk], "next": "https://evil.example/"})
    assert resp.status_code == 302 and resp["Location"] == reverse("control:section", args=["organizations"])
    org.refresh_from_db()
    assert org.is_verified
    assert LogEntry.objects.filter(object_id=str(org.pk), change_message__contains="Control: Verify organization").exists()
    # Already verified: the action is no longer offered and does nothing.
    detail = client.get(reverse("control:section_detail", args=["organizations", org.pk]))
    assert b"Verify organization" not in detail.content
    assert f"/admin/organizations/organization/{org.pk}/change/".encode() in detail.content  # super admins can jump to the Database


@pytest.mark.django_db
def test_reject_needs_a_reason(client):
    from apps.user_profile.models import GameProfile
    from apps.games.models import Game

    player = _user("sc_gamer")
    game = Game.objects.create(name="Sc Game", slug="sc-game", display_name="Sc Game", short_code="SCG", is_active=True)
    passport = GameProfile.objects.create(user=player, game=game, ign="abc#1", in_game_name="abc")
    client.force_login(_user("sc_root5", superuser=True))
    url = reverse("control:section_action", args=["passports", "flag"])

    client.post(url, {"ids": [passport.pk]})
    passport.refresh_from_db()
    assert passport.verification_status != "FLAGGED"

    client.post(url, {"ids": [passport.pk], "reason": "Same ID as another account"})
    passport.refresh_from_db()
    assert passport.verification_status == "FLAGGED" and passport.verified_by.username == "sc_root5"


@pytest.mark.django_db
def test_turn_off_account_signs_out_and_never_touches_super_admins(client):
    root = _user("sc_root6", superuser=True)
    other_root = _user("sc_root7", superuser=True)
    player = _user("sc_target")
    player_client = type(client)()
    player_client.force_login(player)
    assert player_client.get(reverse("user_profile:settings")).status_code == 200

    client.force_login(root)
    off = reverse("control:section_action", args=["users", "off"])
    client.post(off, {"ids": [player.pk, other_root.pk, root.pk], "reason": "Cheating"})
    player.refresh_from_db(); other_root.refresh_from_db(); root.refresh_from_db()
    assert not player.is_active
    assert other_root.is_active and root.is_active
    # The player's open session no longer works.
    assert player_client.get(reverse("user_profile:settings")).status_code == 302

    client.post(reverse("control:section_action", args=["users", "on"]), {"ids": [player.pk]})
    player.refresh_from_db()
    assert player.is_active


@pytest.mark.django_db
def test_super_admin_switch_shows_only_for_super_admins(client):
    client.force_login(_user("sc_root8", superuser=True))
    assert b"Super admin (Database)" in client.get(reverse("control:overview")).content
    client.force_login(_support_staff())
    page = client.get(reverse("control:overview")).content
    assert b"Super admin" not in page and b"?db=1" not in page


@pytest.mark.django_db
def test_super_admin_gives_and_removes_a_role(client):
    from apps.accounts.roles import ensure_staff_roles

    person = _user("sc_helper")
    client.force_login(_user("sc_root9", superuser=True))
    resp = client.post(reverse("control:staff"), {"username": "sc_helper", "role": "Support"})
    assert resp.status_code == 302
    person.refresh_from_db()
    assert person.is_staff and person.has_perm("tournaments.change_payment")
    assert not person.has_perm("accounts.change_user")  # Support may look accounts up but not turn them off

    helper = type(client)()
    helper.force_login(person)
    menu = helper.get(reverse("control:overview")).content
    assert b"Payment checks" in menu and b"Sanctions" not in menu and b"Staff and roles" not in menu
    assert helper.get(reverse("control:staff")).status_code == 404  # only super admins manage roles

    client.post(reverse("control:staff"), {"username": "sc_helper", "role": "Support", "do": "remove"})
    person.refresh_from_db()
    assert not person.is_staff
    assert ensure_staff_roles()["Moderator"].permissions.filter(codename="change_abusereport").exists()


@pytest.mark.django_db
def test_edit_saves_only_allowed_fields_and_logs_it(client):
    from django.contrib.admin.models import LogEntry
    from apps.organizations.models import Organization

    org = Organization.objects.create(name="Edit Club", slug="edit-club", ceo=_user("sc_ceo2"))
    client.force_login(_user("sc_root10", superuser=True))
    url = reverse("control:section_edit", args=["organizations", org.pk])
    assert client.get(url).status_code == 200
    resp = client.post(url, {"name": "Edit Club FC", "website": "https://club.example", "twitter": "", "description": "", "is_verified": "on"})
    assert resp.status_code == 302
    org.refresh_from_db()
    assert org.name == "Edit Club FC" and not org.is_verified  # not an editable field here
    assert LogEntry.objects.filter(object_id=str(org.pk), change_message__startswith="Control: changed").exists()
    activity = client.get(reverse("control:section", args=["activity"]))
    assert b"Edit Club FC" in activity.content

    client.force_login(_support_staff())  # no change permission on organizations
    assert client.get(url).status_code == 404


@pytest.mark.django_db
def test_search_only_covers_sections_you_may_open(client):
    from apps.organizations.models import Organization

    Organization.objects.create(name="Findme Org", slug="findme-org", ceo=_user("findme_ceo"))
    client.force_login(_user("sc_root11", superuser=True))
    page = client.get(reverse("control:search"), {"q": "findme"}).content
    assert b"Findme Org" in page and b"findme_ceo" in page

    client.force_login(_support_staff())  # may view registrations only
    page = client.get(reverse("control:search"), {"q": "findme"}).content
    assert b"Findme Org" not in page and b"findme_ceo" not in page
