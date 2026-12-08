"""
Redis Cache for Weekender
==========================

Caches API responses to avoid redundant calls and failures.
TTL: 3 days

Caching is OFF by default (CACHE_ENABLED unset/false): every search hits the
APIs live. Set CACHE_ENABLED=true (plus REDIS_URL) to turn it back on; no code
change needed.

Supports:
- Upstash Redis (via REDIS_URL env var)
- Local Redis (localhost:6379 fallback)
"""

import os
import time
import json
import redis
import hashlib
from typing import Any, Optional
from datetime import timedelta

# Redis connection
_redis_client = None
_connection_attempted = False
_last_attempt = 0.0
_last_error = None

# If the first connection attempt fails (e.g. Redis briefly unavailable at boot),
# try again after this many seconds instead of disabling the cache until restart.
RETRY_AFTER_SECONDS = 60

CACHE_TTL = timedelta(days=3)


def cache_enabled() -> bool:
    """Caching is opt-in via CACHE_ENABLED=true/1/yes."""
    return os.getenv("CACHE_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


def get_redis() -> redis.Redis:
    """Get Redis client (lazy initialization)."""
    global _redis_client, _connection_attempted, _last_attempt, _last_error

    if not cache_enabled():
        return None

    if _connection_attempted:
        if _redis_client is not None or (time.time() - _last_attempt) < RETRY_AFTER_SECONDS:
            return _redis_client

    _connection_attempted = True
    _last_attempt = time.time()
    _last_error = None

    # Check for Upstash/cloud Redis URL first
    redis_url = os.getenv("REDIS_URL") or os.getenv("UPSTASH_REDIS_URL")

    try:
        if redis_url:
            # Cloud Redis (Upstash, etc.)
            _redis_client = redis.from_url(
                redis_url,
                decode_responses=True,
                socket_timeout=5,
                socket_connect_timeout=5
            )
            _redis_client.ping()
            print("   [Cache] Connected to cloud Redis")
        else:
            # Local Redis fallback
            _redis_client = redis.Redis(
                host='localhost',
                port=6379,
                db=0,
                decode_responses=True,
                socket_timeout=5,
                socket_connect_timeout=5
            )
            _redis_client.ping()
            print("   [Cache] Connected to local Redis")
    except (redis.ConnectionError, redis.TimeoutError) as e:
        print(f"   [Cache] Redis not available - caching disabled ({e})")
        _redis_client = None
        _last_error = str(e)
    except Exception as e:
        print(f"   [Cache] Redis error - caching disabled ({e})")
        _redis_client = None
        _last_error = str(e)

    return _redis_client


def _make_key(prefix: str, city: str, start_date: str = None, end_date: str = None) -> str:
    """Create a cache key."""
    parts = [prefix, city.lower().strip()]
    if start_date:
        parts.append(start_date)
    if end_date:
        parts.append(end_date)
    key_str = ":".join(parts)
    return f"weekender:{key_str}"


def get_cached(prefix: str, city: str, start_date: str = None, end_date: str = None) -> Optional[Any]:
    """Get cached data if available."""
    client = get_redis()
    if not client:
        return None

    key = _make_key(prefix, city, start_date, end_date)
    try:
        data = client.get(key)
        if data:
            print(f"   [Cache] HIT: {prefix} for {city}")
            return json.loads(data)
    except Exception as e:
        print(f"   [Cache] Error reading: {e}")
    return None


def set_cached(prefix: str, city: str, data: Any, start_date: str = None, end_date: str = None) -> bool:
    """Cache data with TTL."""
    client = get_redis()
    if not client:
        return False

    key = _make_key(prefix, city, start_date, end_date)
    try:
        client.setex(key, CACHE_TTL, json.dumps(data))
        print(f"   [Cache] SET: {prefix} for {city}")
        return True
    except Exception as e:
        print(f"   [Cache] Error writing: {e}")
        return False


def clear_cache(city: str = None) -> int:
    """Clear cache entries. If city provided, only clear that city."""
    client = get_redis()
    if not client:
        return 0

    try:
        if city:
            pattern = f"weekender:*:{city.lower()}:*"
        else:
            pattern = "weekender:*"

        keys = list(client.scan_iter(pattern))
        if keys:
            return client.delete(*keys)
        return 0
    except Exception as e:
        print(f"   [Cache] Error clearing: {e}")
        return 0


def get_last_error() -> Optional[str]:
    """Last Redis connection error (None if connected or never attempted)."""
    return _last_error
