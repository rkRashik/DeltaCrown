from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import AccountDeletionRequest, EmailOTP, PendingSignup

User = get_user_model()


class UnifiedPasswordResetForm(PasswordResetForm):
    """Allow active verified accounts — including Google/email-code accounts without a password yet —
    to securely establish or reset an OwnLobby password. Refuses inactive, scheduled-deletion,
    or ambiguous duplicate-email accounts.
    """

    def get_users(self, email):
        normalized = (email or "").strip().lower()
        if not normalized:
            return
        matches = list(User.objects.filter(email__iexact=normalized, is_active=True)[:2])
        if len(matches) != 1:
            return
        user = matches[0]
        try:
            deletion = getattr(user, "deletion_request", None)
            if deletion and deletion.status == AccountDeletionRequest.Status.SCHEDULED:
                return
        except AccountDeletionRequest.DoesNotExist:
            pass
        yield user


class EmailOrUsernameAuthenticationForm(AuthenticationForm):
    """
    Custom authentication form that accepts either username or email.
    """
    username = forms.CharField(
        label="Username or Email",
        max_length=254,
        widget=forms.TextInput(attrs={
            'autofocus': True,
            'autocomplete': 'username',
            'autocapitalize': 'none',
            'spellcheck': 'false',
            'placeholder': 'Enter your username or email'
        })
    )

    error_messages = {
        'invalid_login': (
            "Please enter a correct username/email and password. Note that both "
            "fields may be case-sensitive."
        ),
        'inactive': "This account is inactive.",
    }


class SignUpForm(forms.Form):
    username = forms.CharField(label="Username", max_length=150)
    email = forms.EmailField(label="Email", required=True)
    password1 = forms.CharField(label="Password", widget=forms.PasswordInput)
    password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Presentation only: keyboard / password-manager hints and help text. Field names and validation unchanged.
        text_hints = {"autocapitalize": "none", "autocorrect": "off", "spellcheck": "false"}
        self.fields["username"].widget.attrs.update({"autocomplete": "username", **text_hints})
        self.fields["email"].widget.attrs.update({"autocomplete": "email", "inputmode": "email", **text_hints})
        self.fields["email"].help_text = "We will send a 6-digit code to confirm it."
        self.fields["password1"].widget.attrs["autocomplete"] = "new-password"
        self.fields["password1"].help_text = "At least 8 characters. Avoid common or all-number passwords."
        self.fields["password2"].widget.attrs["autocomplete"] = "new-password"
        # Drop expired pending signups + orphaned OTPs before validation runs
        # so a stale record from days ago can never block a fresh attempt.
        try:
            EmailOTP.prune_stale_unverified()
        except Exception:
            # Pruning failure must not crash the signup page.
            pass

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already taken.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("This email is already in use.")
        return email

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get("password1")
        password2 = cleaned.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "Passwords do not match.")
        if password1:
            validate_password(password1)

        username = cleaned.get("username")
        email = cleaned.get("email")
        if not username or not email:
            return cleaned

        # Same-email resume: if a pending signup exists for this email it will
        # be replaced atomically in save(). The username for that pending row
        # may collide with the submitted username — that is the resume case
        # and must NOT block.
        same_email_pending = (
            PendingSignup.objects.filter(email__iexact=email).first()
        )
        username_pending_qs = PendingSignup.objects.filter(
            username__iexact=username,
        )
        if same_email_pending is not None:
            username_pending_qs = username_pending_qs.exclude(
                pk=same_email_pending.pk,
            )
        if username_pending_qs.exists():
            self.add_error(
                "username",
                "This username is pending verification for a different "
                "email. Pick another username, or finish verifying that "
                "signup.",
            )
        return cleaned

    def save(self):
        email = self.cleaned_data["email"].lower()
        username = self.cleaned_data["username"]
        password_hash = make_password(self.cleaned_data["password1"])
        try:
            with transaction.atomic():
                pending = (
                    PendingSignup.objects
                    .select_for_update()
                    .filter(email__iexact=email)
                    .first()
                )
                if pending:
                    pending.username = username
                    pending.email = email
                    pending.password_hash = password_hash
                    pending.created_at = timezone.now()
                    pending.save(update_fields=["username", "email", "password_hash", "created_at"])
                    EmailOTP.objects.filter(pending_signup=pending).delete()
                    return pending
                return PendingSignup.objects.create(
                    username=username,
                    email=email,
                    password_hash=password_hash,
                )
        except IntegrityError:
            with transaction.atomic():
                pending = (
                    PendingSignup.objects
                    .select_for_update()
                    .filter(email__iexact=email)
                    .first()
                )
                if not pending:
                    raise
                pending.username = username
                pending.email = email
                pending.password_hash = password_hash
                pending.created_at = timezone.now()
                pending.save(update_fields=["username", "email", "password_hash", "created_at"])
                EmailOTP.objects.filter(pending_signup=pending).delete()
                return pending


class VerifyEmailForm(forms.Form):
    code = forms.CharField(label="Verification code", min_length=6, max_length=6)
    email = forms.EmailField(label="Email", required=False)
