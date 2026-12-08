"""
Parallel AI Web Search Module
==============================

Replaces Tavily for fast web search with pre-structured results.
Uses Parallel AI REST API (GA /v1/search, plus /v1/places/search for attractions).

Benefits:
- 4-5 second searches vs 30-55 seconds with Tavily
- Pre-structured excerpts (reduces Haiku parsing needs)
- 9-10 quality sources per search
- Source attribution included
"""

import os
import re
import requests
from datetime import datetime
from typing import List, Dict, Any, Optional, Set
from dotenv import load_dotenv

from diagnostics import record_error, record_request_exception

load_dotenv()

# Parallel AI API configuration
PARALLEL_API_KEY = os.getenv("PARALLEL_API_KEY")
PARALLEL_SEARCH_URL = "https://api.parallel.ai/v1/search"
PARALLEL_PLACES_URL = "https://api.parallel.ai/v1/places/search"
# "fast" ($1/1k, ~1s) is plenty for list pages that Haiku re-reads anyway;
# override with PARALLEL_SEARCH_MODE=basic|advanced if quality ever lags.
PARALLEL_SEARCH_MODE = os.getenv("PARALLEL_SEARCH_MODE", "fast")


def _api_key() -> Optional[str]:
    # Read at call time so a key added on Render applies without code changes
    return os.getenv("PARALLEL_API_KEY") or PARALLEL_API_KEY


def search_web(
    objective: str,
    search_queries: List[str],
    max_results: int = 10
) -> Dict[str, Any]:
    """
    Execute a Parallel AI web search (GA /v1/search).

    Args:
        objective: Natural language description of what to find
        search_queries: List of keyword search queries (1-6 words each)
        max_results: Maximum number of results (default 10)

    Returns:
        Dict with 'results' list containing structured excerpts
    """
    key = _api_key()
    if not key:
        print("   Warning: PARALLEL_API_KEY not set")
        record_error("Parallel AI web search", "config", "PARALLEL_API_KEY is not configured")
        return {"results": [], "error": "API key not configured"}

    try:
        # /v1 shape: search_queries required; max_results lives in advanced_settings
        payload = {
            "objective": objective,
            "search_queries": search_queries[:5],
            "mode": PARALLEL_SEARCH_MODE,
            "max_chars_total": 40000,
            "advanced_settings": {"max_results": max_results},
        }

        response = requests.post(
            PARALLEL_SEARCH_URL,
            headers={"Content-Type": "application/json", "x-api-key": key},
            json=payload,
            timeout=30
        )
        response.raise_for_status()
        return response.json()

    except requests.RequestException as e:
        record_request_exception("Parallel AI web search", e)
        status = getattr(getattr(e, "response", None), "status_code", None)
        print(f"   Warning: Parallel search error: {type(e).__name__} (HTTP {status})")
        return {"results": [], "error": str(e)}
    except Exception as e:
        record_error("Parallel AI web search", "error", f"{type(e).__name__}: unexpected response")
        print(f"   Warning: Parallel search error: {e}")
        return {"results": [], "error": str(e)}


def search_places(
    query: str,
    location: str,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    max_results: int = 20,
    mode: str = "fast",
) -> List[Dict[str, Any]]:
    """Parallel Places API: places matching ``query`` in ``location`` ($1/1k in fast mode)."""
    key = _api_key()
    if not key:
        record_error("Parallel Places", "config", "PARALLEL_API_KEY is not configured")
        return []
    body: Dict[str, Any] = {
        "query": query,
        "location": location,
        "mode": mode,
        "advanced_settings": {"max_results": max_results},
    }
    if latitude is not None and longitude is not None:
        body["latitude"], body["longitude"] = latitude, longitude
    try:
        response = requests.post(
            PARALLEL_PLACES_URL,
            headers={"Content-Type": "application/json", "x-api-key": key},
            json=body,
            timeout=20,
        )
        response.raise_for_status()
        return response.json().get("results", []) or []
    except requests.RequestException as e:
        record_request_exception("Parallel Places", e)
        status = getattr(getattr(e, "response", None), "status_code", None)
        print(f"   Warning: Parallel Places error for '{query}': {type(e).__name__} (HTTP {status})")
        return []
    except ValueError:
        record_error("Parallel Places", "error", "Unexpected (non-JSON) response")
        return []


