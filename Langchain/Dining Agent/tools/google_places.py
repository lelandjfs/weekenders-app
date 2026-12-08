"""
Google Places Tool for LangChain
=================================

LangChain-compatible tool for searching restaurants via Google Places API.
"""

import requests
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field
from langchain_core.tools import tool
from langsmith import traceable

import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import (
    GOOGLE_PLACES_KEY,
    GOOGLE_PLACES_FIELDS,
    MIN_RATING,
    MIN_REVIEWS,
    MAX_RESULTS_PER_NEIGHBORHOOD
)

_WEEKENDER_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "..", "weekender")
sys.path.append(_WEEKENDER_DIR)
try:
    from diagnostics import record_error, record_request_exception
except ImportError:  # tool used standalone, outside the Weekender API
    def record_error(*args, **kwargs):
        pass

    def record_request_exception(*args, **kwargs):
        pass
try:
    from quota import google_budget
except ImportError:
    class _NoBudget:
        def try_consume(self, n=1):
            return True
    google_budget = _NoBudget()

# Neighborhood-specific queries on top of the city-wide one
MAX_NEIGHBORHOOD_QUERIES = 2


class GooglePlacesInput(BaseModel):
    """Input schema for Google Places search."""
    city: str = Field(description="City name to search in")
    neighborhoods: List[str] = Field(
        default=[],
        description="List of neighborhoods to search"
    )
    cuisine_type: Optional[str] = Field(
        default=None,
        description="Optional cuisine type filter"
    )


@tool(args_schema=GooglePlacesInput)
@traceable(name="google_places_restaurants_api", run_type="tool")
def search_google_places(
    city: str,
    neighborhoods: List[str] = None,
    cuisine_type: str = None
) -> List[Dict[str, Any]]:
    """
    Search Google Places for highly-rated restaurants.

    Args:
        city: City name (e.g., "San Francisco")
        neighborhoods: List of neighborhoods to search
        cuisine_type: Optional cuisine type filter

    Returns:
        List of restaurant dictionaries with details
    """
    all_restaurants = []
    seen_places = set()

    # Build search queries as (query_string, neighborhood_name) tuples
    queries = []

    # Cost: every query is one billed Text Search call ($35/1k). One city-wide
    # query plus the top 2 neighborhoods, 20 results each, replaces the old
    # 5 neighborhoods x 10 (or 3 overlapping city-wide queries).
    what = f"best {cuisine_type} restaurants" if cuisine_type else "best restaurants"
    queries.append((f"{what} in {city}", None))
    for hood in (neighborhoods or [])[:MAX_NEIGHBORHOOD_QUERIES]:
        queries.append((f"{what} in {hood}, {city}", hood))

    print(f"   → Searching Google Places ({len(queries)} queries)...")

    for query, hood in queries:
        results = _search_places_text(query, 20)

        for place in results:
            # Get place ID for deduplication
            place_id = place.get("id") or place.get("displayName", {}).get("text", "")

            if place_id in seen_places:
                continue

            # Filter by rating and reviews
            rating = place.get("rating", 0)
            review_count = place.get("userRatingCount", 0)

            if rating >= MIN_RATING and review_count >= MIN_REVIEWS:
                seen_places.add(place_id)
                formatted = _format_place(place, hood)
                all_restaurants.append(formatted)

    print(f"   ✅ Found {len(all_restaurants)} restaurants from Google Places")

    return all_restaurants


