"""
Map coordinates for web picks
=============================

Concerts, Ticketmaster events, Google restaurants and Parallel Places come with
coordinates; picks extracted by Claude from web articles usually don't, so the
map showed only part of the results.

Two cheap ways to fill them in:
1. Reuse: if another result in the same search already has coordinates for the
   same place (same venue/name), copy them. Free and instant.
2. OpenStreetMap Nominatim, only for results that name a venue or address, and
   only for lookups not already cached. Nominatim asks for at most 1 request per
   second and an identifying User-Agent, so lookups run on one background worker
   thread, spaced >= 1.1 s apart, and results (including misses) are cached in
   memory for the life of the process. The search itself never waits for it:
   whatever is still missing when the stream ends is looked up later and served
   from the cache on the next search.
"""

import math
import os
import queue
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

NOMINATIM_URL = os.getenv("NOMINATIM_URL", "https://nominatim.openstreetmap.org/search")
USER_AGENT = os.getenv("GEOCODE_USER_AGENT", "weekender-app/1.0 (https://weekenderapp.xyz)")
MIN_INTERVAL_S = float(os.getenv("GEOCODE_MIN_INTERVAL_S", "1.1"))
ENABLED = os.getenv("GEOCODE_WEB_PICKS", "true").strip().lower() in ("1", "true", "yes", "on")
PREFIX_MIN_CHARS = 12  # prefix matches need a distinctive name
MAX_DISTANCE_KM = float(os.getenv("GEOCODE_MAX_DISTANCE_KM", "60"))
# How long the stream waits at the end for lookups already in flight
END_WAIT_S = float(os.getenv("GEOCODE_END_WAIT_S", "1.0"))

Coord = Tuple[float, float]

_cache: Dict[str, Optional[Coord]] = {}
_cache_lock = threading.Lock()
_pending: set = set()
_queue: "queue.Queue[Tuple[str, Optional[Coord], str]]" = queue.Queue()
_worker_started = False
_worker_lock = threading.Lock()
_last_request = 0.0

_STOP = {"the", "a", "an", "at", "of", "and"}


def has_coords(item: Dict[str, Any]) -> bool:
    try:
        return math.isfinite(float(item.get("lat"))) and math.isfinite(float(item.get("lng")))
    except (TypeError, ValueError):
        return False


def _norm(text: Any) -> str:
    s = re.sub(r"[^\w\s]", " ", str(text or "").lower())
    return " ".join(w for w in s.split() if w not in _STOP)


def _km(a: Coord, b: Coord) -> float:
    r = 6371.0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp = p2 - p1
    dl = math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


# ---------------------------------------------------------------- 1. reuse
def _known_places(sections: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Coord]:
    known: Dict[str, Coord] = {}
    for items in sections.values():
        for item in items or []:
            if not isinstance(item, dict) or not has_coords(item):
                continue
            name = _norm(item.get("name"))
            # very short names ("Old Town", "Little") are too ambiguous
            if len(name) >= 6:
                known.setdefault(name, (float(item["lat"]), float(item["lng"])))
    return known


def _match_known(candidate: str, known: Dict[str, Coord]) -> Optional[Coord]:
    c = _norm(candidate)
    if len(c) < 6:
        return None
    if c in known:
        return known[c]
    # "Denver Botanic Gardens Chatfield Farms" -> "denver botanic gardens"
    best = None
    for name, coord in known.items():
        shorter = min(len(c), len(name))
        if shorter >= PREFIX_MIN_CHARS and (c.startswith(name + " ") or name.startswith(c + " ")):
            if best is None or len(name) > len(best[0]):
                best = (name, coord)
    return best[1] if best else None


def reuse_known_coords(sections: Dict[str, List[Dict[str, Any]]]) -> int:
    known = _known_places(sections)
    filled = 0
    for category, items in sections.items():
        for item in items or []:
            if not isinstance(item, dict) or has_coords(item):
                continue
            candidates = [item.get("venue")]
            if category in ("dining", "locations"):
                candidates.append(item.get("name"))
            for cand in candidates:
                if not cand:
                    continue
                coord = _match_known(cand, known)
                if coord:
                    item["lat"], item["lng"] = coord
                    item["geo_source"] = "matched"
                    filled += 1
                    break
    return filled


