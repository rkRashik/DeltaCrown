"""INC-02: a Redis failure is a cache miss, never a 500."""
import pytest

from deltacrown.cache_backends import FailOpenRedisCache


@pytest.fixture
def dead_cache():
    # nothing listens on port 1, so every call fails to connect
    return FailOpenRedisCache('redis://127.0.0.1:1/0', {'OPTIONS': {'socket_connect_timeout': 0.2, 'socket_timeout': 0.2}})


def test_reads_and_writes_fail_open(dead_cache):
    assert dead_cache.get('k', 'fallback') == 'fallback'
    assert dead_cache.get_many(['a', 'b']) == {}
    dead_cache.set('k', 1)
    dead_cache.set_many({'a': 1})
    dead_cache.delete('k')
    assert dead_cache.add('lock', 1) is True  # a cache lock never blocks the action it guards
    assert dead_cache.has_key('k') is False
    assert dead_cache.get_or_set('k', 5) == 5


def test_incr_behaves_like_a_missing_key(dead_cache):
    with pytest.raises(ValueError):
        dead_cache.incr('counter')
