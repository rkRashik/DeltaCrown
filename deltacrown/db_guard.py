"""Fail-closed database and integration isolation (OL-ISO-01).

Hosted databases are reachable only from the production runtime (Render sets ``RENDER``). Everywhere else
(laptops, pytest, CI, scripts, agents) the connection is refused *before* a socket is opened. There is no
override: hosted databases are reached only from the Render runtime. Pure functions: no Django import, so tests need no database.
"""
from __future__ import annotations

import os
import re
import sys

LOCAL_HOSTS = frozenset({"", "localhost", "127.0.0.1", "::1", "db", "postgres", "host.docker.internal"})
_TEST_MARKERS = ("test", "qa", "uat", "smoke")
# Credentials for real providers: a test run must never see them.
SCRUB_PREFIXES = (
    "SUPABASE_", "CLOUDINARY", "AWS_", "S3_", "EMAIL_HOST", "RESEND_", "DISCORD_", "SENTRY_", "GOOGLE_",
    "GEMINI_", "RIOT_", "STEAM_", "REDIS_", "CELERY_BROKER", "SMTP_", "MEDIA_PUBLIC_", "MEDIA_PRIVATE_",
    # legacy / project-specific names
    "DeltaCrown", "EPIC_", "NEON_", "R2_", "CLOUDFLARE_", "DB_HOST", "DB_USER", "DB_PASSWORD", "DB_NAME", "DB_PORT",
    "DATABASE_URL_AUDIT", "OWNLOBBY_MEDIA_MODE", "MEDIA_STORAGE_VERIFIED", "MEDIA_RESTORE_VERIFIED",
    "MEDIA_LEGACY_PRIVACY_VERIFIED", "ENABLE_PAYMENT_GATEWAY",
)


class HostedDatabaseRefused(RuntimeError):
    """Raised instead of connecting to a non-local database outside production."""


def is_local_host(host: str | None) -> bool:
    host = (host or "").strip().lower()
    return host in LOCAL_HOSTS or host.startswith("/")  # unix socket directory


def is_test_context(env=None, argv=None, modules=None) -> bool:
    env = os.environ if env is None else env
    argv = sys.argv if argv is None else argv
    modules = sys.modules if modules is None else modules
    settings = env.get("DJANGO_SETTINGS_MODULE", "").lower()
    # Render's build sets CI=true: with RENDER set, the bare CI flag is a production build, not a test.
    return bool(
        env.get("GITHUB_ACTIONS") or (env.get("CI") and not env.get("RENDER")) or env.get("PYTEST_CURRENT_TEST")
        or "pytest" in modules or "test" in argv
        or any(m in settings.rsplit(".", 1)[-1] for m in _TEST_MARKERS)
    )


def check_connection(host, name="", env=None, argv=None, modules=None) -> None:
    """Raise HostedDatabaseRefused unless connecting to ``host`` is safe in this process."""
    env = os.environ if env is None else env
    if is_local_host(host):
        return
    testing = is_test_context(env, argv, modules)
    if env.get("RENDER") and not testing:
        return
    where = "a test/CI/QA context" if testing else "a non-production environment"
    raise HostedDatabaseRefused(
        f"Refusing to connect to hosted database host {host!r} from {where}. Use the local Postgres "
        "(ops/docker-compose.test.yml); see .env.example."
    )


def scrub_integration_env(env=None) -> list[str]:
    """Drop real provider credentials from ``env`` (tests and local development); returns the removed names."""
    env = os.environ if env is None else env
    removed = [k for k in list(env) if k.startswith(SCRUB_PREFIXES)]
    for k in removed:
        del env[k]
    return removed
