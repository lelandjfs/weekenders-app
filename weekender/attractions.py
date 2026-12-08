"""
Attractions via the Parallel Places API
=======================================

Replaces most Google Places attraction queries (the most expensive part of a
search: 8 Text Search calls at the $40/1k Enterprise+Atmosphere tier).
Parallel Places "fast" mode is $1/1k, ~1.5 s, returns up to 20 places with
coordinates, hours, a description and a rating tier.

The runner falls back to Google Places only if this returns nothing (key
missing, outage), so results never go empty because of Parallel.
"""

import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

from diagnostics import submit_with_context
from parallel_search import search_places

# (query, category shown in the UI). Short "what" queries work best; the
# city goes in `location`.
ATTRACTION_QUERIES: List[Tuple[str, str]] = [
    ("tourist attractions", "Landmarks"),
    ("museums", "Museums & Art"),
    ("art galleries", "Museums & Art"),
    ("parks", "Nature & Parks"),
    ("hiking trails", "Nature & Parks"),
    ("hidden gems", "Hidden Gems"),
]
PER_QUERY = 10

# Parallel returns a tier, not stars. Used only for sorting and the 4+/4.5+
# filters; the UI shows the tier label itself.
TIER_SCORE = {"excellent": 4.6, "great": 4.3, "very good": 4.2, "good": 4.0}

_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _fmt_time(hhmm: str) -> str:
    try:
        h, m = (int(x) for x in hhmm.split(":")[:2])
    except (ValueError, AttributeError):
        return hhmm or ""
    suffix = "AM" if h < 12 or h == 24 else "PM"
    h12 = h % 12 or 12
    return f"{h12}:{m:02d} {suffix}"


def _hours(opening: Optional[dict]) -> Optional[List[str]]:
    if not isinstance(opening, dict):
        return None
    lines = []
    for day in _DAYS:
        if day not in opening:
            continue
        spans = opening.get(day) or []
        if not spans:
            lines.append(f"{day.title()}: Closed")
        else:
            lines.append(f"{day.title()}: " + ", ".join(
                f"{_fmt_time(s.get('opens', ''))} – {_fmt_time(s.get('closes', ''))}" for s in spans))
    return lines or None


def _maps_url(name: str, address: str) -> str:
    q = urllib.parse.quote_plus(f"{name} {address}".strip())
    return f"https://www.google.com/maps/search/?api=1&query={q}"


def format_place(place: Dict[str, Any], city: str, category: str) -> Dict[str, Any]:
    name = place.get("name") or "Unknown"
    address = place.get("address") or ""
    tier = place.get("rating")
    return {
        "name": name,
        "address": address,
        "city": city,
        "rating": None,
        "rating_tier": tier,
        "review_count": None,
        "category": category,
        "type": None,
        "description": place.get("description"),
        "website": place.get("url"),
        "google_maps_url": _maps_url(name, address),
        "open_now": place.get("open_now"),
        "hours": _hours(place.get("opening_hours")),
        "lat": place.get("latitude"),
        "lng": place.get("longitude"),
        "source": "parallel_places",
    }


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower().replace("the ", ""))


def search_attractions(city: str, coords: Optional[Tuple[float, float]] = None,
                       queries: List[Tuple[str, str]] = None) -> List[Dict[str, Any]]:
    """Run the attraction queries in parallel and merge, best-ranked first."""
    queries = queries or ATTRACTION_QUERIES
    lat, lon = coords if coords else (None, None)
    with ThreadPoolExecutor(max_workers=len(queries)) as pool:
        futures = [
            submit_with_context(pool, search_places, q, city, lat, lon, PER_QUERY)
            for q, _ in queries
        ]
        per_query = [f.result() for f in futures]

    merged: List[Dict[str, Any]] = []
    seen = set()
    # Interleave by rank so every category is represented near the top
    for rank in range(PER_QUERY):
        for (query, category), results in zip(queries, per_query):
            if rank >= len(results):
                continue
            place = results[rank]
            k = _key(place.get("name"))
            if not k or k in seen:
                continue
            seen.add(k)
            merged.append(format_place(place, city, category))
    return merged


def sort_score(item: Dict[str, Any]) -> float:
    if item.get("rating") is not None:
        try:
            return float(item["rating"])
        except (TypeError, ValueError):
            return 0.0
    return TIER_SCORE.get((item.get("rating_tier") or "").lower(), 0.0)
