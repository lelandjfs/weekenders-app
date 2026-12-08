"""
Normalize event categories
==========================

Ticketmaster labels events "Arts & Theatre" while Claude labels web events
"Arts", "Theatre", "Arts & Culture"... so the Events filter showed near-duplicate
chips. Map the variants onto one label per group.
"""

import re
from typing import Any, Dict, List, Optional

# canonical label -> variants (compared lowercase, "&"/"and" treated the same)
_GROUPS = {
    "Arts & Theatre": {
        "arts", "art", "theatre", "theater", "arts theatre", "arts theater", "arts culture",
        "performing arts", "performing art", "visual arts", "art culture", "culture",
    },
    "Music": {"music", "concert", "concerts", "music concerts", "live music"},
    "Outdoors": {"outdoors", "outdoor", "nature", "outdoor recreation"},
    "Food & Drink": {"food drink", "food", "food and drink", "culinary"},
    "Talks & Classes": {"talks", "talk", "class", "classes", "workshop", "workshops", "lecture", "lectures"},
    "Community": {"community", "community events"},
    "Family": {"family", "kids", "family kids"},
    "Festival": {"festival", "festivals"},
    "Sports": {"sports", "sport"},
    "Comedy": {"comedy"},
    "Film": {"film", "movies", "movie"},
    "Holiday": {"holiday", "holidays"},
    "Nightlife": {"nightlife"},
    "Shopping & Markets": {"shopping", "market", "markets", "shopping markets"},
}

_LOOKUP = {variant: canonical for canonical, variants in _GROUPS.items() for variant in variants}


def _key(label: str) -> str:
    text = label.lower().replace("&", " ").replace("/", " ").replace("+", " ")
    text = re.sub(r"\band\b", " ", text)
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def normalize_event_category(label: Optional[Any]) -> Optional[str]:
    if label is None:
        return None
    text = str(label).strip()
    if not text:
        return None
    canonical = _LOOKUP.get(_key(text))
    if canonical:
        return canonical
    # Unknown labels: tidy casing only ("arts & culture" -> keep as given but stripped)
    return text


def normalize_event_categories(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    for item in items or []:
        if isinstance(item, dict) and item.get("category") is not None:
            item["category"] = normalize_event_category(item["category"])
    return items
