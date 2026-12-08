"""Dedupe tweaks that came with the faster web-pick extraction."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load(agent, module):
    import importlib.util
    path = os.path.join(ROOT, "Langchain", agent, "tools", f"{module}.py")
    agent_dir = os.path.join(ROOT, "Langchain", agent)
    sys.path.insert(0, agent_dir)
    sys.path.insert(0, os.path.join(ROOT, "weekender"))
    try:
        spec = importlib.util.spec_from_file_location(f"{agent.replace(' ', '_')}_{module}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.remove(agent_dir)


def test_events_same_day_venue_variants_merge_but_different_venues_stay():
    agg = _load("Events Agent", "aggregation")
    events = [
        {"name": "Saturday Night Lights", "date": "2026-12-12", "venue": "Cherry Creek North (district-wide)", "time": "17:00"},
        {"name": "Saturday Night Lights", "date": "2026-12-12", "venue": "Cherry Creek North"},
        {"name": "A Colorado Christmas", "date": "2026-12-11", "venue": None},
        {"name": "A Colorado Christmas", "date": "2026-12-11", "venue": "Boettcher Concert Hall"},
        {"name": "Holidays on Ice", "date": "2026-12-11", "venue": "Family Sports Center"},
        {"name": "Holidays on Ice", "date": "2026-12-11", "venue": "Sport Complex"},
        {"name": "Garden of Lights", "date": "2026-12-11", "venue": "Gardens"},
        {"name": "Garden of Lights", "date": "2026-12-12", "venue": "Gardens"},
    ]
    out = agg.merge_events(events)
    names = [(e["name"], e["date"]) for e in out]
    assert names.count(("Saturday Night Lights", "2026-12-12")) == 1
    assert names.count(("A Colorado Christmas", "2026-12-11")) == 1
    assert names.count(("Holidays on Ice", "2026-12-11")) == 2  # two different rinks
    assert names.count(("Garden of Lights", "2026-12-11")) == 1
    assert names.count(("Garden of Lights", "2026-12-12")) == 1  # different days stay
    acc = next(e for e in out if e["name"] == "A Colorado Christmas")
    assert acc["venue"] == "Boettcher Concert Hall"


def test_locations_web_pick_without_address_merges_into_places_record():
    agg = _load("Locations Agent", "aggregation")
    locs = [
        {"name": "Denver Art Museum", "address": "100 W 14th Ave Pkwy, Denver", "source": "parallel_places", "rating": 4.7},
        {"name": "The Denver Art Museum", "source": "web", "description": "World-class art"},
        {"name": "City Park", "address": "2001 Colorado Blvd", "source": "parallel_places"},
        {"name": "City Park", "address": "Somewhere Else Rd", "source": "web"},
    ]
    out = agg._deduplicate(locs)
    dam = [l for l in out if "art museum" in l["name"].lower()]
    assert len(dam) == 1
    assert dam[0]["source"] == "parallel_places" and dam[0]["address"]
    assert dam[0]["description"] == "World-class art"
    assert len([l for l in out if l["name"] == "City Park"]) == 2  # conflicting addresses kept
