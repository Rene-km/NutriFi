"""Authentication and rate limiting for the NutriFi API."""

import hashlib
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from supabase import Client
from supabase_auth.errors import AuthError

logger = logging.getLogger("nutrifi.security")

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthUser:
    id: str
    email: str | None = None


class _TTLCache:
    """Tiny thread-safe TTL cache so every request doesn't hit Supabase Auth."""

    def __init__(self, ttl_seconds: float, max_size: int = 1024) -> None:
        self._ttl = ttl_seconds
        self._max_size = max_size
        self._items: dict[str, tuple[float, AuthUser]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> AuthUser | None:
        now = time.monotonic()
        with self._lock:
            entry = self._items.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if expires_at <= now:
                del self._items[key]
                return None
            return value

    def set(self, key: str, value: AuthUser) -> None:
        now = time.monotonic()
        with self._lock:
            if len(self._items) >= self._max_size:
                self._items = {k: v for k, v in self._items.items() if v[0] > now}
                if len(self._items) >= self._max_size:
                    self._items.clear()
            self._items[key] = (now + self._ttl, value)


def make_auth_dependency(
    supabase: Client, cache_ttl_seconds: float = 30.0
) -> Callable[..., AuthUser]:
    """Build a FastAPI dependency that validates a Supabase access token.

    The token is verified by Supabase Auth itself (``auth.get_user``), so this works
    regardless of the project's JWT signing algorithm and respects revoked sessions
    (within the cache TTL).
    """
    cache = _TTLCache(cache_ttl_seconds)

    def get_current_user(
        credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    ) -> AuthUser:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(
                status_code=401,
                detail="Missing bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )

        token = credentials.credentials
        # Key the cache on a hash so raw tokens never sit in memory as dict keys.
        cache_key = hashlib.sha256(token.encode()).hexdigest()
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        try:
            response = supabase.auth.get_user(token)
        except AuthError as exc:
            status = getattr(exc, "status", None)
            if isinstance(status, int) and status >= 500:
                logger.error("Supabase Auth unavailable: %s", exc)
                raise HTTPException(status_code=503, detail="Auth service unavailable")
            raise HTTPException(
                status_code=401,
                detail="Invalid or expired token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        except Exception:
            logger.exception("Unexpected error while verifying token")
            raise HTTPException(status_code=503, detail="Auth service unavailable")

        user = getattr(response, "user", None)
        if user is None or not getattr(user, "id", None):
            raise HTTPException(
                status_code=401,
                detail="Invalid or expired token",
                headers={"WWW-Authenticate": "Bearer"},
            )

        auth_user = AuthUser(id=str(user.id), email=getattr(user, "email", None))
        cache.set(cache_key, auth_user)
        return auth_user

    return get_current_user


class RateLimiter:
    """In-memory sliding-window limiter.

    State is per-process: with several workers/replicas each keeps its own counts,
    so the effective limit is ``limit * workers``. Swap for Redis if you scale out.
    """

    def __init__(self, limit: int, window_seconds: float, name: str = "default") -> None:
        self.limit = limit
        self.window = window_seconds
        self.name = name
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._last_sweep = time.monotonic()

    def check(self, key: str) -> None:
        """Record a hit for ``key`` or raise HTTP 429."""
        now = time.monotonic()
        cutoff = now - self.window
        with self._lock:
            self._sweep(now, cutoff)
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= self.limit:
                retry_after = max(1, int(hits[0] + self.window - now) + 1)
                raise HTTPException(
                    status_code=429,
                    detail="Rate limit exceeded. Please try again later.",
                    headers={"Retry-After": str(retry_after)},
                )
            hits.append(now)

    def _sweep(self, now: float, cutoff: float) -> None:
        # Drop idle keys now and then so memory can't grow without bound.
        if now - self._last_sweep < self.window:
            return
        self._last_sweep = now
        for key in [k for k, h in self._hits.items() if not h or h[-1] <= cutoff]:
            del self._hits[key]


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def ip_rate_limit(limiter: RateLimiter) -> Callable[[Request], None]:
    """Dependency that limits by client IP (runs before authentication)."""

    def dependency(request: Request) -> None:
        limiter.check(f"{limiter.name}:ip:{client_ip(request)}")

    return dependency


def user_rate_limit(
    limiter: RateLimiter, get_current_user: Callable[..., AuthUser]
) -> Callable[..., AuthUser]:
    """Dependency that authenticates, then limits by user id. Returns the user."""

    def dependency(user: AuthUser = Depends(get_current_user)) -> AuthUser:
        limiter.check(f"{limiter.name}:user:{user.id}")
        return user

    return dependency
