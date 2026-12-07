"""
Neighborhood Discovery Tool for LangChain
==========================================

LangChain-compatible tool for discovering trendy food neighborhoods.

Strategy (no Tavily):
1. If Parallel AI is configured, search it for food-neighborhood articles and
   have Claude Haiku extract the neighborhood names.
2. Otherwise (or if that finds nothing), ask Claude Haiku directly for the
   city's best-known food neighborhoods from its own knowledge.
3. If neither is possible, return [] and the dining search falls back to
   city-wide queries.
"""

import json
from typing import List
from pydantic import BaseModel, Field
from langchain_core.tools import tool
from langchain_anthropic import ChatAnthropic
from langchain_core.prompts import ChatPromptTemplate
from langsmith import traceable

import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import ANTHROPIC_API_KEY, MAX_NEIGHBORHOODS

sys.path.append(os.path.join(os.path.dirname(__file__), "..", "..", "..", "weekender"))
try:
    from diagnostics import record_error
except ImportError:  # tool used standalone, outside the Weekender API
    def record_error(*args, **kwargs):
        pass
try:
    from parallel_search import search_web
except ImportError:  # parallel_search not on the path
    search_web = None


class NeighborhoodDiscoveryInput(BaseModel):
    """Input schema for neighborhood discovery."""
    city: str = Field(description="City name to discover neighborhoods for")
    max_neighborhoods: int = Field(
        default=5,
        description="Maximum number of neighborhoods to return"
    )


def _haiku():
    return ChatAnthropic(
        model=os.getenv("ANTHROPIC_HAIKU_MODEL", "claude-haiku-4-5-20251001"),
        anthropic_api_key=ANTHROPIC_API_KEY,
        temperature=0,
        max_tokens=1000
    )


def _search_for_content(city: str) -> List[str]:
    """Fetch food-neighborhood text via Parallel AI. Returns [] if unavailable."""
    if search_web is None or not os.getenv("PARALLEL_API_KEY"):
        return []

    result = search_web(
        f"Find which neighborhoods in {city} are best known for restaurants and dining, "
        "according to local sources such as Reddit, Eater, and The Infatuation.",
        [f"best food neighborhoods {city}", f"{city} neighborhoods to eat reddit"],
        max_results=8,
    )

    content = []
    for item in result.get("results", []):
        excerpts = " ".join(item.get("excerpts", []) or [])
        text = f"{item.get('title', '')} {excerpts}".strip()
        if text:
            content.append(text)
    return content


@tool(args_schema=NeighborhoodDiscoveryInput)
@traceable(name="discover_neighborhoods_api", run_type="tool")
def discover_neighborhoods(city: str, max_neighborhoods: int = 5) -> List[str]:
    """
    Discover trendy food neighborhoods in a city.

    Uses Parallel AI web search plus Claude Haiku when available, otherwise
    asks Claude Haiku from its own knowledge.

    Args:
        city: City name (e.g., "San Francisco", "New York")
        max_neighborhoods: Maximum neighborhoods to return

    Returns:
        List of neighborhood names
    """
    if max_neighborhoods is None:
        max_neighborhoods = MAX_NEIGHBORHOODS

    print(f"   → Discovering neighborhoods for {city}...")

    if not ANTHROPIC_API_KEY:
        record_error("Anthropic (Claude)", "config", "ANTHROPIC_API_KEY is not configured")
        print("   ⚠️ No Anthropic key, will search city-wide")
        return []

    neighborhoods: List[str] = []

    content = _search_for_content(city)
    if content:
        neighborhoods = _extract_with_haiku(content, city, max_neighborhoods)

    if not neighborhoods:
        neighborhoods = _suggest_with_haiku(city, max_neighborhoods)

    if neighborhoods:
        print(f"   ✅ Found {len(neighborhoods)} neighborhoods: {', '.join(neighborhoods)}")
    else:
        print(f"   ⚠️ No neighborhoods found, will search city-wide")

    return neighborhoods


def _parse_neighborhoods(text: str, max_neighborhoods: int) -> List[str]:
    """Pull {"neighborhoods": [...]} out of a model response."""
    content = text.strip()

    # Remove markdown code blocks if present
    if content.startswith("```"):
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]
        content = content.strip()

    json_start = content.find("{")
    json_end = content.rfind("}") + 1
    if json_start >= 0 and json_end > json_start:
        content = content[json_start:json_end]

    data = json.loads(content)
    names = [n.strip() for n in data.get("neighborhoods", []) if isinstance(n, str) and n.strip()]
    return names[:max_neighborhoods]


def _run_prompt(prompt: ChatPromptTemplate, variables: dict, max_neighborhoods: int) -> List[str]:
    try:
        response = (prompt | _haiku()).invoke(variables)
        return _parse_neighborhoods(response.content, max_neighborhoods)
    except Exception as e:
        print(f"   ⚠️ Haiku neighborhood error: {type(e).__name__}")
        record_error("Anthropic (Claude)", "error", f"Neighborhood discovery failed: {type(e).__name__}")
        return []


def _extract_with_haiku(
    search_results: List[str],
    city: str,
    max_neighborhoods: int
) -> List[str]:
    """
    Use Claude Haiku to extract neighborhood names from search results.
    """
    prompt = ChatPromptTemplate.from_messages([
        ("system", """You are a neighborhood extraction engine. Extract ONLY actual neighborhood names from the search results.

Rules:
1. Only extract real neighborhood names in {city}
2. Do NOT include generic words like "Property", "Screening", "Bakeries", "Restaurant", etc.
3. Do NOT include city names, state names, or country names
4. Focus on neighborhoods known for good food/dining
5. Return the top {max_neighborhoods} most frequently mentioned neighborhoods

OUTPUT FORMAT - Return ONLY valid JSON:
{{"neighborhoods": ["Neighborhood1", "Neighborhood2", "Neighborhood3"]}}"""),
        ("human", """Extract neighborhood names from these search results about food areas in {city}:

{content}

Return neighborhoods as JSON.""")
    ])

    combined = "\n\n".join(search_results)[:8000]
    return _run_prompt(
        prompt,
        {"content": combined, "city": city, "max_neighborhoods": max_neighborhoods},
        max_neighborhoods,
    )


def _suggest_with_haiku(city: str, max_neighborhoods: int) -> List[str]:
    """
    Ask Claude Haiku for the city's best-known food neighborhoods (no web search).
    """
    prompt = ChatPromptTemplate.from_messages([
        ("system", """You are a local food guide. List the neighborhoods in {city} that are best known for restaurants and dining.

Rules:
1. Only list real, well-known neighborhoods or districts that you are confident exist in {city}
2. Do NOT include city names, state names, or generic words like "Downtown Area" unless it is the established name (e.g. "Downtown")
3. If you do not recognize {city} as a real place or are unsure, return an empty list
4. Return at most {max_neighborhoods}, most food-famous first

OUTPUT FORMAT - Return ONLY valid JSON:
{{"neighborhoods": ["Neighborhood1", "Neighborhood2"]}}"""),
        ("human", "Best food neighborhoods in {city}?")
    ])

    return _run_prompt(prompt, {"city": city, "max_neighborhoods": max_neighborhoods}, max_neighborhoods)
