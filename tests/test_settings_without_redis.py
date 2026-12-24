"""Production settings without REDIS_URL must not point anything at a localhost Redis.

Render runs one Daphne process with no Celery worker; when the Redis quota is gone the
operator removes REDIS_URL and the site keeps working on in-process memory.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

PROBE = (
    "import json, django; django.setup(); from django.conf import settings as s; "
    "print(json.dumps([s.CACHES['default']['BACKEND'], s.CHANNEL_LAYERS['default']['BACKEND'], "
    "s.CELERY_BROKER_URL, s.CELERY_RESULT_BACKEND, s.SESSION_ENGINE]))"
)


def _load(redis_url, **extra):
    # Clean environment: the test run's own settings set variables a production process never sees.
    env = {k: v for k, v in os.environ.items() if k.upper() in {"PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE"}}
    env.update({
        "COMPETITION_APP_ENABLED": "1", "GOOGLE_CLIENT_ID": "probe", "DISABLE_INPROCESS_MATCH_REMINDER": "1",
        "DJANGO_SETTINGS_MODULE": "deltacrown.settings", "DJANGO_DEBUG": "0", "RENDER": "1",
        "DJANGO_SECRET_KEY": "probe-" + "x" * 50, "DATABASE_URL": "postgresql://u:p@127.0.0.1:5432/probe",
        "ALLOWED_HOSTS": "example.test",
    })
    if redis_url:
        env["REDIS_URL"] = redis_url
    env.update(extra)
    out = subprocess.run([sys.executable, "-c", PROBE], env=env, cwd=Path(__file__).resolve().parents[1],
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_production_without_redis_uses_process_memory():
    cache, channels, broker, results, sessions = _load("")
    assert cache.endswith("LocMemCache")
    assert channels == "channels.layers.InMemoryChannelLayer"
    assert (broker, results) == ("memory://", "cache+memory://")
    assert sessions == "django.contrib.sessions.backends.db"


def test_production_with_redis_keeps_redis_for_cache_and_tasks():
    cache, channels, broker, _, _ = _load("redis://cache.example.test:6379")
    assert cache == "deltacrown.cache_backends.FailOpenRedisCache"
    # one web process: websockets stay in memory unless USE_REDIS_CHANNELS=1 (the layer's polling burned the quota)
    assert channels == "channels.layers.InMemoryChannelLayer"
    assert broker.startswith("redis://cache.example.test")


def test_redis_channel_layer_is_opt_in():
    _, channels, _, _, _ = _load("redis://cache.example.test:6379", USE_REDIS_CHANNELS="1")
    assert channels == "channels_redis.core.RedisChannelLayer"


def test_redis_disabled_switch_ignores_saved_url():
    cache, channels, broker, _, _ = _load("redis://cache.example.test:6379", REDIS_DISABLED="1")
    assert cache.endswith("LocMemCache")
    assert channels == "channels.layers.InMemoryChannelLayer"
    assert broker == "memory://"
