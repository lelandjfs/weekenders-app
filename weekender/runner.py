"""
Weekender Parallel Runner
==========================

Runs data fetching in parallel, then passes to agents for aggregation.

Results are emitted as they arrive (``iter_search`` / ``run_pipeline``) so the
API can stream Ticketmaster and Google/Parallel Places in ~2s while the slower
web-search + Claude aggregation finishes. ``run_all_agents`` collects the same
stream into the classic single JSON response.

Caching (Redis) is off unless CACHE_ENABLED=true; see cache.py.
"""

import sys
import os
import re
import time
import queue
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed, wait, FIRST_COMPLETED
from datetime import date, datetime, timedelta
from typing import Callable, Dict, Optional, Tuple
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from langsmith import traceable
from config import setup_langsmith, get_local_ticketmaster_dates, _tz_finder
from cache import get_cached, set_cached
from diagnostics import start_collection, record_error, dedupe, submit_with_context
from categories import normalize_event_categories
import geocode

# Initialize LangSmith tracing at module load (before any @traceable functions run)
setup_langsmith()

# =============================================================================
# City Coordinates
# =============================================================================

CITY_COORDS = {
    # California
    "san francisco": (37.7749, -122.4194),
    "los angeles": (34.0522, -118.2437),
    "san diego": (32.7157, -117.1611),
    "sacramento": (38.5816, -121.4944),
    "san jose": (37.3382, -121.8863),
    "oakland": (37.8044, -122.2712),
    "long beach": (33.7701, -118.1937),
    "santa monica": (34.0195, -118.4912),
    "berkeley": (37.8716, -122.2727),
    "pasadena": (34.1478, -118.1445),
    "fresno": (36.7378, -119.7871),
    "irvine": (33.6846, -117.8265),
    "santa barbara": (34.4208, -119.6982),
    # Texas
    "austin": (30.2672, -97.7431),
    "houston": (29.7604, -95.3698),
    "dallas": (32.7767, -96.7970),
    "san antonio": (29.4241, -98.4936),
    "fort worth": (32.7555, -97.3308),
    "el paso": (31.7619, -106.4850),
    # Northeast
    "new york": (40.7128, -74.0060),
    "brooklyn": (40.6782, -73.9442),
    "queens": (40.7282, -73.7949),
    "boston": (42.3601, -71.0589),
    "cambridge": (42.3736, -71.1097),
    "philadelphia": (39.9526, -75.1652),
    "pittsburgh": (40.4406, -79.9959),
    "baltimore": (39.2904, -76.6122),
    "washington": (38.9072, -77.0369),
    "providence": (41.8240, -71.4128),
    "buffalo": (42.8864, -78.8784),
    "rochester": (43.1566, -77.6088),
    "newark": (40.7357, -74.1724),
    "jersey city": (40.7178, -74.0431),
    "new haven": (41.3083, -72.9279),
    "hartford": (41.7658, -72.6734),
    "portland me": (43.6591, -70.2568),
    "burlington": (44.4759, -73.2121),
    # Southeast
    "miami": (25.7617, -80.1918),
    "atlanta": (33.7490, -84.3880),
    "nashville": (36.1627, -86.7816),
    "new orleans": (29.9511, -90.0715),
    "charlotte": (35.2271, -80.8431),
    "raleigh": (35.7796, -78.6382),
    "tampa": (27.9506, -82.4572),
    "orlando": (28.5383, -81.3792),
    "jacksonville": (30.3322, -81.6557),
    "savannah": (32.0809, -81.0912),
    "charleston": (32.7765, -79.9311),
    "richmond": (37.5407, -77.4360),
    "memphis": (35.1495, -90.0490),
    # Midwest
    "chicago": (41.8781, -87.6298),
    "detroit": (42.3314, -83.0458),
    "ann arbor": (42.2808, -83.7430),
    "minneapolis": (44.9778, -93.2650),
    "st. paul": (44.9537, -93.0900),
    "cleveland": (41.4993, -81.6944),
    "columbus": (39.9612, -82.9988),
    "cincinnati": (39.1031, -84.5120),
    "indianapolis": (39.7684, -86.1581),
    "milwaukee": (43.0389, -87.9065),
    "madison": (43.0731, -89.4012),
    "kansas city": (39.0997, -94.5786),
    "st. louis": (38.6270, -90.1994),
    # Mountain/West
    "denver": (39.7392, -104.9903),
    "boulder": (40.0150, -105.2705),
    "fort collins": (40.5853, -105.0844),
    "phoenix": (33.4484, -112.0740),
    "tucson": (32.2226, -110.9747),
    "las vegas": (36.1699, -115.1398),
    "reno": (39.5296, -119.8138),
    "salt lake city": (40.7608, -111.8910),
    "albuquerque": (35.0844, -106.6504),
    "santa fe": (35.6870, -105.9378),
    # Pacific Northwest
    "seattle": (47.6062, -122.3321),
    "portland": (45.5155, -122.6789),
    "tacoma": (47.2529, -122.4443),
    "spokane": (47.6588, -117.4260),
    "eugene": (44.0521, -123.0868),
}


