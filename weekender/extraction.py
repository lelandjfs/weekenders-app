"""
Fast, loss-tolerant extraction of web picks with Claude Haiku
=============================================================

The three aggregations (events, dining, locations) used to send 3 pages per
Claude call and ask for one big JSON object. Output ran to the 4,000-token
cap, so calls took 30-40 s and truncated JSON was thrown away
("Parse error: Expecting ',' delimiter").

Now:
* pages are split into ~2,500-character chunks (line boundaries, header
  repeated) and every chunk is its own Claude call, all in parallel (a global
  cap keeps the three categories from opening too many connections at once),
  so one dense page can't hold up the whole search
* output is JSON Lines (one compact object per line), which is ~3x fewer
  output tokens than pretty-printed JSON with null fields
* lines are parsed one by one, so a cut-off last line (max_tokens) only
  loses that one item instead of the whole batch
* if a page is still cut off, the rest of that page is retried once, asking
  Claude to continue after the last item it returned
"""

import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

from diagnostics import record_request_exception, submit_with_context

MODEL = os.getenv("ANTHROPIC_HAIKU_MODEL", "claude-haiku-4-5-20251001")
MAX_TOKENS = int(os.getenv("EXTRACTION_MAX_TOKENS", "3000"))
# Parallel Claude calls across all categories in this process
MAX_CONCURRENCY = int(os.getenv("EXTRACTION_MAX_CONCURRENCY", "24"))
_slots = threading.BoundedSemaphore(MAX_CONCURRENCY)

FIELDS = {
    "events": {
        "noun": "event",
        "fields": "name (required), venue, date (YYYY-MM-DD), time (HH:MM, 24h), category "
                  "(Sports, Arts, Family, Festival, Comedy, Theatre...), description (optional, max 10 words)",
    },
    "dining": {
        "noun": "restaurant",
        "fields": "name (required), neighborhood, cuisine_type, price_level ($ to $$$$, only if stated), "
                  "description (optional, max 10 words)",
    },
    "locations": {
        "noun": "place",
        "fields": "name (required), neighborhood, category (Museums & Art, Nature & Parks, Hidden Gems, "
                  "Landmarks, Shopping, Neighborhoods, Activities), description (optional, max 10 words)",
    },
}


def build_prompt(kind: str, city: str, start_date: Optional[str] = None, end_date: Optional[str] = None) -> str:
    spec = FIELDS[kind]
    if kind == "events":
        scope = f" in {city} between {start_date} and {end_date}"
        extra = (" Give each event's date and time when the page states them; skip events clearly outside "
                 "that date range and skip concerts/music shows.")
    else:
        scope = f" in {city}"
        extra = f" Skip {spec['noun']}s that are clearly not in or near {city}."
    return (
        f"Extract every specific {spec['noun']} mentioned in the web content{scope}.{extra}\n"
        f"Output one JSON object per line (JSON Lines) with keys: {spec['fields']}. "
        "Omit keys you don't know (never guess). No array brackets, no markdown, no commentary."
    )


# Long pages are split into chunks of about this many characters (on line
# boundaries) and extracted in parallel, so one dense page can't hold up the
# whole search. 0 disables splitting.
CHUNK_CHARS = int(os.getenv("EXTRACTION_CHUNK_CHARS", "2500"))
_HEADER = re.compile(r"^(SOURCE|URL|TITLE):")


def split_page(page: str, target: int = None) -> List[str]:
    """Split a page into ~target-char chunks on line boundaries, repeating its
    SOURCE/URL/TITLE header on each chunk."""
    target = CHUNK_CHARS if target is None else target
    if target <= 0:
        return [page]
    lines = page.split("\n")
    header_lines = []
    for line in lines[:3]:
        if _HEADER.match(line):
            header_lines.append(line)
    body = lines[len(header_lines):]
    total = sum(len(l) + 1 for l in body)
    n = max(1, round(total / target))
    if n == 1:
        return [page]
    size = total / n
    chunks, acc = [[]], 0
    for line in body:
        chunks[-1].append(line)
        acc += len(line) + 1
        if acc >= size and len(chunks) < n:
            chunks.append([])
            acc = 0
    header = "\n".join(header_lines)
    return [(header + "\n" if header else "") + "\n".join(c) for c in chunks if any(x.strip() for x in c)]


def page_source(page: str) -> str:
    m = re.search(r"^SOURCE:\s*(\S+)", page or "", re.M)
    return m.group(1) if m else "web"


