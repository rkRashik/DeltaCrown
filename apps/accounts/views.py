from __future__ import annotations

from deltacrown.branding import brand_copy

import hashlib
import logging
import re
import secrets
import urllib.parse

from django.conf import settings
from django.core.cache import cache
from django.core import signing
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth import get_user_model
from django.contrib.auth.views import LoginView, LogoutView, PasswordResetView
from django.db import DatabaseError, IntegrityError, transaction
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.utils.text import slugify
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import FormView
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache

from . import oauth
from .emails import send_otp_email
from .forms import SignUpForm, VerifyEmailForm, EmailOrUsernameAuthenticationForm
from .models import AccountDeletionRequest, EmailOTP, GoogleIdentity, PendingSignup

logger = logging.getLogger(__name__)

User = get_user_model()


# ---------- IP-based Rate Limiting Helper ----------


def _get_client_ip(request):
    """Extract client IP, respecting X-Forwarded-For behind reverse proxies."""
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    if xff:
        return xff.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', '')


def _is_rate_limited(request, scope, max_attempts, window_seconds):
    """
    Cache-based rate limiter for Django views.
    Returns True if the request should be blocked.
    """
    ip = _get_client_ip(request)
    key = f"ratelimit:{scope}:{hashlib.sha256(ip.encode()).hexdigest()[:16]}"
    attempts = cache.get(key, 0)
    if attempts >= max_attempts:
        return True
    cache.set(key, attempts + 1, timeout=window_seconds)
    return False


# ---------- Safe Password Reset ----------


class SafePasswordResetView(PasswordResetView):
    """
    Wraps Django's PasswordResetView so that SMTP / email-sending errors
    don't crash the page with a 500/502.  Instead the user is silently
    redirected to the 'done' page.  The real error is logged so you can
    diagnose email-configuration issues in Render logs.
    """

    def post(self, request, *args, **kwargs):
        # Rate limit: 5 requests per 60 seconds per IP
        if _is_rate_limited(request, 'password_reset', max_attempts=5, window_seconds=60):
            logger.warning("Password reset rate limited: ip=%s", _get_client_ip(request))
            return HttpResponseRedirect(self.get_success_url())
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        from .emails import normalize_from_email
        self.from_email = normalize_from_email(self.from_email)
        try:
            return super().form_valid(form)
        except Exception:
            logger.exception(
                "Password-reset email failed to send – SMTP / email backend error"
            )
            # Still redirect to the "email sent" page so we don't leak
            # information about whether the email address exists.
            return HttpResponseRedirect(self.get_success_url())


# ---------- Helpers ----------

def _pending_session_keys():
    return (
        "pending_signup_id",
        "pending_user_id",
        "pending_email",
        "pending_user_email",
        "pending_signup_email",
        "pending_otp_purpose",
    )


def _clear_pending(session):
    for key in _pending_session_keys():
        session.pop(key, None)


def _bind_pending_to_session(session, subject):
    """Persist subject identity into the session for verify/resend recovery."""
    if isinstance(subject, PendingSignup):
        session["pending_signup_id"] = subject.id
        session["pending_email"] = subject.email
        session.pop("pending_user_id", None)
        session.pop("pending_user_email", None)
    elif isinstance(subject, User):
        session["pending_user_id"] = subject.id
        session["pending_email"] = subject.email
        session.pop("pending_signup_id", None)
        session.pop("pending_signup_email", None)


def _resolve_pending_subject(request, *, email_hint=None):
    """Find the pending signup or unverified user for the current verify flow.

    Resolution order:
      1. Session-stored ``pending_signup_id`` / ``pending_user_id``.
      2. Caller-supplied ``email_hint`` (typically from form or query string).
      3. ``pending_email`` left over in the session.

    When email-based recovery succeeds, the session is rebound so subsequent
    requests behave as if the user never lost it.
    """
    session = request.session
    signup_id = session.get("pending_signup_id")
    if signup_id:
        pending = PendingSignup.objects.filter(id=signup_id).first()
        if pending:
            return pending
        session.pop("pending_signup_id", None)

    user_id = session.get("pending_user_id")
    if user_id:
        user = User.objects.filter(id=user_id).first()
        if user:
            return user
        session.pop("pending_user_id", None)

    candidate_emails = []
    if email_hint:
        candidate_emails.append(email_hint)
    fallback_email = (
        session.get("pending_email")
        or session.get("pending_signup_email")
        or session.get("pending_user_email")
    )
    if fallback_email and fallback_email not in candidate_emails:
        candidate_emails.append(fallback_email)

    for raw in candidate_emails:
        email = (raw or "").strip().lower()
        if not email:
            continue
        pending = PendingSignup.objects.filter(email__iexact=email).first()
        if pending:
            _bind_pending_to_session(session, pending)
            return pending
        user = User.objects.filter(
            email__iexact=email, is_verified=False,
        ).first()
        if user:
            _bind_pending_to_session(session, user)
            return user
    return None