# ---------------------------------------------------------------- 2. Nominatim
def _lookup_text(category: str, item: Dict[str, Any]) -> Optional[str]:
    """Only geocode text that names a place: a venue/address (events) or the
    place's own name. Neighbourhoods alone would put pins on the wrong spot."""
    for field in ("address", "venue"):
        v = item.get(field)
        if isinstance(v, str) and len(v.strip()) >= 4:
            return v.strip()
    # Dining/places from web articles carry only a name, which is usually the
    # business itself, so fall back to the name (bounded to the city).
    if category in ("dining", "locations") and os.getenv("GEOCODE_BY_NAME", "true").lower() in ("1", "true", "yes"):
        v = item.get("name")
        if isinstance(v, str) and len(v.strip()) >= 4:
            return v.strip()
    return None


def _cache_key(text: str, city: str) -> str:
    return f"{_norm(text)}|{_norm(city)}"


def _viewbox(center: Optional[Coord]) -> Optional[str]:
    if not center:
        return None
    lat, lon = center
    d_lat = MAX_DISTANCE_KM / 111.0
    d_lon = MAX_DISTANCE_KM / (111.0 * max(0.2, math.cos(math.radians(lat))))
    # left, top, right, bottom
    return f"{lon - d_lon},{lat + d_lat},{lon + d_lon},{lat - d_lat}"


def _nominatim(text: str, city: str, center: Optional[Coord]) -> Optional[Coord]:
    global _last_request
    wait = MIN_INTERVAL_S - (time.time() - _last_request)
    if wait > 0:
        time.sleep(wait)
    params = {"q": f"{text}, {city}", "format": "jsonv2", "limit": 1, "countrycodes": "us"}
    vb = _viewbox(center)
    if vb:
        params.update(viewbox=vb, bounded=1)
    try:
        resp = requests.get(NOMINATIM_URL, params=params, headers={"User-Agent": USER_AGENT}, timeout=8)
        _last_request = time.time()
        if resp.status_code != 200:
            return None
        data = resp.json()
    except Exception:
        _last_request = time.time()
        return None
    if not data:
        return None
    try:
        coord = (float(data[0]["lat"]), float(data[0]["lon"]))
    except (KeyError, ValueError, TypeError):
        return None
    if center and _km(center, coord) > MAX_DISTANCE_KM:
        return None
    return coord


def _worker():
    while True:
        text, center, city = _queue.get()
        key = _cache_key(text, city)
        try:
            coord = _nominatim(text, city, center)
            with _cache_lock:
                _cache[key] = coord
                _pending.discard(key)
        finally:
            _queue.task_done()


def _ensure_worker():
    global _worker_started
    with _worker_lock:
        if not _worker_started:
            threading.Thread(target=_worker, name="geocode-worker", daemon=True).start()
            _worker_started = True


def apply_cached_and_enqueue(category: str, items: List[Dict[str, Any]], city: str,
                             center: Optional[Coord], enqueue: bool = True) -> Tuple[int, int]:
    """Fill coords from the Nominatim cache; queue uncached venue lookups."""
    if not ENABLED:
        return 0, 0
    filled = queued = 0
    for item in items or []:
        if not isinstance(item, dict) or has_coords(item):
            continue
        text = _lookup_text(category, item)
        if not text:
            continue
        key = _cache_key(text, city)
        with _cache_lock:
            if key in _cache:
                coord = _cache[key]
                if coord:
                    item["lat"], item["lng"] = coord
                    item["geo_source"] = "nominatim"
                    filled += 1
                continue
            if key in _pending or not enqueue:
                continue
            _pending.add(key)
        _ensure_worker()
        _queue.put((text, center, city))
        queued += 1
    return filled, queued


def wait_for_queue(timeout: float = END_WAIT_S) -> None:
    """Give in-flight lookups a short grace period (bounded)."""
    deadline = time.time() + max(0.0, timeout)
    while time.time() < deadline:
        with _cache_lock:
            if not _pending:
                return
        time.sleep(0.1)
