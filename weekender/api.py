"""
Weekender FastAPI Backend
==========================

REST API for the Weekender multi-agent system.
Exposes endpoints for searching weekend activities.
"""

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Literal, Optional
import os

# Import the runner
from runner import run_all_agents, get_weekend_dates

app = FastAPI(
    title="Weekender API",
    description="Multi-agent weekend activity search",
    version="1.0.0"
)

# Allow CORS for frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:3000",
        "https://weekenderapp.xyz",
        "https://*.vercel.app"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class SearchRequest(BaseModel):
    city: str
    weekend: Literal["this", "next", "two-weeks"] = "this"
    start_date: Optional[str] = None  # YYYY-MM-DD for custom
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


@app.get("/")
async def root():
    return {"status": "ok", "service": "Weekender API"}


@app.get("/health")
async def health():
    return {"status": "healthy"}


@app.get("/cache-status")
def cache_status():
    """Check Redis cache connection status."""
    from cache import get_redis, get_last_error
    client = get_redis()
    if client:
        try:
            client.ping()
            info = client.info("memory")
            return {
                "connected": True,
                "memory_used": info.get("used_memory_human", "unknown")
            }
        except Exception as e:
            return {"connected": False, "error": str(e)}
    redis_url_set = bool(os.getenv("REDIS_URL") or os.getenv("UPSTASH_REDIS_URL"))
    if redis_url_set:
        return {
            "connected": False,
            "reason": "REDIS_URL is set but the connection failed",
            "error": get_last_error(),
        }
    return {"connected": False, "reason": "No Redis URL configured"}


@app.post("/search", response_model=SearchResponse)
def search_weekend(request: SearchRequest):
    """
    Search for weekend activities in a city.

    Declared as a plain ``def`` so FastAPI runs it in its threadpool; the
    pipeline is blocking (requests + thread pools) and would otherwise freeze
    the event loop, stalling /health and every other request for ~5-13s.

    - **city**: City name (e.g., "San Francisco", "Austin")
    - **weekend**: "this", "next", or "two-weeks"
    """
    try:
        # Run the multi-agent pipeline
        results = run_all_agents(
            city=request.city,
            weekend=request.weekend
        )

        return SearchResponse(
            city=results["city"],
            start_date=results["start_date"],
            end_date=results["end_date"],
            concerts=results["concerts"],
            dining=results["dining"],
            events=results["events"],
            locations=results["locations"],
            errors=results["errors"]
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/dates/{weekend}")
def get_dates(weekend: str):
    """Get the date range for a weekend option."""
    start, end = get_weekend_dates(weekend)
    return {"start_date": start, "end_date": end}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
