from django.urls import path, reverse_lazy
from django.contrib.auth import views as auth_views
from .views import (
    DCLoginView, DCLogoutView, SignUpView, profile_view,
    VerifyEmailView, ResendOTPView, EmailCodeLoginView,
    GoogleLoginStart, GoogleCallback,
    DiscordLinkStart, DiscordCallback, DiscordUnlink,
    SafePasswordResetView,
)
from .deletion_api import (
    schedule_deletion_view,
    cancel_deletion_view,
    deletion_status_view
)

app_name = "accounts"

urlpatterns = [
    path("login/", DCLoginView.as_view(), name="login"),
    path("email-code/", EmailCodeLoginView.as_view(), name="email_code_login"),
    path("logout/", DCLogoutView.as_view(), name="logout"),
    path("signup/", SignUpView.as_view(), name="signup"),
    path("profile/", profile_view, name="profile"),

    # OTP verify
    path("verify/", VerifyEmailView.as_view(), name="verify_email"),
    path("verify/resend/", ResendOTPView.as_view(), name="resend_otp"),
    path("verify/otp/", VerifyEmailView.as_view(), name="verify_email_otp"),

    # Password reset (keeps namespaced email template)
    path("password_reset/", SafePasswordResetView.as_view(
        template_name="account/password_reset_form.html",
        email_template_name="account/password_reset_email.txt",
        subject_template_name="account/password_reset_subject.txt",
        success_url=reverse_lazy("account:password_reset_done"),
    ), name="password_reset"),
    path("password_reset/done/", auth_views.PasswordResetDoneView.as_view(
        template_name="account/password_reset_done.html"
    ), name="password_reset_done"),
    path("reset/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(
        template_name="account/password_reset_confirm.html",
        success_url=reverse_lazy("account:password_reset_complete"),
    ), name="password_reset_confirm"),
    path("reset/done/", auth_views.PasswordResetCompleteView.as_view(
        template_name="account/password_reset_complete.html"
    ), name="password_reset_complete"),

    # Password change (for logged-in users)
    path("password_change/", auth_views.PasswordChangeView.as_view(
        template_name="account/password_change_form.html",
        success_url=reverse_lazy("account:password_change_done"),
    ), name="password_change"),
    path("password_change/done/", auth_views.PasswordChangeDoneView.as_view(
        template_name="account/password_change_done.html"
    ), name="password_change_done"),

    # Google OAuth
    path("google/login/", GoogleLoginStart.as_view(), name="google_login"),
    path("google/callback/", GoogleCallback.as_view(), name="google_callback"),

    # Discord OAuth2 Account Linking
    path("discord/link", DiscordLinkStart.as_view(), name="discord_link"),
    path("discord/callback/", DiscordCallback.as_view(), name="discord_callback"),
    path("discord/unlink/", DiscordUnlink.as_view(), name="discord_unlink"),
    
    # Account Deletion API
    path("me/settings/account-deletion/schedule/", schedule_deletion_view, name="schedule_deletion"),
    path("me/settings/account-deletion/cancel/", cancel_deletion_view, name="cancel_deletion"),
    path("me/settings/account-deletion/status/", deletion_status_view, name="deletion_status"),
]
