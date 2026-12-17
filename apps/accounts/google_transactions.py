"""Short-lived browser-bound Google OAuth transactions.

Use a separate namespaced record in Django's existing session table, not the
browser login session or Redis. Concurrent login attempts and cache outages
cannot overwrite or resurrect another transaction. Normal Django session
expiry cleanup also removes abandoned records; these are never auth sessions.
"""
import hashlib
import secrets
from datetime import timedelta

from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

TTL = 600
COOKIE_PREFIX = "ol_google_tx_"


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _key(state):
    # Normal Django session keys are 32 lowercase alphanumeric characters.
    # This separate 40-character namespace is never issued as a session key.
    return "oauth-" + salted_hmac("ownlobby.google.tx.v1", state, algorithm="sha256").hexdigest()[:34]


def cookie_name(state):
    return COOKIE_PREFIX + _digest(state)[:24] if state and len(state) <= 2048 else ""


def create(state, nonce, next_url, keep=False):
    token = secrets.token_urlsafe(32)
    data = {
        "binding": _digest(token),
        "nonce": nonce,
        "next": next_url,
        "keep": bool(keep),
    }
    Session.objects.create(
        session_key=_key(state),
        session_data=SessionStore().encode(data),
        expire_date=timezone.now() + timedelta(seconds=TTL),
    )
    return token


def consume(request, state):
    name = cookie_name(state)
    token = request.COOKIES.get(name, "") if name else ""
    if not token or len(token) > 128:
        return None

    with transaction.atomic():
        record = Session.objects.select_for_update().filter(
            session_key=_key(state), expire_date__gt=timezone.now()
        ).first()
        if record is None:
            return None
        data = record.get_decoded()
        if not secrets.compare_digest(data.get("binding", ""), _digest(token)):
            return None
        record.delete()
        if not isinstance(data.get("nonce"), str) or not data["nonce"]:
            return None
        return data