class CityNotFound(ValueError):
    """The city could not be matched to a real US place."""


_CITY_PATTERN = re.compile(r"^[A-Za-z\u00C0-\u024F][A-Za-z\u00C0-\u024F .'\-]{0,58}(,\s*[A-Za-z .]{2,30})?$")


def normalize_city(raw: str) -> Tuple[str, str]:
    """Split user input like "Fort Collins, CO" -> ("Fort Collins", "Fort Collins, CO")."""
    text = " ".join((raw or "").split())
    if not _CITY_PATTERN.match(text):
        raise CityNotFound("Enter a US city name, like \"Denver\" or \"Fort Collins, CO\".")
    name = text.split(",")[0].strip()
    return name, text


def get_coordinates(city: str, query: Optional[str] = None, strict: bool = False) -> Optional[tuple]:
    """Get lat/lon for a city. Uses the built-in table first, then Nominatim.

    strict=True raises CityNotFound when the geocoder positively finds no US
    city/town (junk input), instead of returning None. Network failures never
    raise: the search continues without coordinates.
    """
    import requests

    city_lower = city.lower().strip()
    if city_lower in CITY_COORDS:
        return CITY_COORDS[city_lower]

    print(f"  [Geocoding] Looking up coordinates for '{query or city}'...")
    try:
        response = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={
                "q": query or city,
                "countrycodes": "us",
                "featureType": "settlement",  # cities/towns/villages, not streets or shops
                "format": "json",
                "limit": 1,
            },
            headers={"User-Agent": "WeekenderApp/1.0 (weekenderapp.xyz)"},
            timeout=5
        )
        if response.ok:
            found = response.json()
            if found:
                lat, lon = float(found[0]["lat"]), float(found[0]["lon"])
                print(f"  [Geocoding] Found: {lat}, {lon}")
                CITY_COORDS[city_lower] = (lat, lon)
                return (lat, lon)
            if strict:
                raise CityNotFound(f"We couldn't find a US city called \"{query or city}\". "
                                   "Check the spelling or pick one from the list.")
    except CityNotFound:
        raise
    except Exception as e:
        print(f"  [Geocoding] Error: {type(e).__name__}")

    print(f"  [Geocoding] FAILED for '{city}' - results may be inaccurate")
    return None


def _today_in(tz_name: Optional[str]) -> datetime:
    try:
        return datetime.now(ZoneInfo(tz_name)) if tz_name else datetime.now()
    except Exception:
        return datetime.now()


def get_weekend_dates(weekend: str = "this", tz_name: Optional[str] = None) -> tuple:
    """Fri-Sun date range for "this" / "next" / "two-weeks" (matches the UI).

    "this" is the current or upcoming Friday-Sunday, never starting before
    today: on Saturday it is Sat-Sun, on Sunday just Sun. "next" and
    "two-weeks" are the following weekends (always full Fri-Sun).
    """
    today = _today_in(tz_name).date()
    weekday = today.weekday()  # Mon=0 ... Fri=4, Sat=5, Sun=6
    if weekday <= 4:
        friday = today + timedelta(days=4 - weekday)
    else:
        friday = today - timedelta(days=weekday - 4)  # this weekend's Friday (already started)
    weeks = {"next": 1, "two-weeks": 2}.get(weekend, 0)
    friday = friday + timedelta(days=7 * weeks)
    sunday = friday + timedelta(days=2)
    start = max(friday, today) if weeks == 0 else friday
    return start.strftime("%Y-%m-%d"), sunday.strftime("%Y-%m-%d")


MAX_CUSTOM_DAYS = 7
MAX_DAYS_AHEAD = 365


