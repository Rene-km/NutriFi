from unittest.mock import patch

import pytest
from fastapi import HTTPException

import security
from security import AuthUser, RateLimiter, _TTLCache


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    c = Clock()
    with patch.object(security.time, "monotonic", c):
        yield c


def test_limiter_blocks_over_limit_then_recovers(clock):
    limiter = RateLimiter(2, 60)
    limiter.check("a")
    limiter.check("a")
    with pytest.raises(HTTPException) as exc:
        limiter.check("a")
    assert exc.value.status_code == 429
    assert 1 <= int(exc.value.headers["Retry-After"]) <= 61

    clock.now += 61  # window slides past the old hits
    limiter.check("a")


def test_limiter_tracks_keys_independently(clock):
    limiter = RateLimiter(1, 60)
    limiter.check("a")
    limiter.check("b")
    with pytest.raises(HTTPException):
        limiter.check("a")


def test_limiter_sweeps_idle_keys(clock):
    limiter = RateLimiter(5, 60)
    for i in range(50):
        limiter.check(f"user-{i}")
    clock.now += 200
    limiter.check("fresh")
    assert list(limiter._hits) == ["fresh"]


def test_ttl_cache_expires(clock):
    cache = _TTLCache(ttl_seconds=30)
    cache.set("k", AuthUser(id="u"))
    assert cache.get("k") == AuthUser(id="u")
    clock.now += 31
    assert cache.get("k") is None


def test_ttl_cache_is_bounded(clock):
    cache = _TTLCache(ttl_seconds=30, max_size=3)
    for i in range(10):
        cache.set(str(i), AuthUser(id=str(i)))
    assert len(cache._items) <= 3
