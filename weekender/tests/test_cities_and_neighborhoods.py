import requests

import runner
from conftest import tool_globals


def test_fort_collins_is_a_known_city(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("geocoder called")))
    assert runner.get_coordinates("Fort Collins") == (40.5853, -105.0844)
    assert runner.get_coordinates("fort collins") == (40.5853, -105.0844)


def test_fort_collins_ticketmaster_window_uses_mountain_time():
    start, end = runner.get_local_ticketmaster_dates(40.5853, -105.0844, "2026-12-11", "2026-12-13")
    assert start == "2026-12-11T07:00:00Z"  # local midnight MST = 07:00Z
    assert end == "2026-12-14T06:59:59Z"


def test_neighborhoods_parse_and_no_tavily(monkeypatch):
    nd = tool_globals(runner.TOOLS["discover_neighborhoods"])
    monkeypatch.setitem(nd, "ANTHROPIC_API_KEY", "dummy")

    def no_network(*a, **k):
        raise AssertionError(f"network call: {a[:1]}")

    monkeypatch.setattr(requests, "post", no_network)
    monkeypatch.setattr(requests, "get", no_network)
    # no PARALLEL_API_KEY -> falls straight to the model-knowledge path
    monkeypatch.setitem(nd, "_run_prompt", lambda prompt, variables, n: ["LoDo", "RiNo", "Highlands"][:n])
    names = runner.TOOLS["discover_neighborhoods"].invoke({"city": "Denver", "max_neighborhoods": 2})
    assert names == ["LoDo", "RiNo"]


def test_parse_neighborhoods_handles_code_fences():
    parse = tool_globals(runner.TOOLS["discover_neighborhoods"])["_parse_neighborhoods"]
    assert parse('```json\n{"neighborhoods": ["A", " B ", 3, ""]}\n```', 5) == ["A", "B"]
