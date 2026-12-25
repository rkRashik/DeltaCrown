"""Site-wide bans and suspensions: end the player's open sessions when issued, and refuse sign-in while active.

Checked only at sign-in (every path fires user_logged_in: password, email code, Google), so normal page
views pay nothing. Sessions are ended at ban time through the session registry.
"""
from django.contrib import messages
from django.contrib.auth import logout
from django.db.models import Q
from django.utils import timezone


def active_block(user_id):
    """(type, ends_at) of the user's active global ban or suspension, or None."""
    from apps.moderation.models import ModerationSanction
    from apps.user_profile.models import UserProfile

    now = timezone.now()
    return (ModerationSanction.objects
            .filter(subject_profile_id__in=UserProfile.objects.filter(user_id=user_id).values("pk"),
                    type__in=("ban", "suspend"), scope="global", revoked_at__isnull=True, starts_at__lte=now)
            .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
            .order_by("ends_at").values_list("type", "ends_at").first())


def block_text(block):
    kind, ends_at = block
    until = f" until {timezone.localtime(ends_at):%d %b %Y, %H:%M}" if ends_at else ""
    return (f"This account is {'suspended' if kind == 'suspend' else 'banned'}{until}. "
            "Contact support@ownlobby.com if you think this is a mistake.")


def end_sessions(user):
    from apps.user_profile.session_registry import user_sessions
    for session in user_sessions(user):
        session.delete()


def refuse_blocked_sign_in(sender, request, user, **kwargs):
    """user_logged_in receiver: a banned or suspended player is signed straight back out."""
    if request is None or user.is_superuser:
        return
    block = active_block(user.pk)
    if block:
        logout(request)
        if hasattr(request, "_messages"):
            messages.error(request, block_text(block))
