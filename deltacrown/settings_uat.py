"""Owner acceptance (UAT) environment: a private, disposable copy of OwnLobby on this laptop.

Never production: it refuses any database that is not LOCAL and named ``ownlobby_uat_test``. Sign-in emails are
written to a local folder (read them at /__uat__/inbox/) instead of being sent, and every request needs the
UAT access key, so a phone on the same Wi-Fi can use it while nobody else can. Real Google sign-in and real
email delivery are NOT exercised here; test them separately with authorized accounts.
"""
import os

os.environ["DISABLE_INPROCESS_MATCH_REMINDER"] = "1"
from .settings_test import *  # noqa: E402,F401,F403
from django.core.exceptions import ImproperlyConfigured  # noqa: E402

_db = DATABASES["default"]
if _db.get("HOST") not in {"localhost", "127.0.0.1", "::1"} or _db.get("NAME") != "ownlobby_uat_test":
    raise ImproperlyConfigured("OwnLobby UAT requires a LOCAL disposable database named ownlobby_uat_test.")
UAT_ACCESS_KEY = os.environ.get("UAT_ACCESS_KEY", "")
if len(UAT_ACCESS_KEY) < 6:
    raise ImproperlyConfigured("UAT_ACCESS_KEY is missing. Start the environment with ops/uat/uat.ps1.")

UAT_MODE = True
UAT_DIR = BASE_DIR / "Documents/CommunityLaunch/uat"
UAT_OUTBOX = UAT_DIR / "outbox"
EMAIL_BACKEND = "apps.common.uat.FileEmailBackend"
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = "cache+memory://"
CELERY_TASK_ALWAYS_EAGER = True
MEDIA_ROOT = BASE_DIR / "Artifacts/uat/media"
STATIC_ROOT = BASE_DIR / "Artifacts/ownlobby/collected-static"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False  # plain http on the home network
CSRF_COOKIE_SECURE = False
ALLOWED_HOSTS = ["*"]  # phones reach the laptop by its LAN address; the access key is the protection
ROOT_URLCONF = "deltacrown.urls_uat"
MIDDLEWARE = ["apps.common.uat.AccessKeyMiddleware"] + [
    m for m in MIDDLEWARE if m != "deltacrown.middleware.media_proxy.MediaProxyMiddleware"]

# Unhashed static files must be revalidated on every load; a year-long max-age left phones on stale CSS.
WHITENOISE_MAX_AGE = 0
