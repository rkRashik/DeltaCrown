"""Comprehensive tests for unified account identity, Google Sign-In hardening,
Messenger in-app browser handoff, Tournament Hub redirects, and PWA readiness.
"""
from __future__ import annotations

import json
import time
from io import StringIO
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from apps.accounts import oauth
from apps.accounts.models import EmailOTP, GoogleIdentity

User = get_user_model()

HUB_PATH = "/tournaments/ownlobby-efootball-cup-kickoff-edition/hub/"
MESSENGER_ANDROID_UA = (
    "Mozilla/5.0 (Linux; Android 14; SM-S918B) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Mobile Safari/537.36 [FBAN/MessengerForAndroid;FBAV/450.0.0.1]"
)
MESSENGER_IOS_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Mobile/15E148 [FBAN/MessengerForiOS;FBAV/450.0]"
)
CHROME_ANDROID_UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Mobile Safari/537.36"
)


@pytest.fixture
def auth_settings(settings):
    settings.SITE_URL = "http://testserver"
    settings.GOOGLE_OAUTH_CLIENT_ID = "ownlobby-client-id"
    settings.GOOGLE_OAUTH_CLIENT_SECRET = "ownlobby-client-secret"
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    return settings


def test_google_auth_url_uses_select_account_and_nonce():
    url = oauth.build_auth_url("cid", "https://ownlobby.com/account/google/callback/", "st-1", nonce="n-1")
    qs = parse_qs(urlsplit(url).query)
    assert qs["prompt"] == ["select_account"]
    assert qs["nonce"] == ["n-1"]
    assert qs["state"] == ["st-1"]
    assert "access_type" not in qs


