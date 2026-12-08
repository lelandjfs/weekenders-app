"""
Aggregation Tool for LangChain Events Agent
=============================================

LangChain-compatible tool for aggregating and deduplicating event results.
Uses Claude Haiku to parse web pages and combine with Ticketmaster data.

Optimized with:
- Pre-filtering to extract only event-relevant content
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
    """Input schema for event aggregation."""
    ticketmaster_results: List[Dict[str, Any]] = Field(
        description="Structured results from Ticketmaster"
    )
    web_page_contents: List[str] = Field(
        description="Raw page contents from web search"
    )
    city: str = Field(description="City name for context")
    start_date: str = Field(description="Start date for filtering")
    end_date: str = Field(description="End date for filtering")


@tool(args_schema=AggregationInput)
@traceable(name="aggregate_events_llm", run_type="chain")
def aggregate_events(
    ticketmaster_results: List[Dict[str, Any]],
    web_page_contents: List[str],
    city: str,
    start_date: str,
    end_date: str
) -> List[Dict[str, Any]]:
    """
    Aggregate event results from multiple sources.

    Uses Claude Haiku to parse web pages, then combines with
    Ticketmaster results and deduplicates.

    Args:
        ticketmaster_results: Structured results from Ticketmaster
        web_page_contents: Raw page contents from web search
        city: City name for context
        start_date: Start date for filtering
        end_date: End date for filtering

    Returns:
        Deduplicated, sorted list of events
    """
    all_events = []

    # Add Ticketmaster results directly (already structured)
    for e in ticketmaster_results:
        e["source"] = "ticketmaster"
        all_events.append(e)

    print(f"   -> Starting with {len(ticketmaster_results)} Ticketmaster events")

    # Parse web pages with Claude Haiku (with filtering and batching)
    if web_page_contents:
        web_events = _parse_web_pages_batched(web_page_contents, city, start_date, end_date)
        all_events.extend(web_events)
        print(f"   -> Added {len(web_events)} events from web sources")

    return merge_events(all_events)


def extract_web_events(web_page_contents: List[str], city: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
    """Claude extraction of web event pages only (no Ticketmaster), so it can run
    while Ticketmaster is still being fetched. Combine with merge_events()."""
    if not web_page_contents:
        return []
    web_events = _parse_web_pages_batched(web_page_contents, city, start_date, end_date)
    print(f"   -> Added {len(web_events)} events from web sources")
    return web_events


def merge_events(all_events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Dedupe Ticketmaster + web events and sort by date, then name (no Claude call)."""
    unique_events = _deduplicate(all_events)
    print(f"   -> After deduplication: {len(unique_events)} unique events")

    # Sort by date, then by name
    unique_events.sort(
        key=lambda x: (x.get("date") or "9999-99-99", x.get("name", "").lower())
    )

    return unique_events


def _parse_web_pages_batched(
    web_pages: List[str],
    city: str,
    start_date: str,
    end_date: str
) -> List[Dict[str, Any]]:
    """Extract web picks with Claude: one page per call, all in parallel, JSON Lines output.

    See weekender/extraction.py (fast, and a cut-off response only loses its last line).
    """
    filtered_pages = []
    for page in web_pages:
        filtered = filter_content(page, 'events', max_lines=100)
        if filtered.strip():
            filtered_pages.append(filtered)
    if not filtered_pages:
        return []
    return extract_pages("events", filtered_pages, city, start_date, end_date)


def _deduplicate(events: List[Dict]) -> List[Dict]:
    """Remove duplicate events based on name + venue similarity."""
    seen = {}
    unique = []

    for e in events:
        name = (e.get("name") or "").lower().strip()
        venue = (e.get("venue") or "").lower().strip()
        date = e.get("date") or ""

        # Create key from name + venue + date
        key = _normalize_key(name, venue, date)

        if key and key not in seen:
            seen[key] = e
            unique.append(e)
        elif key in seen:
            # Merge data if we have more info
            _merge_event_data(seen[key], e)

    return _merge_same_day_variants(unique)


def _venue_words(venue) -> set:
    words = re.sub(r"[^\w\s]", " ", str(venue or "").lower()).split()
    return {w for w in words if w not in ("the", "at", "of", "and")}


def _merge_same_day_variants(events: List[Dict]) -> List[Dict]:
    """Merge same-name, same-date events whose venues are missing or compatible.

    Web pages describe the same event with slightly different venue strings
    ("Cherry Creek North" vs "Cherry Creek North (district-wide)"), or leave the
    venue out. Different venues on the same day (e.g. two ice rinks) stay separate.
    """
    kept: List[Dict] = []
    index: Dict[tuple, List[Dict]] = {}
    for e in events:
        name = " ".join(re.sub(r"[^\w\s]", " ", (e.get("name") or "").lower()).split())
        date = e.get("date") or ""
        group = index.setdefault((name, date), [])
        mine = _venue_words(e.get("venue"))
        target = None
        for other in group:
            theirs = _venue_words(other.get("venue"))
            if not mine or not theirs or mine <= theirs or theirs <= mine:
                target = other
                break
        if target is None:
            group.append(e)
            kept.append(e)
        else:
            _merge_event_data(target, e)
            # Keep the more specific venue text
            if len(str(e.get("venue") or "")) > len(str(target.get("venue") or "")):
                target["venue"] = e["venue"]
    return kept


def _normalize_key(name: str, venue: str, date: str) -> str:
    """Create a normalized key for deduplication."""
    # Remove special characters
    name = re.sub(r"[^\w\s]", "", name)
    venue = re.sub(r"[^\w\s]", "", venue)

    # Remove extra whitespace
    name = " ".join(name.split())
    venue = " ".join(venue.split())

    return f"{name}_{venue}_{date}".lower()


def _merge_event_data(existing: Dict, new: Dict):
    """Merge data from new record into existing, filling in nulls."""
    for key, value in new.items():
        if value is not None and existing.get(key) is None:
            existing[key] = value

    if new.get("description") and not existing.get("description"):
        existing["description"] = new["description"]
