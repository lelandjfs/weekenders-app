"""Missing/failed API keys must show up in /search `errors`, not fail silently."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
import requests

import diagnostics
import runner
from conftest import tool_globals


@pytest.fixture(autouse=True)
def no_network_no_cache(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError(f"unexpected network call: {args[:1]}")

    monkeypatch.setattr(requests, "get", boom)
    monkeypatch.setattr(requests, "post", boom)
    monkeypatch.setattr(runner, "get_cached", lambda *a, **k: None)
    monkeypatch.setattr(runner, "set_cached", lambda *a, **k: None)


def _sources(results, kind=None):
    return {e["source"] for e in results["errors"] if kind is None or e["type"] == kind}


def test_missing_keys_are_reported():
    results = runner.run_all_agents("Denver", "this")  # Denver coords are hardcoded: no geocoding call
    config_sources = _sources(results, "config")
    assert "Ticketmaster" in config_sources
    assert "Google Places" in config_sources
    assert "Parallel AI web search" in config_sources
    assert "Anthropic (Claude)" in config_sources
    # no duplicates despite 8 Google queries / several Parallel calls
    assert len(results["errors"]) == len({(e["source"], e["type"], e["message"]) for e in results["errors"]})
    # nothing leaks a key value or URL
    assert all("apikey" not in e["message"].lower() and "http" not in e["message"].lower().replace("http ", "") for e in results["errors"])


def test_ticketmaster_auth_failure_is_classified(monkeypatch):
    for tool_name in ("search_ticketmaster", "search_ticketmaster_events"):
        g = tool_globals(runner.TOOLS[tool_name])
        key_name = next(k for k in ("TICKETMASTER_API_KEY", "TICKETMASTER_KEY") if k in g)
        monkeypatch.setitem(g, key_name, "dummy")

    def fake_get(url, **kwargs):
        resp = requests.Response()
        resp.status_code = 401
        resp.url = url + "?apikey=SECRET"
        return resp

    monkeypatch.setattr(requests, "get", fake_get)
    results = runner.run_all_agents("Denver", "this")
    tm_errors = [e for e in results["errors"] if e["source"] == "Ticketmaster"]
    assert tm_errors and {e["type"] for e in tm_errors} == {"auth"}
    assert "SECRET" not in str(results["errors"])


def test_google_rate_limit_is_classified(monkeypatch):
    for tool_name in ("search_google_places", "search_google_places_attractions"):
        g = tool_globals(runner.TOOLS[tool_name])
        monkeypatch.setitem(g, "GOOGLE_PLACES_KEY", "dummy")

    def fake_post(url, **kwargs):
        resp = requests.Response()
        resp.status_code = 429
        return resp

    monkeypatch.setattr(requests, "post", fake_post)
    results = runner.run_all_agents("Denver", "this")
    g_errors = [e for e in results["errors"] if e["source"] == "Google Places"]
    assert g_errors and g_errors[0]["type"] == "rate_limit"


def test_empty_results_are_not_cached(monkeypatch):
    stored = []
    monkeypatch.setattr(runner, "set_cached", lambda *a, **k: stored.append(a))
    runner.fetch_events_web("Denver", "2026-12-10", "2026-12-12")  # no Parallel key -> []
    assert stored == []


def test_collector_is_shared_with_worker_threads_and_isolated_between_requests():
    errors = diagnostics.start_collection()
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = [diagnostics.submit_with_context(ex, diagnostics.record_error, f"s{i}", "error", "m") for i in range(3)]
        [f.result() for f in futs]
    assert len(errors) == 3

    other = {}

    def other_request():
        other["errors"] = diagnostics.start_collection()
        diagnostics.record_error("only-other", "error", "m")

    t = threading.Thread(target=other_request)
    t.start()
    t.join()
    assert len(other["errors"]) == 1 and len(errors) == 3


def test_record_error_is_noop_without_collection():
    import contextvars

    contextvars.copy_context().run(lambda: diagnostics.record_error("x", "error", "m"))  # must not raise
