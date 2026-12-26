"""Two-step sign-in for staff, coin changes and bans from OwnLobby Control."""
import base64
import time

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse

from apps.staffconsole import twofactor
from apps.staffconsole.models import StaffTwoFactor


def _user(username, superuser=False):
    User = get_user_model()
    make = User.objects.create_superuser if superuser else User.objects.create_user
    return make(username=username, email=f"{username}@example.test", password="x")


def _moderator():
    user = _user("sec_mod")
    group, _ = Group.objects.get_or_create(name="Moderator")
    for codename, app in (("view_user", "accounts"), ("change_moderationsanction", "moderation"),
                          ("view_moderationsanction", "moderation")):
        group.permissions.add(Permission.objects.get(codename=codename, content_type__app_label=app))
    user.groups.add(group)
    user.refresh_from_db()
    return user


def _act(client, key, name, pk, **data):
    return client.post(reverse("control:section_action", args=[key, name]),
                       {"ids": pk, "next": f"/control/{key}/{pk}/", **data})


def test_codes_match_rfc_6238():
    secret = base64.b32encode(b"1234567890" * 2).decode()  # RFC 6238 appendix B test key
    assert twofactor.code_at(secret, 59 // 30) == "287082"
    assert twofactor.matching_step(secret, "287 082", now=59) == 1
    assert twofactor.matching_step(secret, "287082", after=1, now=59) is None  # a code works once


@pytest.mark.django_db
@override_settings(CONTROL_REQUIRE_2FA=True)
def test_staff_must_set_up_two_step_sign_in_then_enter_codes(client):
    cache.clear()
    root = _user("sec_root", superuser=True)
    client.force_login(root)
    resp = client.get(reverse("control:overview"))
    assert resp.status_code == 302 and resp["Location"].startswith(reverse("control:two_factor"))
    assert client.get(reverse("admin:index") + "?db=1").status_code == 302  # the Database waits for the code too

    page = client.get(reverse("control:two_factor"))
    assert b"<svg" in page.content  # QR drawn on the server
    record = StaffTwoFactor.objects.get(user=root)
    code = twofactor.code_at(record.secret, int(time.time() // 30))
    assert client.post(reverse("control:two_factor"), {"code": "000000"}).status_code == 200
    resp = client.post(reverse("control:two_factor"), {"code": code})
    assert b"recovery codes" in resp.content
    codes = resp.context["codes"]
    assert len(codes) == 8 and client.get(reverse("control:overview")).status_code == 200
    assert client.get(reverse("admin:index") + "?db=1").status_code == 200

    # New session: the same code is refused, a recovery code works once.
    client.logout(); client.force_login(root)
    assert client.post(reverse("control:two_factor"), {"code": code}).status_code == 200
    assert client.post(reverse("control:two_factor"), {"code": codes[0]}).status_code == 302
    client.logout(); client.force_login(root)
    assert client.post(reverse("control:two_factor"), {"code": codes[0]}).status_code == 200


@pytest.mark.django_db
@override_settings(CONTROL_REQUIRE_2FA=True)
def test_wrong_codes_are_limited():
    from django.test import Client
    cache.clear()
    client = Client()
    client.force_login(_user("sec_guess", superuser=True))
    for _ in range(5):
        client.post(reverse("control:two_factor"), {"code": "111111"})
    resp = client.post(reverse("control:two_factor"), {"code": "111111"})
    assert b"Too many tries" in resp.content


@pytest.mark.django_db
def test_super_admin_resets_someone_elses_two_step_sign_in(client):
    root = _user("sec_root2", superuser=True)
    mod = _moderator()
    StaffTwoFactor.objects.create(user=mod, secret=twofactor.new_secret())
    client.force_login(root)
    _act(client, "users", "2fa", mod.pk)
    assert not StaffTwoFactor.objects.filter(user=mod).exists()


@pytest.mark.django_db
def test_super_admin_changes_coins_and_cannot_overdraw(client):
    from apps.economy.models import DeltaCrownWallet
    root = _user("sec_bank", superuser=True)
    player = _user("sec_player")
    client.force_login(root)
    _act(client, "users", "coins", player.pk, value="100", reason="Prize for the cup")
    _act(client, "users", "coins", player.pk, value="-30", reason="Duplicate prize")
    _act(client, "users", "coins", player.pk, value="-500", reason="Too much")
    _act(client, "users", "coins", player.pk, value="0", reason="Nothing")
    wallet = DeltaCrownWallet.objects.get(profile__user=player)
    assert wallet.cached_balance == 70
    assert wallet.transactions.count() == 2
    page = client.get(reverse("control:section_detail", args=["users", player.pk]))
    assert b"Coin history" in page.content and b"70" in page.content

    # Moderators can suspend but never touch coins.
    client.force_login(_moderator())
    assert _act(client, "users", "coins", player.pk, value="5", reason="x").status_code == 404


@pytest.mark.django_db
def test_suspension_signs_the_player_out_and_refuses_sign_in_until_lifted(client):
    from django.test import Client
    from apps.moderation.models import ModerationSanction
    player = _user("sec_banned")
    victim = Client()
    victim.force_login(player)
    assert "_auth_user_id" in victim.session

    client.force_login(_moderator())
    _act(client, "users", "suspend", player.pk, value="", reason="")  # a reason is required
    assert not ModerationSanction.objects.exists()
    _act(client, "users", "suspend", player.pk, value="3", reason="Abuse in match chat")
    sanction = ModerationSanction.objects.get()
    assert sanction.type == "suspend" and sanction.ends_at

    victim.get("/")
    assert "_auth_user_id" not in victim.session  # the open session was ended
    victim.force_login(player)
    assert "_auth_user_id" not in victim.session  # and signing in again is refused
    page = client.get(reverse("control:section_detail", args=["users", player.pk]))
    assert b"Suspended until" in page.content

    _act(client, "sanctions", "revoke", sanction.pk, reason="Appeal accepted")
    victim.force_login(player)
    assert "_auth_user_id" in victim.session

    # Super admins are protected.
    _act(client, "users", "suspend", _user("sec_root3", superuser=True).pk, value="1", reason="x")
    assert ModerationSanction.objects.count() == 1


@pytest.mark.django_db
@override_settings(CONTROL_REQUIRE_2FA=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_staff_can_use_email_codes_instead_of_an_app(client):
    import re
    from django.core import mail
    cache.clear()
    root = _user("sec_mail", superuser=True)
    client.force_login(root)
    url = reverse("control:two_factor")
    page = client.get(url)
    assert b"Use email codes instead" in page.content

    client.post(url, {"send_email": "1"})
    assert len(mail.outbox) == 1 and mail.outbox[0].to == [root.email]
    client.post(url, {"send_email": "1"})
    assert len(mail.outbox) == 1  # one email a minute at most
    code = re.search(r"(\d{6})", mail.outbox[0].subject).group(1)
    resp = client.post(url, {"code": code})
    assert b"recovery codes" in resp.content
    record = StaffTwoFactor.objects.get(user=root)
    assert record.method == "email" and record.confirmed_at and not record.email_code
    assert client.get(reverse("control:overview")).status_code == 200

    # Next sign-in: the page offers the email first; the used code does not work twice.
    client.logout(); client.force_login(root)
    assert b"Email me a code" in client.get(url).content
    assert client.post(url, {"code": code}).status_code == 200
    StaffTwoFactor.objects.filter(pk=record.pk).update(email_code_expires=None)  # skip the resend wait
    client.post(url, {"send_email": "1"})
    code = re.search(r"(\d{6})", mail.outbox[-1].subject).group(1)
    assert client.post(url, {"code": code}).status_code == 302