def validate_custom_dates(start_date: str, end_date: str, tz_name: Optional[str] = None) -> Tuple[str, str]:
    """Check a custom range; raises ValueError with a user-facing message."""
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except (TypeError, ValueError):
        raise ValueError("Dates must be YYYY-MM-DD.")
    today = _today_in(tz_name).date()
    if end < start:
        raise ValueError("End date must be on or after the start date.")
    if (end - start).days + 1 > MAX_CUSTOM_DAYS:
        raise ValueError(f"Pick a range of {MAX_CUSTOM_DAYS} days or fewer.")
    if end < today - timedelta(days=1):  # 1 day of slack for time zones
        raise ValueError("Those dates are in the past.")
    if start > today + timedelta(days=MAX_DAYS_AHEAD):
        raise ValueError("Pick dates within the next year.")
    return start.isoformat(), end.isoformat()


def city_timezone(coords: Optional[tuple]) -> Optional[str]:
    if not coords:
        return None
    try:
        return _tz_finder.timezone_at(lat=coords[0], lng=coords[1])
    except Exception:
        return None


# =============================================================================
# Import Tools (done at module level to avoid repeated imports)
# =============================================================================

def _import_tools():
    """Import all tools from Langchain agents."""
    tools = {}
    langchain_dir = os.path.join(os.path.dirname(__file__), "..", "Langchain")
    original_path = sys.path.copy()

    # Concert tools
    sys.path = [p for p in original_path if 'weekender' not in p]
    sys.path.insert(0, os.path.join(langchain_dir, "Concert Agent"))
    for mod in list(sys.modules.keys()):
        if mod.startswith('tools') or mod == 'config':
            del sys.modules[mod]
    from tools import search_ticketmaster
    tools['search_ticketmaster'] = search_ticketmaster

    # Dining tools
    sys.path = [p for p in original_path if 'weekender' not in p]
    sys.path.insert(0, os.path.join(langchain_dir, "Dining Agent"))
    for mod in list(sys.modules.keys()):
        if mod.startswith('tools') or mod == 'config':
            del sys.modules[mod]
    from tools import discover_neighborhoods, search_google_places, search_web_restaurants, aggregate_restaurants
    tools['discover_neighborhoods'] = discover_neighborhoods
    tools['search_google_places'] = search_google_places
    tools['search_web_restaurants'] = search_web_restaurants
    tools['aggregate_restaurants'] = aggregate_restaurants

    # Events tools
    sys.path = [p for p in original_path if 'weekender' not in p]
    sys.path.insert(0, os.path.join(langchain_dir, "Events Agent"))
    for mod in list(sys.modules.keys()):
        if mod.startswith('tools') or mod == 'config':
            del sys.modules[mod]
    from tools import search_ticketmaster_events, search_web_events, aggregate_events, extract_web_events, merge_events
    tools['search_ticketmaster_events'] = search_ticketmaster_events
    tools['search_web_events'] = search_web_events
    tools['aggregate_events'] = aggregate_events
    tools['extract_web_events'] = extract_web_events
    tools['merge_events'] = merge_events

    # Locations tools
    sys.path = [p for p in original_path if 'weekender' not in p]
    sys.path.insert(0, os.path.join(langchain_dir, "Locations Agent"))
    for mod in list(sys.modules.keys()):
        if mod.startswith('tools') or mod == 'config':
            del sys.modules[mod]
    from tools import search_google_places_attractions, search_web_locations, aggregate_locations
    tools['search_google_places_attractions'] = search_google_places_attractions
    tools['search_web_locations'] = search_web_locations
    tools['aggregate_locations'] = aggregate_locations

    sys.path = original_path
    return tools


TOOLS = _import_tools()


# =============================================================================
# Fetch Functions (with caching)
# =============================================================================

def _is_rate_limit(error: Exception) -> bool:
    """Check if error is a rate limit."""
    err_str = str(error).lower()
    return any(x in err_str for x in ['429', 'rate limit', 'too many requests', 'quota'])


@traceable(name="fetch_concerts", run_type="tool", metadata={"category": "concerts"})
def fetch_concerts(city: str, lat: float, lon: float, start_date: str, end_date: str) -> dict:
    """Fetch concerts from Ticketmaster. Returns dict with data and error info."""
    cache_key = "concerts"
    cached = get_cached(cache_key, city, start_date, end_date)
    if cached is not None:
        return {"data": cached, "error": None, "source": "Ticketmaster"}

    print(f"   [Concerts] Fetching from Ticketmaster...")
    try:
        utc_start, utc_end = get_local_ticketmaster_dates(lat, lon, start_date, end_date)
        results = TOOLS['search_ticketmaster'].invoke({
            "latitude": lat,
            "longitude": lon,
            "radius_miles": 25,
            "start_date": utc_start,
            "end_date": utc_end
        })
        if results:
            set_cached(cache_key, city, results, start_date, end_date)
        return {"data": results, "error": None, "source": "Ticketmaster"}
    except Exception as e:
        print(f"   [Concerts] Error: {e}")
        error_type = "rate_limit" if _is_rate_limit(e) else "error"
        return {"data": [], "error": {"type": error_type, "message": str(e)}, "source": "Ticketmaster"}


