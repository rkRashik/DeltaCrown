"""Passwordless email-code sign-in/sign-up used by Quick Join (CL-02, ADR-010).

One flow for everyone: enter email, receive a 6-digit code, enter it.
* Existing account: a LOGIN code is issued to it. Disabled or deletion-scheduled accounts get nothing.
* New email: a PendingSignup with an unusable password is created; the code creates the verified user.
Proving the email by code is as strong as a password reset. An account that was never verified loses
its password on first code sign-in, because whoever set that password never proved the email.
"""
from __future__ import annotations

import logging

from django.contrib.auth import get_user_model, login
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.emails import send_otp_email
from apps.accounts.remember import remember_device
from apps.accounts.models import EmailOTP, PendingSignup

logger = logging.getLogger(__name__)
User = get_user_model()

SESSION_KIND = 'ec_kind'
SESSION_ID = 'ec_id'
SESSION_EMAIL = 'ec_email'
RESEND_AFTER = 30  # seconds the player waits before asking for another code (the server limit is separate)
_BACKEND = 'apps.accounts.backends.EmailOrUsernameBackend'


class EmailCodeError(Exception):
    """``code`` is a copy key; ``minutes`` is set for throttling."""

    def __init__(self, code: str, minutes: int = 0, hint: str = ''):
        super().__init__(code)
        self.code = code
        self.minutes = minutes
        self.hint = hint


# Mistyped mail domains bounce, so the player waits for a code that can never arrive (shortcut: exact matches only).
_TYPO_DOMAINS = {
    'gamil.com': 'gmail.com', 'gmial.com': 'gmail.com', 'gmai.com': 'gmail.com', 'gmali.com': 'gmail.com',
    'gamail.com': 'gmail.com', 'gmaill.com': 'gmail.com', 'gmail.con': 'gmail.com', 'gmail.co': 'gmail.com',
    'gmail.cm': 'gmail.com', 'gmail.om': 'gmail.com', 'gmail.comm': 'gmail.com', 'gnail.com': 'gmail.com',
    'gmil.com': 'gmail.com', 'gmaul.com': 'gmail.com', 'gemail.com': 'gmail.com',
    'yahho.com': 'yahoo.com', 'yaho.com': 'yahoo.com', 'yahoo.con': 'yahoo.com', 'yhoo.com': 'yahoo.com',
    'hotmial.com': 'hotmail.com', 'hotmai.com': 'hotmail.com', 'hotmail.con': 'hotmail.com',
    'outlok.com': 'outlook.com', 'outlook.con': 'outlook.com',
}


