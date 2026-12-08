import time

import categories
import geocode


def test_event_category_variants_merge():
    for label in ("Arts", "Arts & Culture", "Arts & Theatre", "Theatre", "arts and culture", "Performing Arts"):
        assert categories.normalize_event_category(label) == "Arts & Theatre"
    assert categories.normalize_event_category("Nature") == "Outdoors"
    assert categories.normalize_event_category("Music & Concerts") == "Music"
    assert categories.normalize_event_category("Weird Stuff") == "Weird Stuff"
    assert categories.normalize_event_category(None) is None
    items = [{"category": "Arts"}, {"name": "no category"}]
    categories.normalize_event_categories(items)
    assert items[0]["category"] == "Arts & Theatre" and "category" not in items[1]


def test_reuse_known_coords_from_other_results():
    sections = {
        "locations": [
            {"name": "Denver Botanic Gardens", "lat": 39.73, "lng": -104.96},
            {"name": "Denver Botanic Gardens Chatfield Farms"},
        ],
        "events": [
            {"name": "Zoo Lights", "venue": "Denver Botanic Gardens Chatfield Farms"},
            {"name": "Holiday market", "venue": "Stanley Marketplace"},
        ],
        "dining": [{"name": "Old Town"}],
    }
    sections["locations"].append({"name": "Old Town Square", "lat": 40.5, "lng": -105.0})
    filled = geocode.reuse_known_coords(sections)
    assert sections["locations"][1]["lat"] == 39.73
    assert sections["events"][0]["lat"] == 39.73
    assert "lat" not in sections["events"][1]
    # short/ambiguous names don't match by prefix
    assert "lat" not in sections["dining"][0]
    assert filled == 2


def test_cached_nominatim_results_are_applied_without_network(monkeypatch):
    calls = []
    monkeypatch.setattr(geocode, "_nominatim", lambda *a: calls.append(a) or (40.1, -105.1))
    monkeypatch.setattr(geocode, "ENABLED", True)
    geocode._cache.clear()
    geocode._pending.clear()
    city = "Fort Collins Test"
    key = geocode._cache_key("Moby Arena", city)
    geocode._cache[key] = (40.5757, -105.0932)
    items = [{"name": "CSU game", "venue": "Moby Arena"}, {"name": "No venue"}]
    filled, queued = geocode.apply_cached_and_enqueue("events", items, city, (40.58, -105.08))
    assert filled == 1 and queued == 0
    assert items[0]["lat"] == 40.5757 and items[0]["geo_source"] == "nominatim"
    assert calls == []


def test_uncached_lookup_is_queued_once(monkeypatch):
    monkeypatch.setattr(geocode, "_ensure_worker", lambda: None)  # don't start the real worker
    monkeypatch.setattr(geocode, "ENABLED", True)
    geocode._cache.clear()
    geocode._pending.clear()
    while not geocode._queue.empty():
        geocode._queue.get()
    items = [{"name": "A", "venue": "Some Hall"}, {"name": "B", "venue": "Some Hall"}]
    _, q1 = geocode.apply_cached_and_enqueue("events", items, "Nowhere", None)
    _, q2 = geocode.apply_cached_and_enqueue("events", items, "Nowhere", None)
    assert q1 == 1 and q2 == 0
    assert geocode._queue.qsize() == 1
    geocode._pending.clear()
    while not geocode._queue.empty():
        geocode._queue.get()