@traceable(name="fetch_events_ticketmaster", run_type="tool", metadata={"category": "events"})
def fetch_events_ticketmaster(city: str, lat: float, lon: float, start_date: str, end_date: str) -> dict:
    """Fetch events from Ticketmaster."""
    cache_key = "events_tm"
    cached = get_cached(cache_key, city, start_date, end_date)
    if cached is not None:
        return {"data": cached, "error": None, "source": "Ticketmaster"}

    print(f"   [Events] Fetching from Ticketmaster...")
    try:
        utc_start, utc_end = get_local_ticketmaster_dates(lat, lon, start_date, end_date)
        results = TOOLS['search_ticketmaster_events'].invoke({
            "city": city,
            "start_date": utc_start,
            "end_date": utc_end,
            "radius_miles": 20
        })
        if results:
            set_cached(cache_key, city, results, start_date, end_date)
        return {"data": results, "error": None, "source": "Ticketmaster"}
    except Exception as e:
        print(f"   [Events] Ticketmaster error: {e}")
        error_type = "rate_limit" if _is_rate_limit(e) else "error"
        return {"data": [], "error": {"type": error_type, "message": str(e)}, "source": "Ticketmaster"}


@traceable(name="fetch_events_web", run_type="tool", metadata={"category": "events"})
def fetch_events_web(city: str, start_date: str, end_date: str) -> dict:
    """Fetch events from web sources (Parallel AI)."""
    cache_key = "events_web"
    cached = get_cached(cache_key, city, start_date, end_date)
    if cached is not None:
        return {"data": cached, "error": None, "source": "Web Search"}

    print(f"   [Events] Fetching from web sources...")
    try:
        results = TOOLS['search_web_events'].invoke({
            "city": city,
            "start_date": start_date,
            "end_date": end_date
        })
        if results:
            set_cached(cache_key, city, results, start_date, end_date)
        return {"data": results, "error": None, "source": "Web Search"}
    except Exception as e:
        print(f"   [Events] Web error: {e}")
        error_type = "rate_limit" if _is_rate_limit(e) else "error"
        return {"data": [], "error": {"type": error_type, "message": str(e)}, "source": "Web Search"}


@traceable(name="fetch_neighborhoods", run_type="tool", metadata={"category": "dining"})
def fetch_neighborhoods(city: str) -> list:
    """Fetch neighborhoods (internal, no error tracking needed)."""
    cache_key = "neighborhoods"
    cached = get_cached(cache_key, city)
    if cached is not None:
        return cached

    print(f"   [Dining] Discovering neighborhoods...")
    try:
        results = TOOLS['discover_neighborhoods'].invoke({
            "city": city,
            "max_neighborhoods": 5
        })
        if results:
            set_cached(cache_key, city, results)
        return results
    except Exception as e:
        print(f"   [Dining] Neighborhoods error: {e}")
        return []


@traceable(name="fetch_restaurants_google", run_type="tool", metadata={"category": "dining"})
def fetch_restaurants_google(city: str, neighborhoods: list) -> dict:
    """Fetch restaurants from Google Places."""
    cache_key = "restaurants_google"
    cached = get_cached(cache_key, city)
    if cached is not None:
        return {"data": cached, "error": None, "source": "Google Places"}

    print(f"   [Dining] Fetching from Google Places...")
    try:
        results = TOOLS['search_google_places'].invoke({
            "city": city,
            "neighborhoods": neighborhoods or []
        })
        if results:
            set_cached(cache_key, city, results)
        return {"data": results, "error": None, "source": "Google Places"}
    except Exception as e:
        print(f"   [Dining] Google Places error: {e}")
        error_type = "rate_limit" if _is_rate_limit(e) else "error"
        return {"data": [], "error": {"type": error_type, "message": str(e)}, "source": "Google Places"}