def parse_jsonl(text: str) -> List[Dict[str, Any]]:
    """Parse JSON Lines, skipping blank, malformed or cut-off lines."""
    items = []
    for line in (text or "").splitlines():
        line = line.strip().rstrip(",")
        if line.startswith("```") or not line:
            continue
        if not line.startswith("{"):
            # tolerate an array wrapper or leading prose
            brace = line.find("{")
            if brace < 0:
                continue
            line = line[brace:]
        try:
            obj = json.loads(line)
        except ValueError:
            # a pretty-printed object spanning lines, or a truncated tail
            continue
        if isinstance(obj, dict) and str(obj.get("name") or "").strip():
            items.append({k: (None if isinstance(v, str) and v.strip().lower() in ("", "null", "none", "n/a", "unknown") else v)
                          for k, v in obj.items()})
    return items


_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")


def _clean_event(item: Dict[str, Any]) -> Dict[str, Any]:
    date = item.get("date")
    if date is not None and not _DATE.match(str(date)):
        item["date"] = None
    t = item.get("time")
    if t is not None:
        t = str(t).strip()
        m = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\.?$", t, re.I)
        if m:
            h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
            t = f"{h:02d}:{m.group(2) or '00'}"
        secs = re.match(r"^(\d{1,2}:\d{2}):[0-5]\d$", t)  # TM-style HH:MM:SS
        if secs:
            t = secs.group(1)
        item["time"] = t.zfill(5) if _TIME.match(t) else None
    return item


def _clean_dining(item: Dict[str, Any]) -> Dict[str, Any]:
    p = item.get("price_level")
    if p is not None and not re.fullmatch(r"\${1,4}", str(p).strip()):
        item["price_level"] = None
    return item


_client = None
_client_lock = threading.Lock()


def _get_client():
    global _client
    with _client_lock:
        if _client is None:
            import anthropic
            _client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"), max_retries=2, timeout=60)
        return _client


def _call(system: str, messages: List[Dict[str, Any]]):
    with _slots:
        return _get_client().messages.create(
            model=MODEL, max_tokens=MAX_TOKENS, system=system, messages=messages,
        )


def _log_call(kind: str, page: str, resp, secs: float) -> None:
    if os.getenv("EXTRACTION_LOG_CALLS", "").lower() not in ("1", "true", "yes"):
        return
    u = getattr(resp, "usage", None)
    print(f"   [extract] {kind} {secs:.1f}s in={getattr(u, 'input_tokens', '?')} "
          f"out={getattr(u, 'output_tokens', '?')} stop={getattr(resp, 'stop_reason', '?')} "
          f"page_chars={len(page)} src={page_source(page)}", flush=True)


def _text(resp) -> str:
    return "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")


def extract_page(kind: str, page: str, city: str, start_date: Optional[str] = None,
                 end_date: Optional[str] = None) -> List[Dict[str, Any]]:
    system = build_prompt(kind, city, start_date, end_date)
    messages = [{"role": "user", "content": page}]
    t_start = time.time()
    try:
        resp = _call(system, messages)
    except Exception as e:  # network / auth / rate limit
        record_request_exception("Anthropic (Claude)", e)
        print(f"   Warning: extraction call failed: {type(e).__name__}")
        return []
    _log_call(kind, page, resp, time.time() - t_start)
    text = _text(resp)
    items = parse_jsonl(text)

    if getattr(resp, "stop_reason", None) == "max_tokens" and items:
        # Continue once after the last complete item instead of dropping the tail
        last = json.dumps(items[-1], ensure_ascii=False)
        cont = messages + [
            {"role": "assistant", "content": text},
            {"role": "user", "content": f"Your output was cut off. Continue the list, one JSON object per line, "
                                        f"starting with the item right after this one: {last}"},
        ]
        try:
            more = parse_jsonl(_text(_call(system, cont)))
            seen = {json.dumps(i, sort_keys=True) for i in items}
            items += [i for i in more if json.dumps(i, sort_keys=True) not in seen]
        except Exception as e:
            record_request_exception("Anthropic (Claude)", e)

    source = page_source(page)
    cleaned = []
    for item in items:
        item.setdefault("source", source)
        if kind == "events":
            item = _clean_event(item)
        elif kind == "dining":
            item = _clean_dining(item)
        cleaned.append(item)
    return cleaned


def extract_pages(kind: str, pages: List[str], city: str, start_date: Optional[str] = None,
                  end_date: Optional[str] = None) -> List[Dict[str, Any]]:
    pages = [p for p in pages if p and p.strip()]
    if not pages:
        return []
    n_pages = len(pages)
    pages = [c for p in pages for c in split_page(p)]
    print(f"   -> Extracting {kind} from {n_pages} pages ({len(pages)} chunks) in parallel...")
    with ThreadPoolExecutor(max_workers=min(len(pages), MAX_CONCURRENCY)) as pool:
        futures = [submit_with_context(pool, extract_page, kind, p, city, start_date, end_date) for p in pages]
        results = [f.result() for f in futures]
    return [item for r in results for item in r]
