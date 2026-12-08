"""
Aggregation Tool for LangChain Locations Agent
================================================

LangChain-compatible tool for aggregating and deduplicating location results.
Uses Claude Haiku to parse web pages and combine with Google Places data.

Optimized with:
- Pre-filtering to extract only location-relevant content
- Batch processing for parallel LLM calls
"""

import json
import re
from typing import List, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from pydantic import BaseModel, Field
from langchain_core.tools import tool
from langchain_anthropic import ChatAnthropic
from langchain_core.prompts import ChatPromptTemplate
from langsmith import traceable

import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import ANTHROPIC_API_KEY

sys.path.append(os.path.join(os.path.dirname(__file__), "..", "..", "..", "weekender"))
try:
    from diagnostics import record_request_exception
except ImportError:  # tool used standalone, outside the Weekender API
    def record_request_exception(*args, **kwargs):
        pass

# Import content filter
sys.path.append(os.path.join(os.path.dirname(__file__), "..", "..", "..", "weekender"))
from content_filter import filter_content, batch_pages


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
    city: str,
    batch_size: int = 3,
    max_workers: int = 3
) -> List[Dict[str, Any]]:
    """Parse web pages in batches with parallel processing."""

    # Step 1: Pre-filter content to reduce context
    print(f"   -> Pre-filtering {len(web_pages)} pages...")
    filtered_pages = []
    for page in web_pages:
        filtered = filter_content(page, 'locations', max_lines=100)
        if filtered.strip():
            filtered_pages.append(filtered)

    print(f"   -> After filtering: {len(filtered_pages)} pages with relevant content")

    if not filtered_pages:
        return []

    # Step 2: Batch pages
    batches = batch_pages(filtered_pages, batch_size)
    print(f"   -> Processing {len(batches)} batches in parallel...")

    # Step 3: Process batches in parallel
    all_results = []

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(_parse_batch, batch, city): i
            for i, batch in enumerate(batches)
        }

        for future in as_completed(futures):
            batch_idx = futures[future]
            try:
                results = future.result()
                all_results.extend(results)
            except Exception as e:
                print(f"   Warning: Batch {batch_idx} failed: {e}")

    return all_results


def _parse_batch(pages: List[str], city: str) -> List[Dict[str, Any]]:
    """Parse a batch of pages with Claude Haiku."""
    llm = ChatAnthropic(
        model=os.getenv("ANTHROPIC_HAIKU_MODEL", "claude-haiku-4-5-20251001"),
        anthropic_api_key=ANTHROPIC_API_KEY,
        temperature=0,
        max_tokens=4000
    )

    prompt = ChatPromptTemplate.from_messages([
        ("system", """You are a location extraction engine focused on finding hidden gems and authentic local spots.

Extract location/attraction information from the web page content provided.

PRIORITY: Focus on unique, interesting places that locals love - NOT generic tourist traps.

Rules:
1. Extract EVERY specific place/location mentioned (museums, parks, viewpoints, neighborhoods, shops, etc.)
2. For each location, extract:
   - name: place name (REQUIRED)
   - address: full address or null
   - neighborhood: neighborhood/area name or null
   - category: type (Museums & Art, Nature & Parks, Hidden Gems, Landmarks, Food & Drink, Shopping, Neighborhoods, Activities)
   - description: why it's special/recommended (1-2 sentences) or null
   - rating: if mentioned, or null
   - price: admission cost if mentioned (e.g., "Free", "$15", "$10-20") or null
   - website: URL or null
   - source: which source this came from (reddit, atlas_obscura, timeout, conde_nast, travel_leisure, web)
   - local_tip: any insider tips mentioned or null

3. PRIORITIZE places described as:
   - "hidden gem", "underrated", "locals only", "off the beaten path"
   - "best kept secret", "must visit", "don't miss"
   - Specific neighborhoods or areas to explore

4. SKIP places that are:
   - Generic chain stores/restaurants
   - Obvious tourist traps mentioned negatively
   - Places without enough detail to be useful

5. Focus on {city} locations only

OUTPUT FORMAT - Return ONLY valid JSON:
{{
  "locations": [
    {{"name": "...", "address": null, "neighborhood": null, "category": "Hidden Gems", "description": "...", "rating": null, "price": null, "website": null, "source": "reddit", "local_tip": null}}
  ]
}}"""),
        ("human", """Parse this content and extract all interesting locations in {city}:

{web_pages}

Return locations as JSON. Focus on hidden gems and local favorites.""")
    ])

    chain = prompt | llm

    try:
        response = chain.invoke({
            "web_pages": "\n\n---\n\n".join(pages),
            "city": city
        })

        content = response.content.strip()

        # Remove markdown code blocks if present
        if content.startswith("```"):
            content = content.split("```")[1]
            if content.startswith("json"):
                content = content[4:]
            content = content.strip()

        # Find JSON block
        json_start = content.find("{")
        if json_start > 0:
            content = content[json_start:]
        json_end = content.rfind("}")
        if json_end > 0:
            content = content[:json_end + 1]

        data = json.loads(content)
        return data.get("locations", [])

    except Exception as e:
        record_request_exception("Anthropic (Claude)", e)
        print(f"   Warning: Parse error: {e}")
        return []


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

    return unique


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