def search_restaurants(city: str, neighborhoods: List[str] = None) -> List[Dict[str, Any]]:
    """
    Search for restaurant recommendations.

    Returns list of structured results with:
    - title, url, excerpts, source
    """
    neighborhoods = neighborhoods or []
    hood_str = f" in {', '.join(neighborhoods[:3])}" if neighborhoods else ""

    objective = f"Find the best restaurants in {city}{hood_str} - hidden gems, local favorites, new openings, best dining experiences. Focus on quality restaurants that locals recommend."

    queries = [
        f"best restaurants {city} {datetime.now().year}",
        f"hidden gem restaurants {city} locals",
        f"new restaurant openings {city}",
        f"best dining {city} Eater"
    ]

    result = search_web(objective, queries)
    return _format_results(result, "restaurants")


def search_events(city: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
    """
    Search for local events.

    Returns list of structured results with event info.
    """
    objective = f"Find events, festivals, and things to do in {city} between {start_date} and {end_date}. Focus on local events, festivals, art shows, family activities."

    queries = [
        f"events {city} {start_date} weekend",
        f"things to do {city} this weekend",
        f"festivals {city} {start_date[:7]}",
        f"local events {city} Eventbrite"
    ]

    result = search_web(objective, queries)
    return _format_results(result, "events")


def search_locations(city: str) -> List[Dict[str, Any]]:
    """
    Search for hidden gems and local attractions.

    Returns list of structured results with location info.
    """
    objective = f"Find interesting things to do, attractions, and hidden gems in {city} - local favorites, unique spots, must-see places that tourists miss."

    queries = [
        f"hidden gems {city} locals only",
        f"best things to do {city} {datetime.now().year}",
        f"unique attractions {city}",
        f"{city} off beaten path"
    ]

    result = search_web(objective, queries)
    return _format_results(result, "locations")


def search_concerts(city: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
    """
    Search for concerts and live music.

    Returns list of structured results with concert info.
    """
    objective = f"Find concerts, live music, and shows in {city} between {start_date} and {end_date}. Include indie venues, local bands, and major concerts."

    queries = [
        f"concerts {city} {start_date} site:songkick.com",
        f"live music {city} {start_date[:7]}",
        f"shows {city} bandsintown",
        f"concerts {city} this weekend"
    ]

    result = search_web(objective, queries)
    return _format_results(result, "concerts")


def _format_results(result: Dict[str, Any], result_type: str) -> List[Dict[str, Any]]:
    """
    Format Parallel AI results into structured output.

    Each result contains:
    - url: Source URL
    - title: Page title
    - source: Identified source (eater, reddit, timeout, etc.)
    - excerpts: List of relevant content excerpts
    - publish_date: Date if available
    """
    formatted = []

    for item in result.get("results", []):
        url = item.get("url", "")
        source = _identify_source(url)

        formatted.append({
            "url": url,
            "title": item.get("title", ""),
            "source": source,
            "excerpts": item.get("excerpts", []),
            "publish_date": item.get("publish_date"),
            "type": result_type
        })

    return formatted


def _identify_source(url: str) -> str:
    """Identify the source type from URL."""
    url_lower = url.lower()

    source_patterns = {
        "eater": "eater.com",
        "reddit": "reddit.com",
        "timeout": "timeout.com",
        "eventbrite": "eventbrite.com",
        "yelp": "yelp.com",
        "tripadvisor": "tripadvisor.com",
        "atlas_obscura": "atlasobscura.com",
        "songkick": "songkick.com",
        "bandsintown": "bandsintown.com",
        "seatgeek": "seatgeek.com",
        "infatuation": "theinfatuation.com",
        "conde_nast": "cntraveler.com",
        "travel_leisure": "travelandleisure.com",
    }

    for source_name, domain in source_patterns.items():
        if domain in url_lower:
            return source_name

    return "web"


def get_page_contents(results: List[Dict[str, Any]]) -> List[str]:
    """
    Convert Parallel results to page content format for aggregation.

    This maintains compatibility with existing aggregation tools
    that expect raw page content strings.
    """
    page_contents = []

    for result in results:
        source = result.get("source", "web")
        url = result.get("url", "")
        title = result.get("title", "")
        excerpts = result.get("excerpts", [])

        # Build content string from excerpts
        content_parts = [
            f"SOURCE: {source}",
            f"URL: {url}",
            f"TITLE: {title}",
            ""
        ]

        for excerpt in excerpts:
            content_parts.append(excerpt)
            content_parts.append("")

        page_contents.append("\n".join(content_parts))

    return page_contents


def discover_venues(city: str, max_venues: int = 5) -> List[str]:
    """
    Discover indie/small concert venues for any city.

    Searches for specific venue lists using Parallel AI.

    Args:
        city: City name to discover venues for
        max_venues: Maximum number of venues to return

    Returns:
        List of venue names discovered for the city
    """
    objective = f"Find a list of specific venue names for live music and concerts in {city}. I need actual venue names like The Fillmore, Bottom of the Hill, The Independent, etc."

    queries = [
        f"list of concert venues {city}",
        f"best live music venues {city} names",
        f"indie rock venues {city}",
        f"small concert halls {city}"
    ]

    result = search_web(objective, queries, max_results=10)

    # Extract venue names from results
    venue_candidates: Set[str] = set()

    for item in result.get("results", []):
        title = item.get("title", "")
        excerpts = item.get("excerpts", [])

        # Extract from title and excerpts
        text = f"{title} {' '.join(excerpts)}"
        venue_candidates.update(_extract_venues_from_text(text))

    return list(venue_candidates)[:max_venues]


def _extract_venues_from_text(text: str) -> Set[str]:
    """Extract venue names from text using regex patterns."""
    venue_candidates: Set[str] = set()

    # Patterns for venue names
    patterns = [
        r"The [A-Z][a-z]+(?:\s[A-Z][a-z]+)?(?:\s[A-Z][a-z]+)?",  # The Fillmore, The Great American Music Hall
        r"[A-Z][a-z]+(?:\s[A-Z][a-z]+)?\s(?:Club|Hall|Theater|Theatre|Room|Lounge|Ballroom|Arena)",
        r"[A-Z][a-z]+\'s(?:\s[A-Z][a-z]+)?",  # Slim's, Bimbo's 365 Club
    ]

    # Words/phrases to skip (including common band names that look like venues)
    skip_phrases = [
        "the city", "the best", "the top", "the most", "the new", "the first",
        "the bay", "the san", "the area", "the world", "the music", "the show",
        "the night", "the live", "the local", "the indie", "the jazz",
        "hottest bar", "wine bar", "sports bar", "items found", "newsletter",
        "nightlife", "the drowns", "the arena",
        # Common band names that match venue patterns
        "the strokes", "the national", "the killers", "the lumineers",
        "the grateful dead", "the rolling stones", "the beatles", "the who",
        "the doors", "the cure", "the smiths", "the clash", "the pixies",
    ]

    for pattern in patterns:
        matches = re.findall(pattern, text)
        for match in matches:
            cleaned = match.strip()
            # Skip if too short, too long, or in skip list
            if len(cleaned) < 4 or len(cleaned) > 40:
                continue
            if cleaned.lower() in skip_phrases:
                continue
            if any(skip in cleaned.lower() for skip in skip_phrases):
                continue
            # Skip if contains newlines
            if "\n" in cleaned:
                continue
            venue_candidates.add(cleaned)

    return venue_candidates