def _throttled(request, scope: str, limit: int, window: int) -> None:
    from apps.accounts.views import _is_rate_limited
    if _is_rate_limited(request, scope, max_attempts=limit, window_seconds=window):
        raise EmailCodeError('throttled', minutes=max(window // 60, 1))


def _new_pending(email: str) -> PendingSignup:
    from apps.accounts.views import unique_username_from
    PendingSignup.objects.filter(email__iexact=email).delete()  # never reuse a stranger's half-finished signup
    for _ in range(5):
        try:
            with transaction.atomic():
                return PendingSignup.objects.create(
                    email=email, username=unique_username_from(email), password_hash=make_password(None))
        except IntegrityError:
            continue
    raise EmailCodeError('email_failed')


def _issue(subject):
    try:
        if isinstance(subject, PendingSignup):
            return EmailOTP.issue(pending_signup=subject)
        return EmailOTP.issue(user=subject, purpose=EmailOTP.Purpose.LOGIN)
    except EmailOTP.RequestThrottled as exc:
        raise EmailCodeError('throttled', minutes=(max(exc.retry_after, 1) + 59) // 60)


def _send(subject, otp) -> None:
    try:
        sent = send_otp_email(subject, otp.code, expires_in_minutes=EmailOTP.EXPIRATION_MINUTES)
    except Exception:
        logger.exception("Email code delivery failed for subject kind=%s", type(subject).__name__)
        sent = 0
    if sent < 1:
        raise EmailCodeError('email_failed')


def start(request, raw_email: str, *, allow_signup: bool = True) -> str:
    """Send a code to ``raw_email`` and bind the flow to the session. Returns the normalized email."""
    from apps.accounts.views import _account_link_blocked

    email = (raw_email or '').strip().lower()
    try:
        validate_email(email)
    except ValidationError:
        raise EmailCodeError('email_invalid')
    suggestion = _TYPO_DOMAINS.get(email.rsplit('@', 1)[-1])
    if suggestion:
        raise EmailCodeError('email_typo', hint=f"{email.rsplit('@', 1)[0]}@{suggestion}")
    _throttled(request, 'email_code_start', 6, 600)

    users = list(User.objects.filter(email__iexact=email)[:2])
    if len(users) > 1 or (users and _account_link_blocked(users[0])):
        raise EmailCodeError('account_blocked')
    if not users and not allow_signup:
        raise EmailCodeError('account_not_found')
    subject = users[0] if users else _new_pending(email)
    otp = _issue(subject)
    try:
        _send(subject, otp)
    except EmailCodeError:
        if isinstance(subject, PendingSignup):
            subject.delete()
        raise
    request.session[SESSION_KIND] = 'pending' if isinstance(subject, PendingSignup) else 'user'
    request.session[SESSION_ID] = subject.pk
    request.session[SESSION_EMAIL] = email
    return email


def _session_subject(request):
    kind, pk = request.session.get(SESSION_KIND), request.session.get(SESSION_ID)
    if kind == 'pending':
        return PendingSignup.objects.filter(pk=pk).first()
    if kind == 'user':
        return User.objects.filter(pk=pk).first()
    return None


def pending_email(request) -> str:
    return request.session.get(SESSION_EMAIL, '') if _session_subject(request) else ''


def resend(request) -> None:
    subject = _session_subject(request)
    if subject is None:
        raise EmailCodeError('code_expired')
    if resend_wait(request):
        raise EmailCodeError('too_soon')
    _throttled(request, 'email_code_start', 6, 600)
    _send(subject, _issue(subject))


def clean_code(raw: str) -> str:
    """Digits only: players paste '123 456', '123-456' or 'Code: 123456' from the email."""
    return ''.join(ch for ch in (raw or '') if ch.isdigit())[:6]


def resend_wait(request) -> int:
    """Seconds until a new code may be requested (0 when it may be requested now)."""
    subject = _session_subject(request)
    if subject is None:
        return 0
    field = {'pending_signup': subject} if isinstance(subject, PendingSignup) else {'user': subject}
    last = EmailOTP.objects.filter(**field).order_by('-created_at').values_list('created_at', flat=True).first()
    if not last:
        return 0
    return max(0, RESEND_AFTER - int((timezone.now() - last).total_seconds()))


def clear(request) -> None:
    for key in (SESSION_KIND, SESSION_ID, SESSION_EMAIL):
        request.session.pop(key, None)


def verify(request, code: str, keep: bool = False):
    """Check ``code`` for the session's email and sign the user in. Returns the user."""
    from apps.accounts.views import _account_link_blocked

    _throttled(request, 'email_code_verify', 20, 600)
    subject = _session_subject(request)
    if subject is None:
        clear(request)
        raise EmailCodeError('code_expired')
    if isinstance(subject, PendingSignup):
        otp = EmailOTP.objects.filter(pending_signup=subject, is_used=False).order_by('-created_at').first()
        was_verified = True
    else:
        if _account_link_blocked(subject):
            clear(request)
            raise EmailCodeError('account_blocked')
        otp = EmailOTP.objects.filter(user=subject, purpose=EmailOTP.Purpose.LOGIN, is_used=False).order_by('-created_at').first()
        was_verified = subject.is_verified
    if otp is None:
        raise EmailCodeError('code_expired')

    result = otp.verify_code(clean_code(code))
    if not result.success:
        if result.locked:
            raise EmailCodeError('code_locked')
        if otp.is_expired or (result.reason or '').startswith('Code has'):
            raise EmailCodeError('code_expired')
        raise EmailCodeError('code_invalid')

    user = result.user or subject
    if not was_verified:
        user.set_unusable_password()
        user.save(update_fields=['password'])
    clear(request)
    login(request, user, backend=_BACKEND)
    if keep:  # opt-in: the player ticked "keep me signed in"
        remember_device(request)
    return user