@traceable(name="fetch_restaurants_web", run_type="tool", metadata={"category": "dining"})
def fetch_restaurants_web(city: str, neighborhoods: list) -> dict:
    """Fetch restaurants from web sources (Eater, Infatuation, Reddit)."""
    cache_key = "restaurants_web"
    cached = get_cached(cache_key, city)
    if cached is not None:
        return {"data": cached, "error": None, "source": "Web Search"}

    print(f"   [Dining] Fetching from web sources...")
    try:
        results = TOOLS['search_web_restaurants'].invoke({
            "city": city,
            "neighborhoods": neighborhoods or []
        })
        if results:
            set_cached(cache_key, city, results)
        return {"data": results, "error": None, "source": "Web Search"}
    except Exception as e:
        print(f"   [Dining] Web error: {e}")
        error_type = "rate_limit" if _is_rate_limit(e) else "error"
        return {"data": [], "error": {"type": error_type, "message": str(e)}, "source": "Web Search"}


@traceable(name="fetch_locations_google", run_type="tool", metadata={"category": "locations"})
def fetch_locations_google(city: str) -> dict:
    """Fetch locations from Google Places."""
    cache_key = "locations_google"
    cached = get_cached(cache_key, city)
    if cached is not None:
        return {"data": cached, "error": None, "source": "Google Places"}

    print(f"   [Locations] Fetching from Google Places...")
    try:
        results = TOOLS['search_google_places_attractions'].invoke({
            "city": city
        })
        if results:
            set_cached(cache_key, city, results)
        return {"data": results, "error": None, "source": "Google Places"}
    except Exception as e:
        print(f"   [Locations] Google Places error: {e}")
        error_type = "rate_limit" if _is_rate_limit(e) else "error"
        return {"data": [], "error": {"type": error_type, "message": str(e)}, "source": "Google Places"}


@traceable(name="fetch_locations_web", run_type="tool", metadata={"category": "locations"})
def fetch_locations_web(city: str) -> dict:
    """Fetch locations from web sources (Atlas Obscura, Reddit)."""
    cache_key = "locations_web"
    cached = get_cached(cache_key, city)
    if cached is not None:
        return {"data": cached, "error": None, "source": "Web Search"}

    print(f"   [Locations] Fetching from web sources...")
    try:
        results = TOOLS['search_web_locations'].invoke({
            "city": city
        })
        if results:
            set_cached(cache_key, city, results)
        return {"data": results, "error": None, "source": "Web Search"}
    except Exception as e:
        print(f"   [Locations] Web error: {e}")
        error_type = "rate_limit" if _is_rate_limit(e) else "error"
        return {"data": [], "error": {"type": error_type, "message": str(e)}, "source": "Web Search"}


@traceable(name="fetch_locations_places", run_type="tool", metadata={"category": "locations"})
def fetch_locations_places(city: str, coords: Optional[tuple] = None) -> dict:
    """Attractions: Parallel Places first ($1/1k), Google Places only as a fallback."""
    cache_key = "locations_places"
    cached = get_cached(cache_key, city)
    if cached is not None:
        return {"data": cached, "error": None, "source": "Places"}

    print(f"   [Locations] Fetching from Parallel Places...")
    try:
        from attractions import search_attractions
        results = search_attractions(city, coords)
    except Exception as e:
        print(f"   [Locations] Parallel Places error: {type(e).__name__}")
        results = []
    if results:
        set_cached(cache_key, city, results)
        return {"data": results, "error": None, "source": "Parallel Places"}
    # Fallback keeps the Places section populated if Parallel is down/unset
    return fetch_locations_google(city)


# =============================================================================
# Aggregation Functions
# =============================================================================

@traceable(name="aggregate_events", run_type="chain", metadata={"category": "events"})
def aggregate_events_data(tm_results: list, web_results: list, city: str, start_date: str, end_date: str) -> list:
    """Aggregate events using the tool."""
    if not tm_results and not web_results:
        return []

    print(f"   [Events] Aggregating {len(tm_results)} TM + {len(web_results)} web results...")
    try:
        results = TOOLS['aggregate_events'].invoke({
            "ticketmaster_results": tm_results or [],
            "web_page_contents": web_results or [],
            "city": city,
            "start_date": start_date,
            "end_date": end_date
        })
        return results
    except Exception as e:
        print(f"   [Events] Aggregation error: {e}")
        record_error("Events aggregation", "error", f"{type(e).__name__} while aggregating events")
        return tm_results or []


def extract_events_web_data(web_results: list, city: str, start_date: str, end_date: str) -> list:
    """Claude extraction of the web event pages (runs alongside Ticketmaster)."""
    try:
        return TOOLS['extract_web_events'](web_results or [], city, start_date, end_date)
    except Exception as e:
        print(f"   [Events] Web extraction error: {e}")
        record_error("Events aggregation", "error", f"{type(e).__name__} while extracting web events")
        return []


