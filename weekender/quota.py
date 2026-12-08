"""
Abuse and cost guards
=====================

Two in-memory guards (the API runs as a single Render instance, so process
memory is enough; both reset on restart/redeploy):

* ``RateLimiter`` - per-client sliding window for /search. Generous by
  default (30 searches per IP per 10 minutes) so normal browsing never
  trips it; it only stops scripts hammering the paid APIs.
* ``DailyBudget`` - a global daily cap on paid upstream calls (Google
  Places). When the cap is reached, Google is skipped and the search still
  returns Ticketmaster / Parallel results, with a clear ``errors`` entry.

Tunable via env vars (no redeploy of code needed, just change the value):
  RATE_LIMIT_SEARCHES         default 30
  RATE_LIMIT_WINDOW_SECONDS   default 600
  GOOGLE_DAILY_CALL_CAP       default 1000 Text Search calls/day (UTC);
                              0 disables the cap
"""

import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Deque, Dict, Optional, Tuple


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


class RateLimiter:
    def __init__(self, limit: int, window_seconds: int):
        self.limit = limit
        self.window = window_seconds
        self._hits: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str, now: Optional[float] = None) -> Tuple[bool, int]:
        """Record a hit for ``key``. Returns (allowed, retry_after_seconds)."""
        if self.limit <= 0:
            return True, 0
        now = time.time() if now is None else now
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                retry_after = int(hits[0] + self.window - now) + 1
                return False, max(retry_after, 1)
            hits.append(now)
            # Keep memory bounded: drop idle clients occasionally
            if len(self._hits) > 5000:
                cutoff = now - self.window
                for k in [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]:
                    del self._hits[k]
            return True, 0

    def reset(self):
        with self._lock:
            self._hits.clear()


class DailyBudget:
    def __init__(self, cap: int):
        self.cap = cap
        self._day = None
        self._used = 0
        self._lock = threading.Lock()

    def _today(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def try_consume(self, n: int = 1) -> bool:
        """Reserve ``n`` calls. False (nothing reserved) if it would exceed the cap."""
        if self.cap <= 0:
            return True
        with self._lock:
            today = self._today()
            if self._day != today:
                self._day, self._used = today, 0
            if self._used + n > self.cap:
                return False
            self._used += n
            return True

    def status(self) -> dict:
        with self._lock:
            used = self._used if self._day == self._today() else 0
        return {"used_today": used, "daily_cap": self.cap or None}

    def reset(self):
        with self._lock:
            self._day, self._used = None, 0


search_limiter = RateLimiter(
    _env_int("RATE_LIMIT_SEARCHES", 30),
    _env_int("RATE_LIMIT_WINDOW_SECONDS", 600),
)
google_budget = DailyBudget(_env_int("GOOGLE_DAILY_CALL_CAP", 1000))


def client_ip(headers, fallback: Optional[str]) -> str:
    """Best-effort client IP behind Render's proxy."""
    for name in ("true-client-ip", "cf-connecting-ip"):
        value = headers.get(name)
        if value:
            return value.strip()
    forwarded = headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return fallback or "unknown"
