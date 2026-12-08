"""
Weekender FastAPI Backend
==========================

REST API for the Weekender multi-agent system.

  POST /search         -> one JSON response when everything is done
  POST /search/stream  -> NDJSON: one JSON event per line as each source lands
                          (Ticketmaster / Places in ~2s, Claude-merged web
                          results a few seconds later)
"""

import json
import os
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

# Import the runner
from runner import (
    CityNotFound,
    collect,
    get_weekend_dates,
    iter_search,
    resolve_search,
    run_pipeline,
)
from quota import client_ip, google_budget, search_limiter

app = FastAPI(
    title="Weekender API",
    description="Multi-agent weekend activity search",
    version="1.1.0"
)

# Allow CORS for frontend. Starlette does not expand wildcards inside
# allow_origins, so Vercel preview URLs need the regex.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:4173",
        "http://localhost:3000",
        "https://weekenderapp.xyz",
        "https://www.weekenderapp.xyz",
    ],
    allow_origin_regex=r"https://weekender[-a-z0-9]*\.vercel\.app",
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Retry-After"],
)


class SearchRequest(BaseModel):
    city: str = Field(..., min_length=2, max_length=80)
    weekend: Literal["this", "next", "two-weeks"] = "this"
    start_date: Optional[str] = None  # YYYY-MM-DD; with end_date overrides `weekend`
    end_date: Optional[str] = None


class SearchResponse(BaseModel):
    city: str
    start_date: str
    end_date: str
    concerts: list
    dining: list
    events: list
    locations: list
    errors: list
    timings_ms: dict = {}


def _check_rate_limit(request: Request) -> None:
    allowed, retry_after = search_limiter.check(client_ip(request.headers, request.client.host if request.client else None))
    if not allowed:
        minutes = max(1, round(retry_after / 60))
        raise HTTPException(
            status_code=429,
            detail=f"You're searching faster than we can keep up. Try again in about {minutes} minute{'s' if minutes > 1 else ''}.",
            headers={"Retry-After": str(retry_after)},
        )


def _resolve(req: SearchRequest) -> dict:
    try:
        return resolve_search(req.city, req.weekend, req.start_date, req.end_date, strict=True)
    except CityNotFound as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/")
async def root():
    return {"status": "ok", "service": "Weekender API"}


@app.get("/health")
async def health():
    return {"status": "healthy"}


@app.get("/cache-status")
def cache_status():
    """Check Redis cache status (caching is opt-in via CACHE_ENABLED)."""
    from cache import cache_enabled, get_redis, get_last_error
    if not cache_enabled():
        return {"enabled": False, "connected": False,
                "reason": "Caching is disabled (set CACHE_ENABLED=true to turn it on)"}
    client = get_redis()
    if client:
        try:
            client.ping()
            info = client.info("memory")
            return {
                "enabled": True,
                "connected": True,
                "memory_used": info.get("used_memory_human", "unknown")
            }
        except Exception as e:
            return {"enabled": True, "connected": False, "error": str(e)}
    redis_url_set = bool(os.getenv("REDIS_URL") or os.getenv("UPSTASH_REDIS_URL"))
    if redis_url_set:
        return {
            "enabled": True,
            "connected": False,
            "reason": "REDIS_URL is set but the connection failed",
            "error": get_last_error(),
        }
    return {"enabled": True, "connected": False, "reason": "No Redis URL configured"}


@app.get("/limits")
def limits():
    """Current abuse/cost guard settings (no secrets)."""
    return {
        "searches_per_ip": search_limiter.limit,
        "window_seconds": search_limiter.window,
        "google_places": google_budget.status(),
    }


@app.post("/search", response_model=SearchResponse)
def search_weekend(request: SearchRequest, http_request: Request):
    """
    Search for weekend activities in a city (blocking; see /search/stream).

    Declared as a plain ``def`` so FastAPI runs it in its threadpool; the
    pipeline is blocking (requests + thread pools) and would otherwise freeze
    the event loop, stalling /health and every other request.
    """
    _check_rate_limit(http_request)
    resolved = _resolve(request)
    try:
        events = []
        run_pipeline(resolved["city"], resolved["coords"], resolved["start_date"], resolved["end_date"], events.append)
        results = collect(events)
        return SearchResponse(
            city=results["city"],
            start_date=results["start_date"],
            end_date=results["end_date"],
            concerts=results["concerts"],
            dining=results["dining"],
            events=results["events"],
            locations=results["locations"],
            errors=results["errors"],
            timings_ms=results.get("timings_ms", {}),
        )
    except Exception as e:
        print(f"   /search failed: {type(e).__name__}: {e}")
        raise HTTPException(status_code=500, detail="Search failed. Please try again.")


@app.post("/search/stream")
def search_weekend_stream(request: SearchRequest, http_request: Request):
    """NDJSON stream of pipeline events (meta, section..., done).

    Validation and rate limiting happen before the stream starts, so errors
    come back as normal 400/429 JSON responses.
    """
    _check_rate_limit(http_request)
    resolved = _resolve(request)

    def lines():
        for event in iter_search(resolved["city"], resolved["coords"], resolved["start_date"], resolved["end_date"]):
            yield json.dumps(event, default=str) + "\n"

    return StreamingResponse(
        lines(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@app.get("/dates/{weekend}")
def get_dates(weekend: str):
    """Get the date range for a weekend option."""
    start, end = get_weekend_dates(weekend)
    return {"start_date": start, "end_date": end}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