# ---------- Classic auth ----------


class DCLoginView(LoginView):
    template_name = "account/login.html"
    redirect_authenticated_user = True
    form_class = EmailOrUsernameAuthenticationForm

    def post(self, request, *args, **kwargs):
        # Rate limit: 10 login attempts per 60 seconds per IP
        if _is_rate_limited(request, 'login', max_attempts=10, window_seconds=60):
            logger.warning("Login rate limited: ip=%s", _get_client_ip(request))
            from django.contrib import messages as django_messages
            django_messages.error(request, "Too many login attempts. Please try again later.")
            return self.get(request, *args, **kwargs)
        return super().post(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["google_oauth_enabled"] = bool(settings.GOOGLE_OAUTH_CLIENT_ID)
        return ctx

    def get_success_url(self):
        # get_redirect_url() only returns same-host targets, so `next` cannot be an open redirect.
        return self.get_redirect_url() or reverse('siteui:homepage')


class DCLogoutView(LogoutView):
    next_page = reverse_lazy("siteui:homepage")
    http_method_names = ["get", "post", "options"]
    
    def get(self, request, *args, **kwargs):
        """Allow GET requests for logout - show confirmation or logout directly."""
        return self.post(request, *args, **kwargs)


class SignUpView(FormView):
    template_name = "account/signup.html"
    form_class = SignUpForm
    success_url = reverse_lazy("account:verify_email_otp")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["google_oauth_enabled"] = bool(settings.GOOGLE_OAUTH_CLIENT_ID)
        return ctx

    def form_valid(self, form):
        try:
            pending = form.save()
        except IntegrityError:
            logger.exception("Signup pending record could not be saved without a uniqueness conflict")
            form.add_error(
                None,
                "A signup for this email or username is already pending. Please verify it or try again.",
            )
            return self.form_invalid(form)
        try:
            otp = EmailOTP.issue(pending_signup=pending)
        except EmailOTP.RequestThrottled as exc:
            pending.delete()
            wait_seconds = max(exc.retry_after, 1)
            minutes = (wait_seconds + 59) // 60
            messages.error(
                self.request,
                f"Too many verification attempts. Please wait about {minutes} minute(s) and try again.",
            )
            return self.form_invalid(form)

        try:
            sent_count = send_otp_email(pending, otp.code, expires_in_minutes=EmailOTP.EXPIRATION_MINUTES)
            if sent_count < 1:
                logger.error(
                    "Signup OTP email reported zero deliveries: pending_signup_id=%s email=%s backend=%s",
                    pending.id,
                    pending.email,
                    getattr(settings, "EMAIL_BACKEND", ""),
                )
                form.add_error(
                    "email",
                    "We couldn't send the verification email right now. Please try again.",
                )
                return self.form_invalid(form)
            logger.info("Signup OTP email queued: pending_signup_id=%s email=%s", pending.id, pending.email)
        except Exception as exc:
            logger.exception(
                "Signup OTP email failed: pending_signup_id=%s email=%s backend=%s error=%s",
                pending.id,
                pending.email,
                getattr(settings, "EMAIL_BACKEND", ""),
                exc,
            )
            form.add_error(
                "email",
                "We couldn't send the verification email right now. Please try again.",
            )
            return self.form_invalid(form)

        session = self.request.session
        _bind_pending_to_session(session, pending)
        session["pending_otp_purpose"] = otp.purpose
        messages.info(self.request, "We sent a 6-digit code to your email.")
        return super().form_valid(form)


from django.shortcuts import redirect, render
@login_required
def profile_view(request: HttpRequest) -> HttpResponse:
    # Redirect to the unified profile page handled by apps.user_profile
    return redirect('user_profile:profile', username=request.user.username)


# ---------- Email OTP ----------


class VerifyEmailView(FormView):
    template_name = "account/verify_email_otp.html"
    form_class = VerifyEmailForm
    # success_url will be set dynamically in form_valid after login
    success_url = None

    def dispatch(self, request, *args, **kwargs):
        # Cheap opportunistic cleanup so a stale row never confuses lookup.
        try:
            EmailOTP.prune_stale_unverified()
        except Exception:
            pass

        email_hint = (
            (request.POST.get("email") if request.method == "POST" else None)
            or request.GET.get("email")
        )
        pending_subject = _resolve_pending_subject(
            request, email_hint=email_hint,
        )
        if isinstance(pending_subject, User) and pending_subject.is_verified:
            _clear_pending(request.session)
            messages.success(request, "Email already verified. You can sign in now.")
            return redirect("account:login")
        # If no subject is resolvable we still render the page so the user
        # can recover by typing their email — only a POST without any email
        # at all bounces back to signup.
        if pending_subject is None and request.method == "POST" and not email_hint:
            messages.error(
                request,
                "Your verification session ended. Enter the email you signed "
                "up with so we can find your code.",
            )
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        session = self.request.session
        email = (
            session.get("pending_email")
            or session.get("pending_user_email")
            or session.get("pending_signup_email")
            or self.request.GET.get("email")
            or ""
        )
        ctx["pending_email"] = email
        ctx["recovery_mode"] = not bool(
            session.get("pending_signup_id") or session.get("pending_user_id"),
        )
        return ctx

    def form_valid(self, form):
        email_hint = form.cleaned_data.get("email") or self.request.POST.get("email")
        subject = _resolve_pending_subject(
            self.request, email_hint=email_hint,
        )
        if not subject:
            messages.error(
                self.request,
                "We couldn't find a pending signup for that email. "
                "Please sign up again.",
            )
            _clear_pending(self.request.session)
            return redirect("account:signup")

        otp_qs = EmailOTP.objects.filter(is_used=False)
        if isinstance(subject, PendingSignup):
            otp_qs = otp_qs.filter(pending_signup=subject)
        else:
            otp_qs = otp_qs.filter(user=subject)
        otp = otp_qs.order_by("-created_at").first()
        if not otp:
            messages.error(self.request, "No active code. Please request a new one.")
            return self.form_invalid(form)

        result = otp.verify_code(form.cleaned_data["code"])
        if result.success:
            auth_user = result.user or (subject if isinstance(subject, User) else None)
            if auth_user:
                login(self.request, auth_user)
            _clear_pending(self.request.session)
            messages.success(self.request, "Email verified - welcome!")
            # If this was a signup flow (PendingSignup), send the user to the homepage.
            if isinstance(subject, PendingSignup):
                return redirect('siteui:homepage')
            # Otherwise send to profile (existing user flows)
            if auth_user:
                return redirect('user_profile:profile', username=auth_user.username)
            return redirect('account:login')

        if result.locked:
            _clear_pending(self.request.session)
            messages.error(
                self.request,
                "Too many incorrect attempts. Please sign up again to restart the process.",
            )
            return redirect("account:signup")

        messages.error(self.request, result.reason or "Invalid or expired code.")
        return self.form_invalid(form)


class ResendOTPView(View):
    def post(self, request):
        try:
            EmailOTP.prune_stale_unverified()
        except Exception:
            pass

        email_hint = request.POST.get("email") or request.GET.get("email")
        subject = _resolve_pending_subject(request, email_hint=email_hint)
        if not subject:
            messages.error(
                request,
                "Could not find a pending signup. Please sign up again.",
            )
            return redirect("account:signup")

        try:
            otp = EmailOTP.issue(
                user=subject if isinstance(subject, User) else None,
                pending_signup=subject if isinstance(subject, PendingSignup) else None,
            )
        except EmailOTP.RequestThrottled as exc:
            wait_seconds = max(exc.retry_after, 1)
            minutes = (wait_seconds + 59) // 60
            messages.info(request, f"Please wait about {minutes} minute(s) before requesting another code.")
            return redirect("account:verify_email_otp")

        try:
            sent_count = send_otp_email(subject, otp.code, expires_in_minutes=EmailOTP.EXPIRATION_MINUTES)
            if sent_count < 1:
                logger.error(
                    "Resend OTP email reported zero deliveries: subject=%s backend=%s",
                    getattr(subject, "email", subject),
                    getattr(settings, "EMAIL_BACKEND", ""),
                )
                messages.error(request, "We couldn't send a new code right now. Please try again.")
                return redirect("account:verify_email_otp")
            logger.info("Resend OTP email queued: subject=%s", getattr(subject, "email", subject))
        except Exception as exc:
            logger.exception(
                "Resend OTP email failed: subject=%s backend=%s error=%s",
                getattr(subject, "email", subject),
                getattr(settings, "EMAIL_BACKEND", ""),
                exc,
            )
            messages.error(request, "We couldn't send a new code right now. Please try again.")
            return redirect("account:verify_email_otp")
        request.session["pending_otp_purpose"] = otp.purpose
        messages.success(request, "A new verification code has been sent.")
        return redirect("account:verify_email_otp")


# ---------- Google OAuth ----------


_GOOGLE_RETRY_SALT = "ownlobby.google.quick-join-retry.v1"


def _quick_join_retry_path(value):
    # Only a local Quick Join route, never an external URL or a bearer credential.
    path = urllib.parse.urlsplit(value).path if isinstance(value, str) and value.startswith("/j/") else ""
    return path if re.fullmatch(r"/j/[A-Za-z0-9_-]{1,128}/", path) else ""


def _google_retry(request, state):
    """A signed state can recover navigation, never authenticate a different browser."""
    if state and len(state) <= 2048:
        try:
            payload = signing.loads(state, salt=_GOOGLE_RETRY_SALT, max_age=900)
            target = _quick_join_retry_path(payload.get("join", "")) if isinstance(payload, dict) else ""
            if target:
                return redirect(target + "?google_retry=1")
        except (signing.BadSignature, ValueError, TypeError):
            pass
    messages.error(request, "Invalid sign-in session. Please try again.")
    return redirect("account:login")


@method_decorator(never_cache, name="dispatch")
class GoogleLoginStart(View):
    def get(self, request):
        client_id = settings.GOOGLE_OAUTH_CLIENT_ID
        if not client_id:
            messages.error(request, "Google sign-in is not configured yet. Please use email/password.")
            return redirect("account:login")
        redirect_uri = _build_google_redirect_uri(request)
        next_url = request.GET.get("next", "")
        if not url_has_allowed_host_and_scheme(
            next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        ):
            next_url = ""
        join_path = _quick_join_retry_path(next_url)
        # Google does not support embedded webviews. Start again in a real browser,
        # not by transferring an OAuth state/cookie from the Messenger webview.
        if oauth.embedded_browser(request):
            if join_path:
                return redirect(next_url)
            messages.info(request, "Open this page in Chrome or Safari to sign in with Google.")
            return redirect("account:login")
        callback_origin = urllib.parse.urlsplit(redirect_uri)
        if callback_origin.netloc != request.get_host():
            # SITE_URL is trusted configuration. Establish the session on the same
            # host that receives the callback, before generating OAuth state.
            if next_url and not next_url.startswith("/"):
                parsed_next = urllib.parse.urlsplit(next_url)
                next_url = urllib.parse.urlunsplit(("", "", parsed_next.path or "/", parsed_next.query, ""))
            query = urllib.parse.urlencode({"next": next_url, "keep": request.GET.get("keep", "")})
            return redirect(f"{callback_origin.scheme}://{callback_origin.netloc}{reverse('account:google_login')}?{query}")
        state = get_random_string(24)
        if join_path:
            # Signed routing hint only: callback still requires exact session state.
            state = signing.dumps({"nonce": state, "join": join_path}, salt=_GOOGLE_RETRY_SALT)
        request.session["google_oauth_state"] = state
        request.session.pop("google_oauth_next", None)
        if next_url:
            request.session["google_oauth_next"] = next_url
        request.session["google_oauth_keep"] = request.GET.get("keep") == "1"  # opt-in, Quick Join only
        url = oauth.build_auth_url(client_id, redirect_uri, state)
        return HttpResponseRedirect(url)


@method_decorator(never_cache, name="dispatch")
class GoogleCallback(View):
    def get(self, request):
        # Handle user-cancelled OAuth ("access_denied")
        if request.GET.get("error"):
            state = request.GET.get("state")
            if state and state == request.session.get("google_oauth_state") and _quick_join_retry_path(request.session.get("google_oauth_next")):
                request.session.pop("google_oauth_state", None)
                return _google_retry(request, state)
            messages.info(request, "Google sign-in was cancelled.")
            return redirect("account:login")

        state = request.GET.get("state")
        code = request.GET.get("code")
        if not state or not code or state != request.session.get("google_oauth_state"):
            logger.info("Google OAuth state mismatch: session_present=%s state_present=%s", bool(request.session.get("google_oauth_state")), bool(state))
            return _google_retry(request, state)

        # Consume a matched state before contacting the provider, including failed exchanges.
        request.session.pop("google_oauth_state", None)
        client_id = settings.GOOGLE_OAUTH_CLIENT_ID
        client_secret = settings.GOOGLE_OAUTH_CLIENT_SECRET
        redirect_uri = _build_google_redirect_uri(request)

        try:
            info = oauth.exchange_code_for_userinfo(
                code=code,
                client_id=client_id,
                client_secret=client_secret,
                redirect_uri=redirect_uri,
            )
        except Exception as e:
            logger.error("Google OAuth token exchange failed: %s", e)
            if _quick_join_retry_path(request.session.get("google_oauth_next")):
                return _google_retry(request, state)
            messages.error(request, "Google sign-in failed. Please try again or use email/password.")
            return redirect("account:login")

        sub = (info.get("sub") or "").strip()
        email = (info.get("email") or "").strip().lower()
        email_verified = info.get("email_verified") is True
        name = info.get("name") or (email.split("@")[0] if email else "")

        if not sub:
            logger.error("Google OAuth callback missing 'sub' claim; refusing login")
            messages.error(request, "Google sign-in failed. Please try again.")
            return redirect("account:login")
        if not email:
            messages.error(request, "Google did not provide an email address. Please use email/password sign-in.")
            return redirect("account:login")

        user, identity, created = _resolve_google_user(
            request=request,
            sub=sub,
            email=email,
            email_verified=email_verified,
            name=name,
        )
        if user is None:
            return redirect("account:login")

        # Refresh verification flags now that Google has authenticated this user.
        update_fields = []
        if not user.is_active:
            user.is_active = True
            update_fields.append("is_active")
        if email_verified and not getattr(user, "is_verified", False):
            user.is_verified = True
            update_fields.append("is_verified")
        if email_verified and not user.email_verified_at:
            user.email_verified_at = timezone.now()
            update_fields.append("email_verified_at")
        if update_fields:
            user.save(update_fields=update_fields)

        identity.last_login_at = timezone.now()
        identity.email = email
        identity.save(update_fields=["last_login_at", "email"])

        try:
            _sync_google_profile(user, info, created=created)
        except (DatabaseError, RuntimeError):
            logger.exception("Google profile sync failed for user_id=%s", user.pk)

        if created:
            messages.success(request, f"Welcome to {brand_copy('[[brand]]')}, {user.username}! Your account has been created.")
        else:
            messages.success(request, f"Welcome back, {user.username}!")

        login(request, user, backend="apps.accounts.backends.EmailOrUsernameBackend")
        if request.session.pop("google_oauth_keep", False) and str(request.session.get("google_oauth_next", "")).startswith("/j/"):
            from apps.accounts.remember import remember_device
            remember_device(request)
        request.session.pop("google_oauth_state", None)

        next_url = request.session.pop("google_oauth_next", None) or reverse("siteui:homepage")
        if not url_has_allowed_host_and_scheme(
            next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        ):
            next_url = reverse("siteui:homepage")
        return redirect(next_url)


def _account_link_blocked(user) -> str | None:
    """Return a reason string if Google linking should be refused, else None."""
    if not user.is_active:
        return "inactive"
    try:
        deletion = getattr(user, "deletion_request", None)
        if deletion and deletion.status == AccountDeletionRequest.Status.SCHEDULED:
            return "scheduled_deletion"
    except AccountDeletionRequest.DoesNotExist:
        pass
    return None


def _resolve_google_user(*, request, sub, email, email_verified, name):
    """Map a Google ``sub``/``email`` to a DeltaCrown user.

    Returns ``(user, GoogleIdentity, created)``. If the lookup fails safely
    (blocked account, ambiguous email, unverified email collision) returns
    ``(None, None, False)`` after surfacing a user-facing message.
    """
    # 1) Stable lookup by Google sub — wins over everything else.
    try:
        identity = GoogleIdentity.objects.select_related("user").get(google_sub=sub)
    except GoogleIdentity.DoesNotExist:
        identity = None

    if identity is not None:
        reason = _account_link_blocked(identity.user)
        if reason == "scheduled_deletion":
            logger.warning(
                "Refused Google sign-in: user_id=%s has SCHEDULED deletion", identity.user_id
            )
            messages.error(request, "This account is scheduled for deletion. Cancel the deletion request to sign in.")
            return (None, None, False)
        if reason == "inactive":
            logger.warning(
                "Refused Google sign-in: user_id=%s is inactive", identity.user_id
            )
            messages.error(request, "This account is currently disabled. Contact support.")
            return (None, None, False)
        return (identity.user, identity, False)

    # 2) No stored identity. Try to link to an existing DC user by VERIFIED email only.
    if email_verified:
        matches = list(User.objects.filter(email__iexact=email))
        if len(matches) > 1:
            logger.error(
                "Google sign-in: %d users share email=%s; refusing to guess",
                len(matches), email,
            )
            messages.error(request, "Multiple accounts share this email. Please contact support.")
            return (None, None, False)
        if len(matches) == 1:
            existing = matches[0]
            reason = _account_link_blocked(existing)
            if reason == "scheduled_deletion":
                logger.warning(
                    "Refused Google link by email: user_id=%s has SCHEDULED deletion",
                    existing.id,
                )
                messages.error(request, "This account is scheduled for deletion. Cancel the deletion request first.")
                return (None, None, False)
            if reason == "inactive":
                logger.warning(
                    "Refused Google link by email: user_id=%s is inactive", existing.id
                )
                messages.error(request, "This account is currently disabled. Contact support.")
                return (None, None, False)
            if not existing.is_verified and existing.has_usable_password():
                # Whoever set this unverified account's password may not own the email: never auto-link.
                # A passwordless one (organizer-created, CL-02) holds no one's credential, so Google proving
                # the email is enough to claim it; it is marked verified on login below.
                logger.warning(
                    "Refused Google link by email: user_id=%s has an unverified email", existing.id
                )
                messages.error(
                    request,
                    "An unverified account already uses this email. Sign in with your password and verify your email, or reset your password.",
                )
                return (None, None, False)
            try:
                identity = GoogleIdentity.objects.create(
                    user=existing, google_sub=sub, email=email
                )
            except IntegrityError:
                # Race: another request linked the same sub. Re-fetch.
                identity = GoogleIdentity.objects.select_related("user").get(google_sub=sub)
                return (identity.user, identity, False)
            logger.info(
                "Linked Google sub=%s… to existing user_id=%s by verified email",
                sub[:8], existing.id,
            )
            return (existing, identity, False)
    else:
        # Unverified Google email — never auto-link to an existing user.
        if User.objects.filter(email__iexact=email).exists():
            logger.warning(
                "Refused Google sign-in: email=%s is unverified and matches existing user",
                email,
            )
            messages.error(
                request,
                "Your Google email isn’t verified. Verify it with Google, or sign in with your password.",
            )
            return (None, None, False)

    # 3) No existing user — create a fresh account + identity.
    try:
        new_user = create_user_from_email(email, is_active=True)
    except IntegrityError:
        # Race: another request just created this user. Re-resolve.
        logger.warning(
            "IntegrityError creating Google user for email=%s; retrying lookup", email
        )
        try:
            existing = User.objects.get(email__iexact=email)
        except (User.DoesNotExist, User.MultipleObjectsReturned):
            messages.error(request, "Google sign-in failed. Please try again.")
            return (None, None, False)
        # Same linking rules as step 2: only a verified Google email onto a verified, usable account.
        if not (email_verified and existing.is_verified) or _account_link_blocked(existing):
            messages.error(request, "Google sign-in failed. Please try again.")
            return (None, None, False)
        return (existing, GoogleIdentity.objects.create(user=existing, google_sub=sub, email=email), False)

    if email_verified:
        new_user.is_verified = True
        new_user.email_verified_at = timezone.now()
        new_user.save(update_fields=["is_verified", "email_verified_at"])
    identity = GoogleIdentity.objects.create(user=new_user, google_sub=sub, email=email)
    return (new_user, identity, True)


def _sync_google_profile(user, info, *, created):
    from apps.user_profile.models import UserProfile
    from apps.user_profile.services.platform_prefs_service import validate_language
    from apps.user_profile.services.profile_context import invalidate_public_profile_cache
    from apps.user_profile.utils import get_or_create_user_profile

    picture = oauth.profile_picture_url(info.get("picture"))
    name = info.get("name")
    name = name.strip() if isinstance(name, str) else ""
    locale = info.get("locale")
    language = locale.lower().split("-", 1)[0] if isinstance(locale, str) else ""

    with transaction.atomic():
        profile, profile_created = get_or_create_user_profile(user)
        initial_profile = created or profile_created

        changes = {}
        if picture and picture != profile.google_avatar_url:
            changes["google_avatar_url"] = picture
        can_set_name = not profile.display_name.strip() or (initial_profile and profile.display_name == user.username)
        if can_set_name and name != profile.display_name and 0 < len(name) <= 80 and "\x00" not in name:
            changes["display_name"] = name
        can_set_language = not profile.preferred_language.strip() or initial_profile
        if can_set_language and language != profile.preferred_language and validate_language(language):
            changes["preferred_language"] = language

        if changes:
            UserProfile.objects.filter(pk=profile.pk).update(**changes)
            transaction.on_commit(lambda: invalidate_public_profile_cache(user.username), robust=True)


def _build_google_redirect_uri(request):
    host = request.get_host()
    path = reverse("account:google_callback")
    if host.endswith(".ngrok-free.app") or host.endswith(".trycloudflare.com"):
        return f"https://{host}{path}"
    if host.startswith("localhost") or host.startswith("127.0.0.1"):
        return f"http://{host}{path}"
    base = (getattr(settings, "SITE_URL", "") or "").rstrip("/")
    return base + path if base else f"http://{host}{path}"


def unique_username_from(email: str) -> str:
    """Public username for an automatic account: the email local-part only, never the whole address."""
    base = slugify(email.split("@")[0]).strip("-_") or "user"
    limit = 64  # the username is copied into shorter profile columns (display name 80, slug 64)
    # Names held by someone else's unfinished signup are taken too.
    pending = PendingSignup.objects.exclude(email__iexact=email)
    i, candidate = 0, base[:limit]
    while (User.objects.filter(username__iexact=candidate).exists()
           or pending.filter(username__iexact=candidate).exists()):
        i += 1
        candidate = f"{base[:limit - len(str(i))]}{i}"
    return candidate


def create_user_from_email(email: str, **fields):
    """Passwordless account with an automatic username; retries when another request takes the name first."""
    for attempt in range(5):
        username = unique_username_from(email)
        try:
            with transaction.atomic():
                return User.objects.create_user(username=username, email=email, password=None, **fields)
        except IntegrityError:
            if attempt == 4 or User.objects.filter(email__iexact=email).exists():
                raise


# ---------------------------------------------------------------------------
# Discord OAuth2 Account Linking
# ---------------------------------------------------------------------------

DISCORD_API_BASE = "https://discord.com/api/v10"
DISCORD_OAUTH_SCOPES = "identify"


def _build_discord_redirect_uri(request) -> str:
    """Build the absolute callback URI for Discord OAuth2."""
    host = request.get_host()
    path = reverse("account:discord_callback")
    if host.endswith(".ngrok-free.app") or host.endswith(".trycloudflare.com"):
        return f"https://{host}{path}"
    if host.startswith("localhost") or host.startswith("127.0.0.1"):
        return f"http://{host}{path}"
    base = (getattr(settings, "SITE_URL", "") or "").rstrip("/")
    return base + path if base else f"http://{host}{path}"


class DiscordLinkStart(View):
    """
    Step 1 of Discord OAuth2 linking.

    Accepts an optional `state` query-param generated by the bot (encodes the
    Discord user-ID so the callback can notify them).  Requires the user to be
    logged in — unauthenticated visitors are redirected to login first.

    URL: /account/discord/link?state=<bot_state>
    """

    def get(self, request: HttpRequest) -> HttpResponse:
        if not request.user.is_authenticated:
            next_url = request.get_full_path()
            return redirect(f"{reverse('account:login')}?next={urllib.parse.quote(next_url)}")

        client_id = getattr(settings, "DISCORD_CLIENT_ID", "")
        if not client_id:
            messages.error(request, "Discord integration not configured yet.")
            return redirect(reverse("user_profile:settings"))

        # Preserve the bot's state token if present (used to DM the user on success)
        bot_state = request.GET.get("state", "")

        # Generate our own CSRF state token and store it in cache
        csrf_state = secrets.token_urlsafe(32)
        cache.set(
            f"discord_oauth_state:{csrf_state}",
            {"user_id": request.user.pk, "bot_state": bot_state},
            timeout=600,  # 10 minutes
        )

        redirect_uri = _build_discord_redirect_uri(request)
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": DISCORD_OAUTH_SCOPES,
            "state": csrf_state,
            "prompt": "none",  # Skip consent screen if already granted
        }
        discord_auth_url = (
            "https://discord.com/api/oauth2/authorize?"
            + urllib.parse.urlencode(params)
        )
        return redirect(discord_auth_url)