def merge_events_data(tm_results: list, web_events: list) -> list:
    """Combine Ticketmaster events with already-extracted web events (dedupe + sort)."""
    all_events = []
    for e in tm_results or []:
        e["source"] = "ticketmaster"
        all_events.append(e)
    all_events.extend(web_events or [])
    try:
        return TOOLS['merge_events'](all_events)
    except Exception as e:
        print(f"   [Events] Merge error: {e}")
        record_error("Events aggregation", "error", f"{type(e).__name__} while merging events")
        return all_events


@traceable(name="aggregate_dining", run_type="chain", metadata={"category": "dining"})
def aggregate_restaurants_data(google_results: list, web_results: list, city: str, neighborhoods: list) -> list:
    """Aggregate restaurants using the tool."""
    if not google_results and not web_results:
        return []

    print(f"   [Dining] Aggregating {len(google_results)} Google + {len(web_results)} web results...")
    try:
        results = TOOLS['aggregate_restaurants'].invoke({
            "google_places_results": google_results or [],
            "web_page_contents": web_results or [],
            "city": city,
            "neighborhoods": neighborhoods or []
        })
        return results
    except Exception as e:
        print(f"   [Dining] Aggregation error: {e}")
        record_error("Dining aggregation", "error", f"{type(e).__name__} while aggregating dining")
        return google_results or []


@traceable(name="aggregate_locations", run_type="chain", metadata={"category": "locations"})
def aggregate_locations_data(google_results: list, web_results: list, city: str) -> list:
    """Aggregate locations using the tool."""
    if not google_results and not web_results:
        return []

    print(f"   [Locations] Aggregating {len(google_results)} Google + {len(web_results)} web results...")
    try:
        results = TOOLS['aggregate_locations'].invoke({
            "google_places_results": google_results or [],
            "web_page_contents": web_results or [],
            "city": city
        })
        return results
    except Exception as e:
        print(f"   [Locations] Aggregation error: {e}")
        record_error("Locations aggregation", "error", f"{type(e).__name__} while aggregating locations")
        return google_results or []


# =============================================================================
# Main Runner
# =============================================================================

def _extract_data_and_errors(fetch_result: dict, errors_list: list) -> list:
    """Extract data from fetch result and collect any errors."""
    if isinstance(fetch_result, dict) and "data" in fetch_result:
        if fetch_result.get("error"):
            errors_list.append({
                "source": fetch_result.get("source", "Unknown"),
                "type": fetch_result["error"].get("type", "error"),
                "message": fetch_result["error"].get("message", "Unknown error")
            })
        return fetch_result.get("data", []) or []
    # Backwards compat for functions that return raw lists
    return fetch_result if isinstance(fetch_result, list) else []