def _search_places_text(query: str, max_results: int = 10) -> List[Dict]:
    """Execute a text search query against Google Places API."""
    url = "https://places.googleapis.com/v1/places:searchText"
    if GOOGLE_PLACES_KEY and not google_budget.try_consume(1):
        record_error("Google Places", "rate_limit",
                     "Daily Google Places budget reached (GOOGLE_DAILY_CALL_CAP); skipped")
        return []
    if not GOOGLE_PLACES_KEY:
        record_error("Google Places", "config", "GOOGLE_PLACES_KEY is not configured")
        return []


    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": GOOGLE_PLACES_KEY,
        "X-Goog-FieldMask": ",".join(GOOGLE_PLACES_FIELDS)
    }

    body = {
        "textQuery": query,
        "maxResultCount": max_results,
        "languageCode": "en"
    }

    try:
        response = requests.post(url, headers=headers, json=body, timeout=15)
        response.raise_for_status()
        data = response.json()
        return data.get("places", [])

    except requests.RequestException as e:
        record_request_exception("Google Places", e)
        # str(e) can contain the request URL (and so the API key); log only the type/status
        status = getattr(getattr(e, "response", None), "status_code", None)
        print(f"   ⚠️ Google Places error: {type(e).__name__} (HTTP {status})")
        return []


def _format_place(place: Dict, search_neighborhood: str = None) -> Dict[str, Any]:
    """Format a Google Places result into our standard structure."""
    display_name = place.get("displayName", {})
    name = display_name.get("text", "Unknown")

    # Extract price level
    price_level = place.get("priceLevel")
    price_str = _format_price_level(price_level)

    # Use the neighborhood from the search query if available,
    # otherwise try to extract from address
    address = place.get("formattedAddress", "")
    neighborhood = search_neighborhood or _extract_neighborhood_from_address(address)

    # Get opening hours
    hours = place.get("regularOpeningHours", {})
    open_now = hours.get("openNow")
    location = place.get("location") or {}

    return {
        "name": name,
        "address": address,
        "neighborhood": neighborhood,
        "rating": place.get("rating"),
        "review_count": place.get("userRatingCount"),
        "price_level": price_str,
        "cuisine_type": _extract_cuisine(place.get("types", []), place.get("primaryType")),
        "website": place.get("websiteUri"),
        "google_maps_url": place.get("googleMapsUri"),
        "open_now": open_now,
        "lat": location.get("latitude"),
        "lng": location.get("longitude"),
        "source": "google_places"
    }


def _format_price_level(price_level: str) -> Optional[str]:
    """Convert Google's price level to $ symbols."""
    if not price_level:
        return None

    price_map = {
        "PRICE_LEVEL_FREE": "Free",
        "PRICE_LEVEL_INEXPENSIVE": "$",
        "PRICE_LEVEL_MODERATE": "$$",
        "PRICE_LEVEL_EXPENSIVE": "$$$",
        "PRICE_LEVEL_VERY_EXPENSIVE": "$$$$",
    }

    return price_map.get(price_level, price_level)


def _extract_neighborhood_from_address(address: str) -> Optional[str]:
    """Try to extract neighborhood from address."""
    if not address:
        return None

    parts = [p.strip() for p in address.split(",")]
    if len(parts) >= 3:
        return parts[1]

    return None


def _extract_cuisine(types: List[str], primary_type: str = None) -> Optional[str]:
    """Extract cuisine type from Google Places types."""
    cuisine_map = {
        "mexican_restaurant": "Mexican",
        "italian_restaurant": "Italian",
        "japanese_restaurant": "Japanese",
        "chinese_restaurant": "Chinese",
        "thai_restaurant": "Thai",
        "indian_restaurant": "Indian",
        "vietnamese_restaurant": "Vietnamese",
        "korean_restaurant": "Korean",
        "french_restaurant": "French",
        "american_restaurant": "American",
        "seafood_restaurant": "Seafood",
        "steak_house": "Steakhouse",
        "pizza_restaurant": "Pizza",
        "sushi_restaurant": "Sushi",
        "ramen_restaurant": "Ramen",
        "barbecue_restaurant": "BBQ",
        "brunch_restaurant": "Brunch",
        "breakfast_restaurant": "Breakfast",
        "cafe": "Cafe",
        "coffee_shop": "Coffee",
        "bakery": "Bakery",
        "bar": "Bar",
        "wine_bar": "Wine Bar",
    }

    if primary_type and primary_type in cuisine_map:
        return cuisine_map[primary_type]

    for t in types:
        if t in cuisine_map:
            return cuisine_map[t]

    return None
