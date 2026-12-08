"""Round 3: caching flag, rate limit + Google budget, Fri-Sun dates, custom
dates, city validation, streaming, Parallel /v1 payloads, Google cost cuts."""
import json
from datetime import datetime

import pytest
import requests
from fastapi.testclient import TestClient

import api
import attractions
import cache
import parallel_search
import quota
import runner
from conftest import tool_globals


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError(f"unexpected network call: {args[:1]}")

    monkeypatch.setattr(requests, "get", boom)
    monkeypatch.setattr(requests, "post", boom)
    quota.search_limiter.reset()
    quota.google_budget.reset()
    yield
    quota.search_limiter.reset()


def _freeze(monkeypatch, iso):
    monkeypatch.setattr(runner, "_today_in", lambda tz: datetime.fromisoformat(iso))


# ---------------------------------------------------------------- caching
def test_cache_is_off_by_default_even_with_redis_url(monkeypatch):
    monkeypatch.delenv("CACHE_ENABLED", raising=False)
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setattr(cache, "_redis_client", None)
    monkeypatch.setattr(cache, "_connection_attempted", False)
    assert cache.get_redis() is None
    assert cache.get_cached("x", "Denver") is None
    assert cache.set_cached("x", "Denver", [1]) is False
    assert TestClient(api.app).get("/cache-status").json()["enabled"] is False


# ---------------------------------------------------------------- dates
@pytest.mark.parametrize("today,weekend,expected", [
    ("2026-12-07T09:00", "this", ("2026-12-11", "2026-12-13")),   # Monday -> Fri-Sun
    ("2026-12-10T22:00", "this", ("2026-12-11", "2026-12-13")),   # Thursday night
    ("2026-12-11T15:00", "this", ("2026-12-11", "2026-12-13")),   # Friday afternoon: still this weekend
    ("2026-12-12T10:00", "this", ("2026-12-12", "2026-12-13")),   # Saturday: rest of weekend
    ("2026-12-13T10:00", "this", ("2026-12-13", "2026-12-13")),   # Sunday
    ("2026-12-07T09:00", "next", ("2026-12-18", "2026-12-20")),
    ("2026-12-12T10:00", "next", ("2026-12-18", "2026-12-20")),
    ("2026-12-07T09:00", "two-weeks", ("2026-12-25", "2026-12-27")),
])
def test_weekend_is_friday_to_sunday(monkeypatch, today, weekend, expected):
    _freeze(monkeypatch, today)
    assert runner.get_weekend_dates(weekend) == expected


def test_custom_dates_validation(monkeypatch):
    _freeze(monkeypatch, "2026-12-07T09:00")
    assert runner.validate_custom_dates("2026-12-24", "2026-12-26") == ("2026-12-24", "2026-12-26")
    for start, end, msg in [
        ("2026-12-26", "2026-12-24", "on or after"),
        ("2026-12-01", "2026-12-20", "7 days"),
        ("2026-11-01", "2026-11-02", "past"),
        ("2028-01-01", "2028-01-02", "next year"),
        ("12/24/2026", "2026-12-26", "YYYY-MM-DD"),
    ]:
        with pytest.raises(ValueError, match=msg):
            runner.validate_custom_dates(start, end)


def _stub_pipeline(monkeypatch, seen):
    def fake(city, coords, start_date, end_date, emit):
        seen.update(city=city, coords=coords, start=start_date, end=end_date)
        emit({"type": "meta", "city": city, "start_date": start_date, "end_date": end_date, "coordinates": None})
        emit({"type": "done", "errors": [], "timings_ms": {}})
    monkeypatch.setattr(api, "run_pipeline", fake)


def test_custom_dates_reach_the_pipeline(monkeypatch):
    _freeze(monkeypatch, "2026-12-07T09:00")
    seen = {}
    _stub_pipeline(monkeypatch, seen)
    resp = TestClient(api.app).post("/search", json={"city": "Denver", "start_date": "2026-12-24", "end_date": "2026-12-26"})
    assert resp.status_code == 200, resp.text
    assert (seen["start"], seen["end"]) == ("2026-12-24", "2026-12-26")
    assert resp.json()["start_date"] == "2026-12-24"


