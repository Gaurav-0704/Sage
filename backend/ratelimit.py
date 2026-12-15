"""In-process rate limiting.

Sliding-window counters kept in memory. That matches how Sage runs (one
uvicorn worker per container); counters reset on restart, and a multi-worker
or multi-replica deploy would need a shared store (e.g. Redis) instead.

Limits (all env-configurable, read at call time):

Login / password reset (always on):
  LOGIN_MAX_FAILURES      failed attempts per IP and per email   (default 10)
  LOGIN_WINDOW_SECONDS    window for the above                    (default 900)
  RESET_MAX_FAILURES      wrong reset codes per email before lockout (default 5)

AI endpoints (demo mode only, since demo credentials are public):
  AI_DEMO_PER_VISITOR_PER_HOUR   per client IP   (default 10)
  AI_DEMO_GLOBAL_PER_DAY         whole instance, rolling 24h (default 100)
"""

import math
import os
import threading
import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request

from demo_mode import demo_mode_enabled


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, default)))
    except ValueError:
        return default


class SlidingWindow:
    """Thread-safe sliding-window counter keyed by string."""

    def __init__(self) -> None:
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, window: float, now: float) -> deque:
        q = self._hits[key]
        while q and q[0] <= now - window:
            q.popleft()
        return q

    def count(self, key: str, window: float, now: float | None = None) -> int:
        now = time.monotonic() if now is None else now
        with self._lock:
            return len(self._prune(key, window, now))

    def retry_after(self, key: str, window: float, now: float | None = None) -> int:
        """Seconds until the oldest hit in the window expires."""
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._prune(key, window, now)
            return max(1, math.ceil(q[0] + window - now)) if q else 0

    def add(self, key: str, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            self._hits[key].append(now)

    def clear(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def reset_all(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = SlidingWindow()


def client_ip(request: Request) -> str:
    """Best-effort client IP.

    In production Sage sits behind Railway's proxy, which appends the real
    client address to X-Forwarded-For, so the right-most entry is trusted
    (left-most entries are client-supplied and spoofable). Elsewhere, use the
    socket peer address.
    """
    import auth  # local: auth reads env at import time
    if auth.is_production():
        xff = request.headers.get("x-forwarded-for", "")
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        if parts:
            return parts[-1]
    return request.client.host if request.client else "unknown"


def _too_many(detail: str, retry_after: int) -> HTTPException:
    return HTTPException(status_code=429, detail=detail,
                         headers={"Retry-After": str(retry_after)})


# ---------------- Login / reset ---------------- #

def _login_cfg() -> tuple[int, int]:
    return _env_int("LOGIN_MAX_FAILURES", 10), _env_int("LOGIN_WINDOW_SECONDS", 900)


def check_login_allowed(ip: str, email: str) -> None:
    """Raise 429 if this IP or this email has too many recent failures."""
    max_fail, window = _login_cfg()
    for key in (f"login:ip:{ip}", f"login:email:{email.strip().lower()}"):
        if limiter.count(key, window) >= max_fail:
            raise _too_many("Too many failed sign-in attempts. Try again later.",
                            limiter.retry_after(key, window))


def record_login_failure(ip: str, email: str) -> None:
    limiter.add(f"login:ip:{ip}")
    limiter.add(f"login:email:{email.strip().lower()}")


def record_login_success(email: str) -> None:
    limiter.clear(f"login:email:{email.strip().lower()}")


def check_reset_allowed(ip: str, email: str) -> None:
    """Guess limit for the 6-digit reset code (1e6 space): per email and per IP."""
    _, window = _login_cfg()
    max_fail = _env_int("RESET_MAX_FAILURES", 5)
    for key in (f"reset:email:{email.strip().lower()}", f"reset:ip:{ip}"):
        if limiter.count(key, window) >= max_fail:
            raise _too_many("Too many wrong codes. Request a new code later.",
                            limiter.retry_after(key, window))


def record_reset_failure(ip: str, email: str) -> None:
    limiter.add(f"reset:email:{email.strip().lower()}")
    limiter.add(f"reset:ip:{ip}")


# ---------------- AI (demo mode) ---------------- #

def check_ai_quota(request: Request) -> None:
    """In demo mode, cap AI calls per visitor per hour and per instance per day.

    Both limits are checked before either is recorded, so a refused call
    doesn't use up quota. Outside demo mode this is a no-op.
    """
    if not demo_mode_enabled():
        return
    per_visitor = _env_int("AI_DEMO_PER_VISITOR_PER_HOUR", 10)
    global_day = _env_int("AI_DEMO_GLOBAL_PER_DAY", 100)
    v_key, g_key = f"ai:ip:{client_ip(request)}", "ai:global"
    if limiter.count(g_key, 86400) >= global_day:
        raise _too_many("The demo's AI assistant has reached today's limit. "
                        "Try again tomorrow.", limiter.retry_after(g_key, 86400))
    if limiter.count(v_key, 3600) >= per_visitor:
        raise _too_many("You've reached the demo's hourly AI limit. Try again later.",
                        limiter.retry_after(v_key, 3600))
    limiter.add(v_key)
    limiter.add(g_key)


def ai_quota_dependency(owner_dep):
    """Build a dependency that authenticates first, then spends AI quota, so
    unauthenticated requests can't drain the shared daily cap."""
    def _dep(request: Request, _owner=Depends(owner_dep)) -> None:
        check_ai_quota(request)
    return _dep
