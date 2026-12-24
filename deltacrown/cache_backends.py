"""Redis cache that fails open: a Redis error (quota, timeout, outage) is logged and treated as a
cache miss instead of becoming a 500 on every page that reads the cache (INC-02)."""
import logging

from django.core.cache.backends.redis import RedisCache, RedisCacheClient
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

# What each client call returns when Redis is unavailable. add() reports success so a
# cache-based lock never blocks the action it guards; incr() behaves like a missing key.
_FALLBACK = {
    'get': lambda key, default: default,
    'get_many': lambda keys: {},
    'set': lambda *a, **k: None,
    'set_many': lambda *a, **k: [],
    'add': lambda *a, **k: True,
    'touch': lambda *a, **k: False,
    'delete': lambda *a, **k: False,
    'delete_many': lambda *a, **k: None,
    'has_key': lambda *a, **k: False,
    'clear': lambda *a, **k: False,
}


class FailOpenRedisCacheClient(RedisCacheClient):
    pass


def _wrap(name, fallback):
    method = getattr(RedisCacheClient, name)

    def safe(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except RedisError as exc:
            logger.warning('cache %s failed open: %s', name, exc.__class__.__name__)
            return fallback(*args, **kwargs)

    safe.__name__ = name
    return safe


for _name, _fallback in _FALLBACK.items():
    setattr(FailOpenRedisCacheClient, _name, _wrap(_name, _fallback))


def _incr(self, key, delta):
    try:
        return RedisCacheClient.incr(self, key, delta)
    except RedisError as exc:
        logger.warning('cache incr failed open: %s', exc.__class__.__name__)
        raise ValueError(f"Key '{key}' not found (cache unavailable)") from exc


FailOpenRedisCacheClient.incr = _incr


class FailOpenRedisCache(RedisCache):
    def __init__(self, server, params):
        super().__init__(server, params)
        self._class = FailOpenRedisCacheClient
