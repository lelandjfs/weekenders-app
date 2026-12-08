import threading
import time

from fastapi.testclient import TestClient

import api


def test_invalid_weekend_is_rejected():
    client = TestClient(api.app)
    resp = client.post("/search", json={"city": "Denver", "weekend": "bogus"})
    assert resp.status_code == 422


def test_health_stays_fast_during_a_slow_search(monkeypatch):
    def slow_search(city, weekend):
        time.sleep(1.5)
        return {"city": city, "start_date": "2026-12-11", "end_date": "2026-12-13",
                "concerts": [], "dining": [], "events": [], "locations": [], "errors": []}

    monkeypatch.setattr(api, "run_all_agents", slow_search)
    client = TestClient(api.app)

    t = threading.Thread(target=lambda: client.post("/search", json={"city": "Denver", "weekend": "this"}))
    t.start()
    time.sleep(0.3)
    start = time.time()
    assert client.get("/health").json() == {"status": "healthy"}
    elapsed = time.time() - start
    t.join()
    assert elapsed < 0.5, f"/health blocked for {elapsed:.2f}s while a search was running"


def test_cache_status_explains_failed_connection(monkeypatch):
    import cache

    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setattr(cache, "_redis_client", None)
    monkeypatch.setattr(cache, "_connection_attempted", False)
    body = TestClient(api.app).get("/cache-status").json()
    assert body["connected"] is False
    assert "connection failed" in body["reason"]
