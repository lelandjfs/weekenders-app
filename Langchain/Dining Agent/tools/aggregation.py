"""
Aggregation Tool for LangChain
===============================

LangChain-compatible tool for aggregating and deduplicating restaurant results.
Uses Claude Haiku to parse web pages and combine with Google Places data.

Optimized with:
- Pre-filtering to extract only restaurant-relevant content
- One Claude call per page chunk, all in parallel (weekender/extraction.py)
"""

import re
from typing import List, Dict, Any
from pydantic import BaseModel, Field
from langchain_core.tools import tool
from langsmith import traceable

import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.append(os.path.join(os.path.dirname(__file__), "..", "..", "..", "weekender"))
try:
    from diagnostics import record_request_exception
except ImportError:  # tool used standalone, outside the Weekender API
    def record_request_exception(*args, **kwargs):
        pass

# Import content filter
sys.path.append(os.path.join(os.path.dirname(__file__), "..", "..", "..", "weekender"))
from content_filter import filter_content
from extraction import extract_pages


class AggregationInput(BaseModel):
    """Input schema for restaurant aggregation."""
    google_places_results: List[Dict[str, Any]] = Field(
        description="Structured results from Google Places"
    )
    web_page_contents: List[str] = Field(
        description="Raw page contents from web search"
    )
    city: str = Field(description="City name for context")
    neighborhoods: List[str] = Field(
        default=[],
        description="List of neighborhoods for context"
    )


@tool(args_schema=AggregationInput)
@traceable(name="aggregate_restaurants_llm", run_type="chain")
def aggregate_restaurants(
    google_places_results: List[Dict[str, Any]],
    web_page_contents: List[str],
    city: str,
    neighborhoods: List[str] = None
) -> List[Dict[str, Any]]:
    """
    Aggregate restaurant results from multiple sources.

    Uses Claude Haiku to parse web pages, then combines with
    Google Places results and deduplicates.

    Args:
        google_places_results: Structured results from Google Places
        web_page_contents: Raw page contents from web search
        city: City name for context
        neighborhoods: List of neighborhoods for context

    Returns:
        Deduplicated, ranked list of restaurants
    """
    all_restaurants = []

    # Add Google Places results directly (already structured)
    for r in google_places_results:
        r["source"] = "google_places"
        all_restaurants.append(r)

    print(f"   -> Starting with {len(google_places_results)} Google Places results")

    # Parse web pages with Claude Haiku (with filtering and batching)
    if web_page_contents:
        web_restaurants = _parse_web_pages_batched(web_page_contents, city)
        all_restaurants.extend(web_restaurants)
        print(f"   -> Added {len(web_restaurants)} restaurants from web sources")

    # Deduplicate
    unique_restaurants = _deduplicate(all_restaurants)
    print(f"   -> After deduplication: {len(unique_restaurants)} unique restaurants")

    # Sort by rating (descending), then by review count
    unique_restaurants.sort(
        key=lambda x: (
            -(x.get("rating") or 0),
            -(x.get("review_count") or 0)
        )
    )

    return unique_restaurants


def _parse_web_pages_batched(
    web_pages: List[str],
    city: str
) -> List[Dict[str, Any]]:
    """Extract web picks with Claude: one page per call, all in parallel, JSON Lines output.

    See weekender/extraction.py (fast, and a cut-off response only loses its last line).
    """
    filtered_pages = []
    for page in web_pages:
        filtered = filter_content(page, 'restaurants', max_lines=100)
        if filtered.strip():
            filtered_pages.append(filtered)
    if not filtered_pages:
        return []
    return extract_pages("dining", filtered_pages, city)


def _deduplicate(restaurants: List[Dict]) -> List[Dict]:
    """Remove duplicate restaurants based on name similarity."""
    seen = {}  # name_key -> restaurant
    unique = []

    for r in restaurants:
        name = (r.get("name") or "").lower().strip()

        # Normalize name for comparison
        name_key = _normalize_name(name)

        if name_key and name_key not in seen:
            seen[name_key] = r
            unique.append(r)
        elif name_key in seen:
            # Merge data if we have more info in the new record
            existing = seen[name_key]
            _merge_restaurant_data(existing, r)

    return unique


def _normalize_name(name: str) -> str:
    """Normalize restaurant name for deduplication."""
    # Remove common suffixes
    name = re.sub(r"\s*(restaurant|cafe|bar|grill|kitchen|eatery|bistro)$", "", name, flags=re.IGNORECASE)

    # Remove special characters
    name = re.sub(r"[^\w\s]", "", name)

    # Remove extra whitespace
    name = " ".join(name.split())

    return name.lower()


def _merge_restaurant_data(existing: Dict, new: Dict):
    """Merge data from new record into existing, filling in nulls."""
    for key, value in new.items():
        if value is not None and existing.get(key) is None:
            existing[key] = value

    # If new has a description and existing doesn't, use new
    if new.get("description") and not existing.get("description"):
        existing["description"] = new["description"]