def _in_range(items: list, start_date: str, end_date: str) -> list:
    """Drop dated items outside the requested days (TM's UTC window can leak a day)."""
    kept = []
    for item in items or []:
        d = (item or {}).get("date")
        if isinstance(d, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", d) and not (start_date <= d <= end_date):
            continue
        kept.append(item)
    return kept


CATEGORIES = ("concerts", "events", "dining", "locations")


def resolve_search(city_input: str, weekend: str = "this",
                   start_date: Optional[str] = None, end_date: Optional[str] = None,
                   strict: bool = True) -> dict:
    """Validate city + dates. Raises CityNotFound / ValueError with user-facing text."""
    city, query = normalize_city(city_input)
    coords = get_coordinates(city, query=query, strict=strict)
    tz_name = city_timezone(coords)
    if start_date or end_date:
        if not (start_date and end_date):
            raise ValueError("Custom dates need both a start and an end date.")
        start_date, end_date = validate_custom_dates(start_date, end_date, tz_name)
    else:
        start_date, end_date = get_weekend_dates(weekend, tz_name)
    return {"city": city, "coords": coords, "start_date": start_date, "end_date": end_date}


@traceable(name="weekender_pipeline", run_type="chain")
def run_pipeline(city: str, coords: Optional[tuple], start_date: str, end_date: str,
                 emit: Callable[[dict], None]) -> None:
    """Fetch everything in parallel and ``emit`` events as soon as each piece lands.

    Events:
      {"type": "meta", city, start_date, end_date, coordinates}
      {"type": "section", category, items, final}   final=False: raw source
                                                     data shown while Claude
                                                     merges in web results
      {"type": "done", errors, timings_ms}
    Every category gets exactly one final section.
    """
    collected_errors = start_collection()
    errors: list = []
    timings: Dict[str, int] = {}
    t0 = time.time()
    lat, lon = coords if coords else (None, None)

    emit({"type": "meta", "city": city, "start_date": start_date, "end_date": end_date,
          "coordinates": [lat, lon] if coords else None})
    if not coords:
        errors.append({"source": "Geocoding", "type": "error",
                       "message": f"Could not find coordinates for '{city}'. Some results may be missing."})

    data: Dict[str, list] = {}
    finalized = set()
    final_items: Dict[str, list] = {}

    def section(category, items, final):
        if category in finalized:
            return
        if final:
            finalized.add(category)
        if category == "events":
            items = normalize_event_categories(items)
        if final:
            final_items[category] = items or []
            if coords:
                # Start slow (1 req/s) venue lookups now so they overlap with
                # the other categories still being merged.
                try:
                    geocode.apply_cached_and_enqueue(category, items or [], city, (float(lat), float(lon)))
                except Exception as e:
                    print(f"   Geocode enqueue failed: {type(e).__name__}")
        emit({"type": "section", "category": category, "items": items or [], "final": final})

    with ThreadPoolExecutor(max_workers=10) as ex:
        pending = {}

        def submit(name, fn, *args):
            fut = submit_with_context(ex, fn, *args)
            pending[fut] = (name, time.time())

        if coords:
            submit("concerts", fetch_concerts, city, lat, lon, start_date, end_date)
            submit("events_tm", fetch_events_ticketmaster, city, lat, lon, start_date, end_date)
        else:
            data["concerts"], data["events_tm"] = [], []
            section("concerts", [], True)
        submit("events_web", fetch_events_web, city, start_date, end_date)
        submit("neighborhoods", fetch_neighborhoods, city)
        submit("locations_places", fetch_locations_places, city, coords)
        submit("locations_web", fetch_locations_web, city)

        aggregations_started = set()

        while pending:
            done, _ = wait(list(pending), return_when=FIRST_COMPLETED)
            for fut in done:
                name, started = pending.pop(fut)
                timings[name] = int((time.time() - started) * 1000)
                try:
                    result = fut.result()
                except Exception as e:
                    print(f"   Error in {name}: {type(e).__name__}: {e}")
                    result = {"data": [], "error": {"type": "error", "message": f"{type(e).__name__} in {name}"},
                              "source": name}

                if name.startswith("agg_"):
                    category = name[4:]
                    section(category, result if isinstance(result, list) else [], True)
                    continue
                if name == "extract_events_web":
                    data["events_web_extracted"] = _in_range(result if isinstance(result, list) else [], start_date, end_date)
                    continue
                if name == "neighborhoods":
                    data["neighborhoods"] = result if isinstance(result, list) else []
                    submit("restaurants_google", fetch_restaurants_google, city, data["neighborhoods"])
                    submit("restaurants_web", fetch_restaurants_web, city, data["neighborhoods"])
                    continue

                items = _extract_data_and_errors(result, errors)
                if name in ("concerts", "events_tm"):
                    items = _in_range(items, start_date, end_date)
                data[name] = items

                # Show source data right away
                if name == "concerts":
                    section("concerts", items, True)  # Ticketmaster only, no aggregation
                elif name == "events_tm":
                    section("events", items, False)
                elif name == "restaurants_google":
                    section("dining", items, False)
                elif name == "locations_places":
                    section("locations", items, False)

            # Events: extract the web pages with Claude as soon as they arrive,
            # in parallel with Ticketmaster, then merge the two (no Claude call).
            if ("extract_events_web" not in aggregations_started and "events_web" in data
                    and "events" not in aggregations_started):
                aggregations_started.add("extract_events_web")
                if data["events_web"]:
                    submit("extract_events_web", extract_events_web_data, data["events_web"], city, start_date, end_date)
                else:
                    data["events_web_extracted"] = []
            if ("events" not in aggregations_started and "events_tm" in data
                    and "events_web_extracted" in data):
                aggregations_started.add("events")
                submit("agg_events", merge_events_data, data["events_tm"], data["events_web_extracted"])

            # Start each aggregation once both of its inputs are in
            plans = {
                "dining": ("restaurants_google", "restaurants_web",
                           lambda: (aggregate_restaurants_data, data["restaurants_google"], data["restaurants_web"],
                                    city, data.get("neighborhoods", []))),
                "locations": ("locations_places", "locations_web",
                              lambda: (aggregate_locations_data, data["locations_places"], data["locations_web"], city)),
            }
            for category, (a, b, args) in plans.items():
                if category in aggregations_started or a not in data or b not in data:
                    continue
                aggregations_started.add(category)
                if not data[b]:
                    # No web pages to merge: the source data is already final
                    section(category, data[a], True)
                    continue
                fn, *fn_args = args()
                submit(f"agg_{category}", fn, *fn_args)

    for category in CATEGORIES:  # safety net: every category ends final
        if category not in finalized:
            section(category, [], True)

    # Map coordinates for web picks: reuse coords of known places, then use
    # cached Nominatim lookups. Uncached lookups run on a 1 req/s background
    # worker; the stream waits at most GEOCODE_END_WAIT_S for them.
    if coords:
        t_geo = time.time()
        try:
            geo_filled = geocode.reuse_known_coords(final_items)
            center = (float(lat), float(lon))
            for category in CATEGORIES:
                filled, _ = geocode.apply_cached_and_enqueue(category, final_items.get(category, []), city, center)
                geo_filled += filled
            geocode.wait_for_queue()
            for category in CATEGORIES:
                # apply cached results only; don't queue more work after the stream ends
                filled, _ = geocode.apply_cached_and_enqueue(category, final_items.get(category, []), city, center,
                                                             enqueue=False)
                geo_filled += filled
            if geo_filled:
                for category in CATEGORIES:
                    emit({"type": "section", "category": category,
                          "items": final_items.get(category, []), "final": True})
        except Exception as e:  # never fail a search because of the map
            print(f"   Geocoding web picks failed: {type(e).__name__}: {e}")
        timings["geocode"] = int((time.time() - t_geo) * 1000)

    timings["total"] = int((time.time() - t0) * 1000)
    emit({"type": "done", "errors": dedupe(errors + collected_errors), "timings_ms": timings})


def iter_search(city: str, coords: Optional[tuple], start_date: str, end_date: str):
    """Run the pipeline on a worker thread and yield its events as they happen."""
    events: "queue.Queue" = queue.Queue()
    sentinel = object()

    def worker():
        try:
            run_pipeline(city, coords, start_date, end_date, events.put)
        except Exception as e:
            print(f"   Pipeline error: {type(e).__name__}: {e}")
            events.put({"type": "done", "errors": [{"source": "Weekender", "type": "error",
                                                    "message": f"{type(e).__name__} during search"}],
                        "timings_ms": {}})
        finally:
            events.put(sentinel)

    threading.Thread(target=worker, name=f"search-{city}", daemon=True).start()
    while True:
        event = events.get()
        if event is sentinel:
            return
        yield event


def collect(events) -> dict:
    """Fold a pipeline event stream into the classic /search response dict."""
    results = {"city": None, "coordinates": None, "start_date": None, "end_date": None,
               "concerts": [], "dining": [], "events": [], "locations": [], "errors": [],
               "timings_ms": {}}
    for event in events:
        kind = event.get("type")
        if kind == "meta":
            results.update(city=event["city"], start_date=event["start_date"], end_date=event["end_date"],
                           coordinates=tuple(event["coordinates"]) if event.get("coordinates") else None)
        elif kind == "section":
            results[event["category"]] = event["items"]
        elif kind == "done":
            results["errors"] = event.get("errors", [])
            results["timings_ms"] = event.get("timings_ms", {})
    return results


def run_all_agents(city: str, weekend: str = "next",
                   start_date: Optional[str] = None, end_date: Optional[str] = None) -> dict:
    """Blocking search: validate (leniently), run, and return everything at once."""
    try:
        resolved = resolve_search(city, weekend, start_date, end_date, strict=False)
    except CityNotFound:
        resolved = {"city": city, "coords": None, "start_date": None, "end_date": None}
        resolved["start_date"], resolved["end_date"] = get_weekend_dates(weekend)
    events = []
    run_pipeline(resolved["city"], resolved["coords"], resolved["start_date"], resolved["end_date"], events.append)
    return collect(events)


# =============================================================================
# Main (for testing)
# =============================================================================

if __name__ == "__main__":
    city = input("City: ").strip() or "Austin"
    weekend = input("Weekend (this/next) [next]: ").strip() or "next"

    print(f"\nRunning for {city}...")
    results = run_all_agents(city, weekend)

    print(f"\nResults:")
    print(f"  Concerts: {len(results['concerts'])}")
    print(f"  Dining: {len(results['dining'])}")
    print(f"  Events: {len(results['events'])}")
    print(f"  Locations: {len(results['locations'])}")

    if results['errors']:
        print(f"\nErrors: {results['errors']}")
