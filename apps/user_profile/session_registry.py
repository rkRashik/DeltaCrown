"""Which stored sessions belong to a user, without decoding every session on the site.

Django's DB sessions have no user column, so each login records its session key in
UserProfile.system_settings["session_keys"]. A user's first lookup after this shipped
seeds the list with one full scan; every later lookup decodes only that user's rows.
"""
from django.contrib.sessions.models import Session
from django.utils import timezone

KEY = "session_keys"
MAX_KEYS = 30


def _profile(user):
    from apps.user_profile.models import UserProfile
    return UserProfile.objects.filter(user=user).only("id", "system_settings").first()


def _save_keys(profile, keys):
    from apps.user_profile.models import UserProfile
    settings = profile.system_settings if isinstance(profile.system_settings, dict) else {}
    settings = {**settings, KEY: keys[-MAX_KEYS:]}
    UserProfile.objects.filter(pk=profile.pk).update(system_settings=settings)


def remember_session(sender, request, user, **kwargs):
    """user_logged_in receiver: record the new session key."""
    key = getattr(getattr(request, "session", None), "session_key", None)
    profile = _profile(user) if key else None
    if not profile:
        return
    keys = [k for k in (profile.system_settings or {}).get(KEY, []) if k != key] if isinstance(profile.system_settings, dict) else []
    _save_keys(profile, keys + [key])


def user_sessions(user):
    """Active Session rows that belong to this user."""
    now = timezone.now()
    uid = str(user.pk)
    profile = _profile(user)
    stored = profile.system_settings.get(KEY) if profile and isinstance(profile.system_settings, dict) else None
    if stored is None:
        # One-time seed for sessions that started before keys were recorded.
        rows = [s for s in Session.objects.filter(expire_date__gte=now).iterator() if s.get_decoded().get("_auth_user_id") == uid]
        if profile:
            _save_keys(profile, [s.session_key for s in rows])
        return rows
    rows = [s for s in Session.objects.filter(session_key__in=stored, expire_date__gte=now) if s.get_decoded().get("_auth_user_id") == uid]
    live = [s.session_key for s in rows]
    if profile and live != stored:
        _save_keys(profile, live)
    return rows