class DiscordCallback(View):
    """
    Step 2 of Discord OAuth2 linking — Discord redirects here after consent.

    Exchanges the code for an access token, fetches the Discord user's identity,
    and stores it in SocialLink(platform='discord').  Queues a Celery task to
    grant the @Linked role.

    URL: /account/discord/callback/
    """

    def get(self, request: HttpRequest) -> HttpResponse:
        error = request.GET.get("error")
        if error:
            messages.error(request, "Discord sign-in was cancelled or denied.")
            return redirect(reverse("user_profile:settings"))

        code = request.GET.get("code")
        state = request.GET.get("state")

        if not code or not state:
            messages.error(request, "Invalid Discord callback — missing parameters.")
            return redirect(reverse("user_profile:settings"))

        # Validate CSRF state
        cache_key = f"discord_oauth_state:{state}"
        cached = cache.get(cache_key)
        if not cached:
            messages.error(request, "Discord link session expired. Please try again.")
            return redirect(reverse("user_profile:settings"))
        cache.delete(cache_key)

        user_id = cached.get("user_id")
        bot_state = cached.get("bot_state", "")

        # Ensure we still have the correct user
        if not request.user.is_authenticated or request.user.pk != user_id:
            messages.error(request, "Session mismatch — please log in and try again.")
            return redirect(reverse("account:login"))

        # Exchange code for access token
        redirect_uri = _build_discord_redirect_uri(request)
        try:
            import requests as http_requests  # avoid shadowing Django's request

            token_resp = http_requests.post(
                f"{DISCORD_API_BASE}/oauth2/token",
                data={
                    "client_id": getattr(settings, "DISCORD_CLIENT_ID", ""),
                    "client_secret": getattr(settings, "DISCORD_CLIENT_SECRET", ""),
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=10,
            )
            token_resp.raise_for_status()
            token_data = token_resp.json()

            # Fetch Discord user identity
            access_token = token_data["access_token"]
            user_resp = http_requests.get(
                f"{DISCORD_API_BASE}/users/@me",
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=10,
            )
            user_resp.raise_for_status()
            discord_user = user_resp.json()
        except Exception as exc:
            logger.warning("Discord OAuth token exchange failed: %s", exc)
            messages.error(request, "Could not connect to Discord. Please try again.")
            return redirect(reverse("user_profile:settings"))

        discord_id = str(discord_user["id"])
        discord_username = discord_user.get("global_name") or discord_user.get("username", "")

        # Upsert SocialLink(platform='discord')
        from apps.user_profile.models import SocialLink  # lazy import to avoid circular

        SocialLink.objects.update_or_create(
            user=request.user,
            platform="discord",
            defaults={
                "url": f"https://discord.com/users/{discord_id}",
                "handle": discord_username,
                "is_verified": True,
            },
        )

        # Queue the role-grant task (fire-and-forget)
        try:
            from apps.organizations.tasks.discord_sync import sync_discord_linked_role

            sync_discord_linked_role.delay(
                user_id=request.user.pk,
                discord_id=discord_id,
                bot_state=bot_state,
            )
        except Exception as exc:
            logger.warning("Could not queue sync_discord_linked_role: %s", exc)

        messages.success(
            request,
            f"✅ Discord account @{discord_username} linked successfully! "
            f"You will receive the @Linked role in the {brand_copy('[[brand]]')} server shortly.",
        )
        return redirect(reverse("user_profile:settings"))


class DiscordUnlink(LoginRequiredMixin, View):
    """Unlink a user's Discord account.

    Deletes the verified SocialLink(platform='discord') and queues a Celery
    task to strip the @Linked role from the DeltaCrown guild.

    URL: /account/discord/unlink/
    """

    def post(self, request: HttpRequest) -> HttpResponse:
        from apps.user_profile.models import SocialLink

        try:
            link = SocialLink.objects.get(user=request.user, platform="discord")
        except SocialLink.DoesNotExist:
            return JsonResponse({"success": False, "message": "No Discord account linked."})

        # Extract discord_id from the stored URL (https://discord.com/users/<id>)
        discord_id = ""
        if link.url and "/users/" in link.url:
            discord_id = link.url.rsplit("/", 1)[-1]

        link.delete()

        # Queue role-strip task (fire-and-forget)
        if discord_id:
            try:
                from apps.organizations.tasks.discord_sync import strip_discord_linked_role
                strip_discord_linked_role.delay(discord_id=discord_id)
            except Exception as exc:
                logger.warning("Could not queue strip_discord_linked_role: %s", exc)

        return JsonResponse({"success": True, "message": "Discord account unlinked."})