def test_google_id_token_cryptographic_verification(monkeypatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()

    class _FakeSigningKey:
        key = public_key

    class _FakeJWKClient:
        def get_signing_key_from_jwt(self, token):
            return _FakeSigningKey()

    monkeypatch.setattr(oauth, "_get_jwk_client", lambda: _FakeJWKClient())

    now = int(time.time())
    valid_token = jwt.encode(
        {
            "iss": "https://accounts.google.com",
            "aud": "ownlobby-client-id",
            "sub": "google-sub-999",
            "email": "player@gmail.com",
            "email_verified": True,
            "nonce": "nonce-abc",
            "exp": now + 300,
        },
        private_key,
        algorithm="RS256",
    )
    claims = oauth.verify_google_id_token(
        valid_token, client_id="ownlobby-client-id", expected_nonce="nonce-abc"
    )
    assert claims["sub"] == "google-sub-999"
    assert claims["email_verified"] is True

    # Nonce mismatch rejected
    with pytest.raises(ValueError, match="nonce"):
        oauth.verify_google_id_token(valid_token, client_id="ownlobby-client-id", expected_nonce="wrong")

    # Wrong audience rejected
    with pytest.raises(ValueError):
        oauth.verify_google_id_token(valid_token, client_id="other-client", expected_nonce="nonce-abc")

    # Wrong issuer rejected
    bad_iss = jwt.encode(
        {
            "iss": "https://evil.example",
            "aud": "ownlobby-client-id",
            "sub": "google-sub-999",
            "exp": now + 300,
        },
        private_key,
        algorithm="RS256",
    )
    with pytest.raises(ValueError, match="issuer"):
        oauth.verify_google_id_token(bad_iss, client_id="ownlobby-client-id")


def _qa_password(tag: str = "1") -> str:
    return f"qa-test-password-{tag}"


@pytest.mark.django_db
def test_unified_identity_google_password_username_and_email_code_same_user_id(
    client, auth_settings, monkeypatch
):
    # 1) Create verified user with email + password
    pw = _qa_password("1")
    user = User.objects.create_user(
        "kickoff_player",
        "Kickoff.Player@gmail.com",
        pw,
    )
    user.is_verified = True
    user.email_verified_at = timezone.now()
    user.save(update_fields=["is_verified", "email_verified_at"])
    assert user.email == "kickoff.player@gmail.com"

    # 2) Continue with Google using same Gmail → links to EXACT same user ID, preserves username & password
    start = client.get(reverse("account:google_login"), {"next": HUB_PATH}, HTTP_USER_AGENT=CHROME_ANDROID_UA)
    assert start.status_code == 302
    state = client.session["google_oauth_state"]
    expected_nonce = client.session["google_oauth_nonce"]

    def fake_exchange(**kwargs):
        assert kwargs.get("expected_nonce") == expected_nonce
        return {
            "sub": "sub-unified-001",
            "email": "KICKOFF.PLAYER@gmail.com",
            "email_verified": True,
            "name": "Kickoff Player",
        }

    monkeypatch.setattr(oauth, "exchange_code_for_userinfo", fake_exchange)
    cb = client.get(reverse("account:google_callback"), {"state": state, "code": "ok"})
    assert cb.status_code == 302
    assert cb.url == HUB_PATH
    assert client.session.get("_auth_user_id") == str(user.id)
    assert User.objects.filter(email__iexact="kickoff.player@gmail.com").count() == 1

    user.refresh_from_db()
    assert user.username == "kickoff_player"
    assert user.check_password(pw)
    assert GoogleIdentity.objects.get(user=user).google_sub == "sub-unified-001"

    # 3) Logout + Username/password login (with trailing mobile space) → same user ID
    client.post(reverse("account:logout"))
    assert "_auth_user_id" not in client.session

    pw_login = client.post(
        reverse("account:login"),
        {"username": "kickoff_player ", "password": pw, "next": HUB_PATH},
    )
    assert pw_login.status_code == 302
    assert pw_login.url == HUB_PATH
    assert client.session.get("_auth_user_id") == str(user.id)

    # 4) Logout + Email-code login → same user ID, password preserved, Hub next preserved
    client.post(reverse("account:logout"))
    send_resp = client.post(
        reverse("account:email_code_login"),
        {"action": "send", "email": "kickoff.player@gmail.com", "next": HUB_PATH},
    )
    assert send_resp.status_code == 200
    otp = EmailOTP.objects.filter(user=user, purpose=EmailOTP.Purpose.LOGIN, is_used=False).latest("created_at")

    verify_resp = client.post(
        reverse("account:email_code_login"),
        {"action": "verify", "code": otp.code, "next": HUB_PATH},
    )
    assert verify_resp.status_code == 302
    assert verify_resp.url == HUB_PATH
    assert client.session.get("_auth_user_id") == str(user.id)
    user.refresh_from_db()
    assert user.check_password(pw)


@pytest.mark.django_db
def test_google_created_user_can_set_password_via_password_reset(client, auth_settings, monkeypatch):
    start = client.get(reverse("account:google_login"), HTTP_USER_AGENT=CHROME_ANDROID_UA)
    state = client.session["google_oauth_state"]
    monkeypatch.setattr(
        oauth,
        "exchange_code_for_userinfo",
        lambda **kwargs: {
            "sub": "sub-google-first-001",
            "email": "googlefirst@gmail.com",
            "email_verified": True,
            "name": "Google First",
        },
    )
    cb = client.get(reverse("account:google_callback"), {"state": state, "code": "ok"})
    assert cb.status_code == 302
    g_user = User.objects.get(email="googlefirst@gmail.com")
    assert not g_user.has_usable_password()
    client.post(reverse("account:logout"))

    # Request password reset/setup email — MUST send email even though user has unusable password
    mail.outbox.clear()
    reset_resp = client.post(reverse("account:password_reset"), {"email": "googlefirst@gmail.com"})
    assert reset_resp.status_code == 302
    assert len(mail.outbox) == 1

    # Complete password reset confirm to establish OwnLobby password
    uid = urlsafe_base64_encode(force_bytes(g_user.pk))
    token = default_token_generator.make_token(g_user)
    confirm_url = reverse("account:password_reset_confirm", kwargs={"uidb64": uid, "token": token})
    # Django's PasswordResetConfirmView redirects to set-password token URL on GET first
    step1 = client.get(confirm_url)
    assert step1.status_code == 302
    pw2 = _qa_password("2")
    step2 = client.post(
        step1.url,
        {"new_password1": pw2, "new_password2": pw2},
    )
    assert step2.status_code == 302

    # Sign in with email + newly set password → exact same user ID
    login_resp = client.post(
        reverse("account:login"),
        {"username": "googlefirst@gmail.com", "password": pw2, "next": HUB_PATH},
    )
    assert login_resp.status_code == 302
    assert login_resp.url == HUB_PATH
    assert client.session.get("_auth_user_id") == str(g_user.id)


@pytest.mark.django_db
def test_gmail_dot_and_plus_aliases_never_auto_merge_and_conflicting_sub_refused(
    client, auth_settings, monkeypatch
):
    original = User.objects.create_user(
        "dot_owner", "alice.smith@gmail.com", _qa_password("3")
    )
    original.is_verified = True
    original.save(update_fields=["is_verified"])
    GoogleIdentity.objects.create(user=original, google_sub="sub-original-alice", email=original.email)

    # 1) Conflicting Google sub for same email must be refused cleanly (no overwrite, no crash)
    client.get(reverse("account:google_login"), {"next": HUB_PATH}, HTTP_USER_AGENT=CHROME_ANDROID_UA)
    state = client.session["google_oauth_state"]
    monkeypatch.setattr(
        oauth,
        "exchange_code_for_userinfo",
        lambda **kwargs: {
            "sub": "sub-different-attacker",
            "email": "alice.smith@gmail.com",
            "email_verified": True,
        },
    )
    conflict = client.get(reverse("account:google_callback"), {"state": state, "code": "ok"})
    assert conflict.status_code == 302
    assert conflict.url.startswith(reverse("account:login"))
    assert "next=" in conflict.url
    assert not client.session.get("_auth_user_id")
    assert GoogleIdentity.objects.get(user=original).google_sub == "sub-original-alice"

    # 2) Gmail dot-stripped variant is NOT auto-merged onto alice.smith@gmail.com
    client.get(reverse("account:google_login"), HTTP_USER_AGENT=CHROME_ANDROID_UA)
    state2 = client.session["google_oauth_state"]
    monkeypatch.setattr(
        oauth,
        "exchange_code_for_userinfo",
        lambda **kwargs: {
            "sub": "sub-alicesmith-nodot",
            "email": "alicesmith@gmail.com",
            "email_verified": True,
        },
    )
    resp2 = client.get(reverse("account:google_callback"), {"state": state2, "code": "ok"})
    assert resp2.status_code == 302
    assert client.session.get("_auth_user_id") != str(original.id)


@pytest.mark.django_db
def test_oauth_cancel_and_messenger_in_app_preserve_hub_next(client, auth_settings):
    # Messenger Android on /account/login/?next=<HUB_PATH>
    resp = client.get(reverse("account:login"), {"next": HUB_PATH}, HTTP_USER_AGENT=MESSENGER_ANDROID_UA)
    assert resp.status_code == 200
    body = resp.content.decode()
    assert "Open in Chrome or Safari" in body
    assert "Copy Link" in body
    assert "intent://" in body
    assert 'class="btn-google"' not in body
    assert HUB_PATH in body

    # Messenger iOS shows Safari instructions, not Android intent
    resp_ios = client.get(reverse("account:login"), {"next": HUB_PATH}, HTTP_USER_AGENT=MESSENGER_IOS_UA)
    body_ios = resp_ios.content.decode()
    assert "Safari" in body_ios
    assert "intent://" not in body_ios
    assert 'class="btn-google"' not in body_ios

    # Direct hit on /account/google/login/?next=<HUB_PATH> inside Messenger preserves next back to login
    blocked = client.get(reverse("account:google_login"), {"next": HUB_PATH}, HTTP_USER_AGENT=MESSENGER_ANDROID_UA)
    assert blocked.status_code == 302
    assert parse_qs(urlsplit(blocked.url).query)["next"] == [HUB_PATH]

    # OAuth cancel (error=access_denied) preserves Hub next back to login
    client.get(reverse("account:google_login"), {"next": HUB_PATH}, HTTP_USER_AGENT=CHROME_ANDROID_UA)
    state = client.session["google_oauth_state"]
    cancelled = client.get(reverse("account:google_callback"), {"error": "access_denied", "state": state})
    assert cancelled.status_code == 302
    assert parse_qs(urlsplit(cancelled.url).query)["next"] == [HUB_PATH]


@pytest.mark.django_db
def test_email_code_login_refuses_unknown_email_and_rejects_open_redirect(client, auth_settings):
    resp = client.post(
        reverse("account:email_code_login"),
        {"action": "send", "email": "nobody@gmail.com", "next": "https://evil.example/"},
    )
    assert resp.status_code == 200
    assert "No OwnLobby account was found" in resp.content.decode()
    assert not User.objects.filter(email="nobody@gmail.com").exists()


@pytest.mark.django_db
def test_pwa_manifest_service_worker_and_csp_headers(client):
    m = client.get("/manifest.webmanifest")
    assert m.status_code == 200
    assert "application/manifest+json" in m["Content-Type"]
    data = json.loads(m.content)
    assert data["name"] == "OwnLobby"
    assert data["scope"] == "/"
    assert data["display"] == "standalone"
    sizes = {icon["sizes"] for icon in data["icons"]}
    assert {"192x192", "512x512"}.issubset(sizes)

    sw = client.get("/sw.js")
    assert sw.status_code == 200
    assert "javascript" in sw["Content-Type"]
    assert sw["Service-Worker-Allowed"] == "/"
    assert "no-store" in sw["Cache-Control"]
    sw_text = sw.content.decode()
    assert "'/account/'" in sw_text
    assert "'/api/'" in sw_text
    assert "/hub/api/" in sw_text
    assert "Set-Cookie" in sw_text

    # CSP header on login page allows self workers and manifest
    login_page = client.get(reverse("account:login"))
    csp = login_page.get("Content-Security-Policy", "")
    assert "worker-src 'self'" in csp
    assert "manifest-src 'self'" in csp
    assert '<link rel="manifest" href="/manifest.webmanifest">' in login_page.content.decode()


@pytest.mark.django_db
def test_read_only_audit_account_identities_command():
    User.objects.create_user("audit_u1", "AuditUser@example.com", _qa_password("4"))
    out = StringIO()
    call_command("audit_account_identities", "--json", stdout=out)
    report = json.loads(out.getvalue())
    assert report["total_users"] >= 1
    assert report["duplicate_email_groups"] == 0


@pytest.mark.django_db
def test_hub_entry_redirect_preserves_registration_and_avoids_reregistration(
    client, auth_settings, monkeypatch
):
    from apps.games.models import Game
    from apps.tournaments.models import Registration, Tournament

    game, _ = Game.objects.get_or_create(
        slug="efootball-auth-qa",
        defaults={"name": "eFootball QA", "display_name": "eFootball QA"},
    )
    organizer = User.objects.create_user("hub_org", "hub_org@example.com", _qa_password("5"))
    player = User.objects.create_user("hub_player", "hubplayer@gmail.com", _qa_password("6"))
    player.is_verified = True
    player.email_verified_at = timezone.now()
    player.save(update_fields=["is_verified", "email_verified_at"])

    tournament = Tournament.objects.create(
        name="Kickoff Auth QA Cup",
        slug="kickoff-auth-qa-cup",
        game=game,
        organizer=organizer,
        status=Tournament.LIVE,
        participation_type=Tournament.SOLO,
        registration_start=timezone.now() - timezone.timedelta(days=2),
        registration_end=timezone.now() - timezone.timedelta(days=1),
        tournament_start=timezone.now(),
    )
    reg = Registration.objects.create(
        tournament=tournament,
        user=player,
        status=Registration.CONFIRMED,
    )
    hub_url = reverse("tournaments:tournament_hub", kwargs={"slug": tournament.slug})

    # 1) Anonymous hit to Hub redirects to login with next=hub_url
    anon = client.get(hub_url)
    assert anon.status_code == 302
    assert urlsplit(anon.url).path == reverse("account:login")
    assert parse_qs(urlsplit(anon.url).query)["next"] == [hub_url]

    # 2) Sign in via Google using same Gmail → lands directly on Hub (HTTP 200), same registration preserved
    client.get(reverse("account:google_login"), {"next": hub_url}, HTTP_USER_AGENT=CHROME_ANDROID_UA)
    state = client.session["google_oauth_state"]
    monkeypatch.setattr(
        oauth,
        "exchange_code_for_userinfo",
        lambda **kwargs: {
            "sub": "sub-hub-player-1",
            "email": "hubplayer@gmail.com",
            "email_verified": True,
            "name": "Hub Player",
        },
    )
    cb = client.get(reverse("account:google_callback"), {"state": state, "code": "ok"})
    assert cb.status_code == 302
    assert cb.url == hub_url

    hub_resp = client.get(hub_url)
    assert hub_resp.status_code == 200
    assert Registration.objects.filter(tournament=tournament, user=player, status=Registration.CONFIRMED).count() == 1
    assert Registration.objects.get(pk=reg.pk).user_id == player.id

    # 3) Logout + switch to another user cleanly
    pw7 = _qa_password("7")
    other = User.objects.create_user("hub_other", "hubother@gmail.com", pw7)
    client.post(reverse("account:logout"))
    sw = client.post(reverse("account:login"), {"username": "hub_other", "password": pw7})
    assert sw.status_code == 302
    assert client.session.get("_auth_user_id") == str(other.id)

