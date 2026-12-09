"""Persistent sessions for passwordless sign-ins (Quick Join email code and Google).

Players who sign in with a code or Google have no password to fall back on, so a short session means a
new code every fortnight. A remembered session lasts ``REMEMBER_DEVICE_DAYS`` and slides forward when the
player comes back with half of it used. Only sessions that were explicitly remembered are touched:
password sign-ins keep Django's normal session age. The cookie stays HttpOnly, Secure and SameSite=Lax
(settings), and sensitive actions such as wallet withdrawals keep their own PIN.
"""
from __future__ import annotations

from django.conf import settings

FLAG = 'remember_device'


def _lifetime() -> int:
    return int(getattr(settings, 'REMEMBER_DEVICE_DAYS', 60)) * 86400


def remember_device(request) -> None:
    request.session[FLAG] = True
    request.session.set_expiry(_lifetime())


def keep_fresh(request) -> None:
    """Slide a remembered session forward (one session write at most, and only after half the time is gone)."""
    if getattr(request.user, 'is_authenticated', False) and request.session.get(FLAG):
        if request.session.get_expiry_age() < _lifetime() // 2:
            request.session.set_expiry(_lifetime())
