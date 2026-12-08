"""Fast Claude web-pick extraction: JSON Lines parsing, page splitting, cleanup."""
import extraction


def test_parse_jsonl_skips_truncated_last_line_and_fences():
    text = (
        "```json\n"
        '{"name": "First Friday", "venue": "Old Town", "date": "2026-12-11"}\n'
        '{"name": "Garden of Lights", "venue": "null"}\n'
        '{"name": "Cut off ev\n'
        "```"
    )
    items = extraction.parse_jsonl(text)
    assert [i["name"] for i in items] == ["First Friday", "Garden of Lights"]
    assert items[1]["venue"] is None


def test_parse_jsonl_ignores_prose_and_nameless_objects():
    text = 'Here are the events:\n{"venue": "no name"}\n- {"name": "Parade"}\n[]'
    assert [i["name"] for i in extraction.parse_jsonl(text)] == ["Parade"]


def test_split_page_repeats_header_and_keeps_all_lines():
    header = "SOURCE: web\nURL: https://example.com\nTITLE: Things to do"
    body = [f"Place number {i} " + "x" * 60 for i in range(90)]
    page = header + "\n" + "\n".join(body)
    chunks = extraction.split_page(page, 2500)
    assert len(chunks) >= 2
    for c in chunks:
        assert c.startswith(header)
    joined = "\n".join(chunks)
    for line in body:
        assert joined.count(line) == 1
    assert extraction.page_source(chunks[-1]) == "web"


def test_split_page_leaves_short_pages_alone():
    page = "SOURCE: web\nURL: u\nTITLE: t\nshort"
    assert extraction.split_page(page, 2500) == [page]
    assert extraction.split_page(page * 50, 0) == [page * 50]


def test_clean_event_normalizes_times_and_dates():
    assert extraction._clean_event({"time": "19:00:00"})["time"] == "19:00"
    assert extraction._clean_event({"time": "7:30 PM"})["time"] == "19:30"
    assert extraction._clean_event({"time": "noon"})["time"] is None
    assert extraction._clean_event({"date": "Dec 12"})["date"] is None


def test_truncated_response_is_continued_once(monkeypatch):
    class Block:
        type = "text"

        def __init__(self, text):
            self.text = text

    class Resp:
        def __init__(self, text, stop):
            self.content = [Block(text)]
            self.stop_reason = stop

    calls = []

    def fake_call(system, messages):
        calls.append(messages)
        if len(calls) == 1:
            return Resp('{"name": "A"}\n{"name": "B"}\n{"name": "C', "max_tokens")
        return Resp('{"name": "C"}\n{"name": "D"}', "end_turn")

    monkeypatch.setattr(extraction, "_call", fake_call)
    items = extraction.extract_page("locations", "SOURCE: timeout\nURL: u\nTITLE: t\nbody", "Denver")
    assert [i["name"] for i in items] == ["A", "B", "C", "D"]
    assert {i["source"] for i in items} == {"timeout"}
    assert len(calls) == 2
