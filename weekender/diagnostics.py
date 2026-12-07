"""
Request-scoped error collection
================================

External-API helpers (Ticketmaster, Google Places, Parallel, Anthropic) used to
swallow failures and return empty lists, so /search reported ``errors: []``
even when a key was missing or expired.

``record_error`` lets those helpers report a problem without changing their
return types. The runner starts a collection per /search request
(``start_collection``) and merges whatever was recorded into the response's
``errors`` field. When no collection is active (CLI use, tests of a single
tool), ``record_error`` is a no-op.

The collector lives in a ContextVar. Worker threads must be started with
``submit_with_context`` so they share the request's collector.
"""

import contextvars
from typing import Callable, Dict, List, Optional

_collector: contextvars.ContextVar = contextvars.ContextVar("weekender_errors", default=None)


def start_collection() -> List[Dict[str, str]]:
    """Begin collecting errors for the current request. Returns the live list."""
    errors: List[Dict[str, str]] = []
    _collector.set(errors)
    return errors


def record_error(source: str, error_type: str, message: str) -> None:
    """Record a failed or unconfigured source (no-op if not collecting).

    error_type: "config" (missing key), "auth" (key rejected),
    "rate_limit", or "error".
    """
    errors = _collector.get()
    if errors is None:
        return
    errors.append({"source": source, "type": error_type, "message": message})


def classify_http_status(status_code: Optional[int]) -> str:
    """Map an HTTP status code to an error type."""
    if status_code in (401, 403):
        return "auth"
    if status_code == 429:
        return "rate_limit"
    return "error"


def record_request_exception(source: str, exc: Exception) -> None:
    """Record a requests exception, classifying auth / rate-limit failures."""
    # requests exceptions carry .response.status_code; Anthropic SDK errors carry .status_code
    status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    kind = classify_http_status(status)
    if status:
        message = f"HTTP {status} from {source}" + (" (model not found/retired?)" if status == 404 else "")
    else:
        message = f"{type(exc).__name__} calling {source}"
    record_error(source, kind, message)


def dedupe(errors: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Collapse repeats (e.g. 8 Google queries failing the same way) to one entry."""
    seen = set()
    unique = []
    for err in errors:
        key = (err.get("source"), err.get("type"), err.get("message"))
        if key not in seen:
            seen.add(key)
            unique.append(err)
    return unique


def submit_with_context(executor, fn: Callable, *args, **kwargs):
    """executor.submit(), but run in a copy of the current context."""
    ctx = contextvars.copy_context()
    return executor.submit(ctx.run, fn, *args, **kwargs)