def test_bad_custom_dates_are_a_clear_400(monkeypatch):
    _freeze(monkeypatch, "2026-12-07T09:00")
    resp = TestClient(api.app).post("/search", json={"city": "Denver", "start_date": "2026-12-26", "end_date": "2026-12-24"})
    assert resp.status_code == 400 and "on or after" in resp.json()["detail"]
    resp = TestClient(api.app).post("/search", json={"city": "Denver", "start_date": "2026-12-26"})
    assert resp.status_code == 400 and "both" in resp.json()["detail"]


# ---------------------------------------------------------------- city validation
def test_junk_city_is_rejected_not_new_york(monkeypatch):
    calls = []

    def fake_get(url, params=None, **kw):
        calls.append(params)
        resp = requests.Response()
        resp.status_code = 200
        resp._content = b"[]"
        return resp

    monkeypatch.setattr(requests, "get", fake_get)
    client = TestClient(api.app)
    resp = client.post("/search", json={"city": "asdfghjkl"})
    assert resp.status_code == 400
    assert "couldn't find a US city" in resp.json()["detail"]
    assert calls and calls[0]["countrycodes"] == "us"

    resp = client.post("/search", json={"city": "<script>alert(1)</script>"})
    assert resp.status_code == 400 and "US city" in resp.json()["detail"]


def test_city_with_state_suffix_uses_known_coords(monkeypatch):
    seen = {}
    _stub_pipeline(monkeypatch, seen)
    resp = TestClient(api.app).post("/search", json={"city": "Fort Collins, CO"})
    assert resp.status_code == 200
    assert seen["city"] == "Fort Collins" and seen["coords"] == (40.5853, -105.0844)


def test_geocoder_outage_does_not_block_search(monkeypatch):
    def down(*a, **k):
        raise requests.ConnectionError("down")
    monkeypatch.setattr(requests, "get", down)
    seen = {}
    _stub_pipeline(monkeypatch, seen)
    resp = TestClient(api.app).post("/search", json={"city": "Smallville"})
    assert resp.status_code == 200 and seen["coords"] is None


