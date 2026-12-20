"""Fail-closed database and integration isolation (OL-ISO-01).

Hosted databases are reachable only from the production runtime (Render sets ``RENDER``). Everywhere else
(laptops, pytest, CI, scripts, agents) the connection is refused *before* a socket is opened. The single
escape hatch for deliberate read-only ops work is ``OWNLOBBY_ALLOW_HOSTED_DB=<exact host>``; it is never
honoured in a test, CI or QA context. Pure functions: no Django import, so tests need no database.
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
    "GEMINI_", "RIOT_", "STEAM_", "REDIS_", "CELERY_BROKER", "SMTP_", "MEDIA_PUBLIC_", "MEDIA_PRIVATE_", "OWNLOBBY_ALLOW_HOSTED_DB",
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
    return bool(
        env.get("CI") or env.get("GITHUB_ACTIONS") or env.get("PYTEST_CURRENT_TEST")
        or "pytest" in modules or "test" in argv
        or any(m in settings.rsplit(".", 1)[-1] for m in _TEST_MARKERS)
    )


_READ_FIRST = {"select", "show", "explain", "begin", "commit", "rollback", "savepoint", "release", "set", "reset", "start", "end"}
_WRITE_WORDS = re.compile(r"\b(insert|update|delete|merge|truncate|drop|alter|create|grant|revoke|copy|call|do|vacuum)\b", re.I)


def assert_read_only_sql(sql) -> None:
    """Raise HostedDatabaseRefused unless ``sql`` is a read statement (hosted override sessions)."""
    text = re.sub(r"--[^\n]*|/\*.*?\*/", " ", str(sql), flags=re.S).strip().lower()
    first = text.split(None, 1)[0] if text else ""
    if first not in _READ_FIRST and first != "with":
        raise HostedDatabaseRefused("Hosted database override is read-only; refused statement: %s" % first)
    if first in ("select", "with", "explain") and _WRITE_WORDS.search(re.sub(r"'[^']*'", "''", text)):
        raise HostedDatabaseRefused("Hosted database override is read-only; write keyword in query")


def check_connection(host, name="", env=None, argv=None, modules=None):
    """Raise HostedDatabaseRefused unless connecting to ``host`` is safe; returns 'read_only' for an override."""
    env = os.environ if env is None else env
    if is_local_host(host):
        return
    testing = is_test_context(env, argv, modules)
    if env.get("RENDER") and not testing:
        return
    allowed = (env.get("OWNLOBBY_ALLOW_HOSTED_DB") or "").strip().lower()
    if allowed and allowed == str(host).strip().lower() and not testing:
        sys.stderr.write(f"[db-guard] hosted database override active for {host}: read-only\n")
        return "read_only"
    where = "a test/CI/QA context" if testing else "a non-production environment"
    raise HostedDatabaseRefused(
        f"Refusing to connect to hosted database host {host!r} from {where}. Use the local Postgres "
        "(ops/docker-compose.test.yml). Deliberate read-only ops work outside tests: set "
        "OWNLOBBY_ALLOW_HOSTED_DB to the exact host."
    )


def scrub_integration_env(env=None) -> list[str]:
    """Drop real provider credentials from ``env`` for test runs; returns the removed names."""
    env = os.environ if env is None else env
    removed = [k for k in list(env) if k.startswith(SCRUB_PREFIXES)]
    for k in removed:
        del env[k]
    return removed
