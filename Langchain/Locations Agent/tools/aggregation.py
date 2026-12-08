"""
Aggregation Tool for LangChain Locations Agent
================================================

LangChain-compatible tool for aggregating and deduplicating location results.
Uses Claude Haiku to parse web pages and combine with Google Places data.

Optimized with:
- Pre-filtering to extract only location-relevant content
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
    """Input schema for location aggregation."""
    google_places_results: List[Dict[str, Any]] = Field(
        description="Structured results from Google Places"
    )
    web_page_contents: List[str] = Field(
        description="Raw page contents from web search"
    )
    city: str = Field(description="City name for context")


@tool(args_schema=AggregationInput)
@traceable(name="aggregate_locations_llm", run_type="chain")
def aggregate_locations(
    google_places_results: List[Dict[str, Any]],
    web_page_contents: List[str],
    city: str
) -> List[Dict[str, Any]]:
    """
    Aggregate location results from multiple sources.

    Uses Claude Haiku to parse web pages for hidden gems and local
    recommendations, then combines with Google Places results and deduplicates.

    Args:
        google_places_results: Structured results from Google Places
        web_page_contents: Raw page contents from web search
        city: City name for context

    Returns:
        Deduplicated, categorized list of locations
    """
    all_locations = []

    # Add Google Places results directly (already structured)
    for loc in google_places_results:
        loc.setdefault("source", "google_places")  # may be parallel_places
        all_locations.append(loc)

    print(f"   -> Starting with {len(google_places_results)} Google Places locations")

    # Parse web pages with Claude Haiku (with filtering and batching)
    if web_page_contents:
        web_locations = _parse_web_pages_batched(web_page_contents, city)
        all_locations.extend(web_locations)
        print(f"   -> Added {len(web_locations)} locations from web sources")

    # Deduplicate
    unique_locations = _deduplicate(all_locations)
    print(f"   -> After deduplication: {len(unique_locations)} unique locations")

    # Sort by rating (Parallel Places gives a tier instead of stars). The sort
    # is stable, so equal scores keep the provider's relevance order.
    unique_locations.sort(key=lambda x: -_score(x))

    return unique_locations


_TIER_SCORE = {"excellent": 4.6, "great": 4.3, "very good": 4.2, "good": 4.0}


def _score(loc: Dict[str, Any]) -> float:
    try:
        if loc.get("rating") is not None:
            return float(loc["rating"])
    except (TypeError, ValueError):
        return 0.0
    return _TIER_SCORE.get(str(loc.get("rating_tier") or "").lower(), 0.0)


def _parse_web_pages_batched(
    web_pages: List[str],
    city: str
) -> List[Dict[str, Any]]:
    """Extract web picks with Claude: one page per call, all in parallel, JSON Lines output.

    See weekender/extraction.py (fast, and a cut-off response only loses its last line).
    """
    filtered_pages = []
    for page in web_pages:
        filtered = filter_content(page, 'locations', max_lines=100)
        if filtered.strip():
            filtered_pages.append(filtered)
    if not filtered_pages:
        return []
    return extract_pages("locations", filtered_pages, city)


def _deduplicate(locations: List[Dict]) -> List[Dict]:
    """Remove duplicate locations based on name similarity."""
    seen = {}
    unique = []

    for loc in locations:
        name = (loc.get("name") or "").lower().strip()
        address = (loc.get("address") or "").lower().strip()

        # Create key from normalized name
        key = _normalize_key(name, address)

        if key and key not in seen:
            seen[key] = loc
            unique.append(loc)
        elif key in seen:
            # Merge data if we have more info
            _merge_location_data(seen[key], loc)

    return _merge_addressless_duplicates(unique)


def _merge_addressless_duplicates(locations: List[Dict]) -> List[Dict]:
    """Merge records with the same name when at least one has no address.

    Web picks extracted by Claude usually carry no address, so the name+address
    key above can't match them to the Parallel Places record of the same place.
    Two records that both have (different) addresses stay separate.
    """
    by_name: Dict[str, List[Dict]] = {}
    kept = []
    for loc in locations:
        name_key = _normalize_key((loc.get("name") or "").lower().strip(), "").rstrip("_")
        group = by_name.setdefault(name_key, [])
        target = None
        if name_key:
            for other in group:
                if not loc.get("address") or not other.get("address"):
                    target = other
                    break
        if target is None:
            group.append(loc)
            kept.append(loc)
            continue
        if target.get("address") or not loc.get("address"):
            _merge_location_data(target, loc)
        else:
            # the new record has the address: keep it as the base
            merged = dict(loc)
            _merge_location_data(merged, target)
            idx = kept.index(target)
            kept[idx] = merged
            group[group.index(target)] = merged
    return kept


def _normalize_key(name: str, address: str) -> str:
    """Create a normalized key for deduplication."""
    # Remove special characters
    name = re.sub(r"[^\w\s]", "", name)

    # Remove common words
    common_words = ["the", "a", "an", "of", "in", "at", "and"]
    words = name.split()
    filtered_words = [w for w in words if w.lower() not in common_words]
    name = " ".join(filtered_words)

    # Remove extra whitespace
    name = " ".join(name.split())

    # For address, just use first part if available
    addr_part = ""
    if address:
        addr_part = address.split(",")[0].strip()[:20]

    return f"{name}_{addr_part}".lower()


def _merge_location_data(existing: Dict, new: Dict):
    """Merge data from new record into existing, filling in nulls."""
    for key, value in new.items():
        if value is not None and existing.get(key) is None:
            existing[key] = value

    # Prefer richer descriptions
    if new.get("description") and len(new.get("description", "")) > len(existing.get("description", "")):
        existing["description"] = new["description"]

    # Keep local tips
    if new.get("local_tip") and not existing.get("local_tip"):
        existing["local_tip"] = new["local_tip"]