# ---------------------------------------------------------------- rate limiting / budget
def test_rate_limit_is_generous_but_real(monkeypatch):
    assert quota.search_limiter.limit >= 30 and quota.search_limiter.window <= 600
    seen = {}
    _stub_pipeline(monkeypatch, seen)
    monkeypatch.setattr(quota.search_limiter, "limit", 3)
    client = TestClient(api.app)
    hdr = {"X-Forwarded-For": "203.0.113.7"}
    codes = [client.post("/search", json={"city": "Denver"}, headers=hdr).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    resp = client.post("/search", json={"city": "Denver"}, headers=hdr)
    assert int(resp.headers["Retry-After"]) > 0 and "Try again" in resp.json()["detail"]
    # a different client is unaffected
    assert client.post("/search", json={"city": "Denver"}, headers={"X-Forwarded-For": "198.51.100.2"}).status_code == 200


def test_rate_limiter_window_slides():
    lim = quota.RateLimiter(2, 60)
    assert lim.check("a", now=0)[0] and lim.check("a", now=1)[0]
    assert lim.check("a", now=2) == (False, 59)
    assert lim.check("a", now=61)[0]


def test_google_daily_budget_skips_google_with_clear_error(monkeypatch):
    budget = quota.DailyBudget(2)
    g = tool_globals(runner.TOOLS["search_google_places"])
    monkeypatch.setitem(g, "GOOGLE_PLACES_KEY", "dummy")
    monkeypatch.setitem(g, "google_budget", budget)
    posts = []

    def fake_post(url, **kw):
        posts.append(kw["json"]["textQuery"])
        resp = requests.Response()
        resp.status_code = 200
        resp._content = b'{"places": []}'
        return resp

    monkeypatch.setattr(requests, "post", fake_post)
    import diagnostics
    errs = diagnostics.start_collection()
    runner.TOOLS["search_google_places"].invoke({"city": "Denver", "neighborhoods": ["LoDo", "RiNo", "Highlands"]})
    assert len(posts) == 2  # third query blocked by the cap
    assert any(e["type"] == "rate_limit" and "budget" in e["message"] for e in errs)


# ---------------------------------------------------------------- Google cost cuts
def _count_google_posts(monkeypatch, tool_name, args):
    g = tool_globals(runner.TOOLS[tool_name])
    monkeypatch.setitem(g, "GOOGLE_PLACES_KEY", "dummy")
    sent = []

    def fake_post(url, headers=None, json=None, **kw):
        sent.append((json, headers["X-Goog-FieldMask"]))
        resp = requests.Response()
        resp.status_code = 200
        resp._content = b'{"places": []}'
        return resp

    monkeypatch.setattr(requests, "post", fake_post)
    runner.TOOLS[tool_name].invoke(args)
    return sent


def test_dining_uses_at_most_three_google_calls(monkeypatch):
    sent = _count_google_posts(monkeypatch, "search_google_places",
                               {"city": "Denver", "neighborhoods": ["LoDo", "RiNo", "Highlands", "Baker", "Five Points"]})
    assert len(sent) == 3
    assert all(body["maxResultCount"] == 20 for body, _ in sent)


def test_google_attractions_fallback_is_three_calls_without_atmosphere_fields(monkeypatch):
    sent = _count_google_posts(monkeypatch, "search_google_places_attractions", {"city": "Denver"})
    assert len(sent) == 3
    mask = sent[0][1]
    assert "editorialSummary" not in mask and "photos" not in mask and "places.location" in mask


# ---------------------------------------------------------------- Parallel
def test_parallel_search_uses_v1_payload(monkeypatch):
    monkeypatch.setenv("PARALLEL_API_KEY", "test-key")
    captured = {}

    def fake_post(url, headers=None, json=None, **kw):
        captured.update(url=url, headers=headers, json=json)
        resp = requests.Response()
        resp.status_code = 200
        resp._content = b'{"results": [{"url": "https://eater.com/x", "title": "T", "excerpts": ["e"]}]}'
        return resp

    monkeypatch.setattr(requests, "post", fake_post)
    out = parallel_search.search_web("objective", ["a", "b", "c", "d", "e", "f"], max_results=7)
    assert captured["url"].endswith("/v1/search")
    assert captured["json"]["advanced_settings"] == {"max_results": 7}
    assert "max_results" not in captured["json"] and len(captured["json"]["search_queries"]) == 5
    assert "parallel-beta" not in captured["headers"]
    assert out["results"][0]["title"] == "T"


def test_parallel_places_attractions_are_merged_and_formatted(monkeypatch):
    monkeypatch.setenv("PARALLEL_API_KEY", "test-key")

    def fake_post(url, headers=None, json=None, **kw):
        assert url.endswith("/v1/places/search") and json["location"] == "Denver"
        q = json["query"]
        places = [
            {"name": "Denver Art Museum", "address": "100 W 14th Ave", "latitude": 39.73, "longitude": -104.98,
             "rating": "excellent", "url": "https://denverartmuseum.org", "description": "Art",
             "opening_hours": {"monday": [{"opens": "10:00", "closes": "17:00"}], "tuesday": []}},
            {"name": f"Only {q}", "address": "x", "rating": "good"},
        ]
        resp = requests.Response()
        resp.status_code = 200
        resp._content = json_dumps({"results": places}).encode()
        return resp

    json_dumps = json.dumps
    monkeypatch.setattr(requests, "post", fake_post)
    out = attractions.search_attractions("Denver", (39.7, -104.9))
    names = [p["name"] for p in out]
    assert names.count("Denver Art Museum") == 1
    assert len(out) == 1 + len(attractions.ATTRACTION_QUERIES)
    dam = out[0]
    assert dam["lat"] == 39.73 and dam["rating_tier"] == "excellent" and dam["source"] == "parallel_places"
    assert dam["hours"] == ["Monday: 10:00 AM – 5:00 PM", "Tuesday: Closed"]
    assert "google.com/maps" in dam["google_maps_url"]


# ---------------------------------------------------------------- streaming
def _stub_fetchers(monkeypatch, web=True):
    tm = [{"name": "Show", "date": "2026-12-11"}, {"name": "Leaked Thursday", "date": "2026-12-10"}]
    monkeypatch.setattr(runner, "fetch_concerts", lambda *a: {"data": tm, "error": None, "source": "Ticketmaster"})
    monkeypatch.setattr(runner, "fetch_events_ticketmaster", lambda *a: {"data": tm, "error": None, "source": "Ticketmaster"})
    monkeypatch.setattr(runner, "fetch_events_web", lambda *a: {"data": ["page"] if web else [], "error": None, "source": "Web Search"})
    monkeypatch.setattr(runner, "fetch_neighborhoods", lambda *a: ["LoDo"])
    monkeypatch.setattr(runner, "fetch_restaurants_google", lambda *a: {"data": [{"name": "R"}], "error": None, "source": "Google Places"})
    monkeypatch.setattr(runner, "fetch_restaurants_web", lambda *a: {"data": ["page"] if web else [], "error": None, "source": "Web Search"})
    monkeypatch.setattr(runner, "fetch_locations_places", lambda *a: {"data": [{"name": "P"}], "error": None, "source": "Parallel Places"})
    monkeypatch.setattr(runner, "fetch_locations_web", lambda *a: {"data": ["page"] if web else [], "error": {"type": "auth", "message": "HTTP 401"} if not web else None, "source": "Web Search"})
    monkeypatch.setattr(runner, "extract_events_web_data", lambda web, *a: [{"name": "Web event"}])
    monkeypatch.setattr(runner, "merge_events_data", lambda tm, web: tm + web)
    monkeypatch.setattr(runner, "aggregate_restaurants_data", lambda g, w, *a: g + [{"name": "Web R"}])
    monkeypatch.setattr(runner, "aggregate_locations_data", lambda g, w, *a: g + [{"name": "Web P"}])


def _stream(client, body):
    with client.stream("POST", "/search/stream", json=body) as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("application/x-ndjson")
        return [json.loads(line) for line in resp.iter_lines() if line]


def test_stream_emits_partial_then_final_sections(monkeypatch):
    _freeze(monkeypatch, "2026-12-07T09:00")
    _stub_fetchers(monkeypatch)
    events = _stream(TestClient(api.app), {"city": "Denver"})
    assert events[0]["type"] == "meta" and events[0]["start_date"] == "2026-12-11"
    assert events[-1]["type"] == "done"
    finals = {e["category"]: e for e in events if e["type"] == "section" and e["final"]}
    assert set(finals) == {"concerts", "events", "dining", "locations"}
    # Ticketmaster's off-by-one-day item is dropped
    assert [c["name"] for c in finals["concerts"]["items"]] == ["Show"]
    assert finals["events"]["items"][-1]["name"] == "Web event"
    for cat in ("events", "dining", "locations"):
        kinds = [e["final"] for e in events if e.get("category") == cat]
        assert kinds == [False, True], (cat, kinds)
    assert "total" in events[-1]["timings_ms"]


def test_stream_without_web_results_finalizes_from_sources(monkeypatch):
    _stub_fetchers(monkeypatch, web=False)
    events = _stream(TestClient(api.app), {"city": "Denver"})
    finals = {e["category"]: e["items"] for e in events if e["type"] == "section" and e["final"]}
    assert finals["dining"] == [{"name": "R"}] and finals["locations"] == [{"name": "P"}]
    assert any(e["source"] == "Web Search" and e["type"] == "auth" for e in events[-1]["errors"])


def test_blocking_search_matches_stream(monkeypatch):
    _stub_fetchers(monkeypatch)
    body = TestClient(api.app).post("/search", json={"city": "Denver"}).json()
    assert [e["name"] for e in body["events"]][-1] == "Web event"
    assert body["dining"][-1]["name"] == "Web R" and body["locations"][-1]["name"] == "Web P"


def test_stream_validation_errors_are_plain_json(monkeypatch):
    def empty(url, params=None, **kw):
        resp = requests.Response()
        resp.status_code = 200
        resp._content = b"[]"
        return resp
    monkeypatch.setattr(requests, "get", empty)
    resp = TestClient(api.app).post("/search/stream", json={"city": "Qwzxv"})
    assert resp.status_code == 400 and "couldn't find" in resp.json()["detail"]


def test_cors_allows_vercel_previews_but_not_others():
    client = TestClient(api.app)
    ok = client.options("/search", headers={"Origin": "https://weekender-app-git-x-lelands-projects-8dee32e3.vercel.app",
                                            "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin", "").endswith(".vercel.app")
    bad = client.options("/search", headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in bad.headers
