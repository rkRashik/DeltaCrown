"""Dedicated Hub entry and browser-bound Google transaction regressions."""
import json
from datetime import timedelta
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts import google_transactions, oauth
from apps.accounts.models import GoogleIdentity

HUB_PATH = "/tournaments/ownlobby-efootball-cup-kickoff-edition/hub/"
pytestmark = pytest.mark.django_db

@pytest.fixture
def exchange(settings, monkeypatch):
    settings.SITE_URL = "http://testserver"
    settings.GOOGLE_OAUTH_CLIENT_ID = "local-qa-client"
    settings.GOOGLE_OAUTH_CLIENT_SECRET = "local-qa-secret"
    mock = Mock(return_value={
        "sub": "hub-transaction-qa", "email": "hub-transaction-qa@gmail.com",
        "email_verified": True,
    })
    monkeypatch.setattr(oauth, "exchange_code_for_userinfo", mock)
    return mock


def start(client, target=HUB_PATH):
    result = client.get(reverse("account:google_login"), {"next": target})
    assert result.status_code == 302
    query = parse_qs(urlsplit(result.url).query)
    return query["state"][0], query["nonce"][0]


def callback(client, state, **kwargs):
    return client.get(reverse("account:google_callback"), {"state": state, "code": "qa-code", **kwargs})


def test_multiple_attempts_do_not_overwrite_first(client, exchange):
    first, first_nonce = start(client)
    second, second_nonce = start(client, "/tournaments/")
    assert first != second and first_nonce != second_nonce
    assert callback(client, first).url == HUB_PATH
    assert exchange.call_args.kwargs["expected_nonce"] == first_nonce
    assert callback(client, second).url == "/tournaments/"
    assert exchange.call_args.kwargs["expected_nonce"] == second_nonce
    assert get_user_model().objects.filter(email="hub-transaction-qa@gmail.com").count() == 1


def test_session_rotation_same_browser_keeps_transaction(client, exchange, settings):
    state, nonce = start(client)
    client.cookies.pop(settings.SESSION_COOKIE_NAME, None)
    assert callback(client, state).url == HUB_PATH
    assert exchange.call_args.kwargs["expected_nonce"] == nonce
    assert client.session.get("_auth_user_id")


def test_foreign_browser_and_replayed_cookie_cannot_authenticate(client, exchange):
    state, _ = start(client)
    token_name = google_transactions.cookie_name(state)
    token = client.cookies[token_name].value
    foreign = Client()
    invalid = callback(foreign, state)
    assert reverse("account:login") in invalid.url and "next=" in invalid.url
    exchange.assert_not_called()
    assert callback(client, state).url == HUB_PATH
    exchange.assert_called_once()
    assert callback(client, state).url == HUB_PATH  # navigation only for already signed-in browser
    exchange.assert_called_once()
    foreign.cookies[token_name] = token
    callback(foreign, state)
    exchange.assert_called_once()
    assert not foreign.session.get("_auth_user_id")


def test_expired_transaction_refused(client, exchange):
    state, _ = start(client)
    Session.objects.filter(session_key__startswith="oauth-").update(
        expire_date=timezone.now() - timedelta(seconds=1)
    )
    callback(client, state)
    exchange.assert_not_called()
    assert not client.session.get("_auth_user_id")


def test_third_party_email_cannot_auto_link_passwordless_existing_user(client, exchange):
    user = get_user_model().objects.create_user(username="thirdparty", email="someone@example.test")
    exchange.return_value = {
        "sub": "thirdparty-qa", "email": user.email, "email_verified": True,
    }
    state, _ = start(client)
    assert reverse("account:login") in callback(client, state).url
    assert not GoogleIdentity.objects.filter(user=user).exists()
    assert not client.session.get("_auth_user_id")


def test_third_party_email_cannot_reserve_an_unverified_account(client, exchange):
    exchange.return_value = {
        "sub": "thirdparty-signup-qa",
        "email": "new-thirdparty@example.test", "email_verified": True,
    }
    state, _ = start(client)
    assert reverse("account:login") in callback(client, state).url
    assert not get_user_model().objects.filter(email="new-thirdparty@example.test").exists()
    assert not client.session.get("_auth_user_id")


def test_missing_id_token_and_missing_nonce_rejected(monkeypatch):
    monkeypatch.setattr(oauth, "_post_json", lambda *a, **kw: {"access_token": "qa"})
    kwargs = dict(code="qa", client_id="qa", client_secret="qa", redirect_uri="http://testserver/")
    with pytest.raises(ValueError, match="nonce"):
        oauth.exchange_code_for_userinfo(**kwargs)
    with pytest.raises(ValueError, match="ID token"):
        oauth.exchange_code_for_userinfo(**kwargs, expected_nonce="qa")


def test_dedicated_install_entry_and_distinct_manifest(client):
    response = client.get("/app/kickoff/", HTTP_USER_AGENT="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1")
    assert response.status_code == 200
    body = response.content.decode()
    assert 'href="/hub-manifest-kickoff.webmanifest"' in body
    assert "Add to Home Screen" in body
    general = json.loads(client.get("/manifest.webmanifest").content)
    hub = json.loads(client.get("/hub-manifest-kickoff.webmanifest").content)
    assert general["id"] != hub["id"]
    assert hub["start_url"] == "/app/kickoff/launch/"
    assert hub["name"] == "OwnLobby Hub" and hub["display"] == "standalone"
    signed_out = client.get(hub["start_url"])
    assert signed_out.status_code == 302
    assert parse_qs(urlsplit(signed_out.url).query)["next"] == [HUB_PATH]
    assert client.get("/app/not-a-real-event/").status_code == 404
    user = get_user_model().objects.create_user(username="hub-app-launch", email="hub-app-launch@example.test")
    client.force_login(user)
    assert client.get(hub["start_url"]).url == HUB_PATH
