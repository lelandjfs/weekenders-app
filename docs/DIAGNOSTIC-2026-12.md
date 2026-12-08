# Weekender diagnostic, Dec 7, 2026

Run by the mechanic agent against `main` (backend live on Render at commit `aa870ef`, frontend live on Vercel from a CLI deploy dated Feb 18, 2026).
Evidence: live `/search` calls, Render logs/events/metrics, Vercel deployments, repo + git history, current vendor docs.

## 1. Architecture and data flow

```
React/Vite (Vercel, weekenderapp.xyz)
   |  POST /search {city, weekend}          Open-Meteo (browser-side weather)
   v
FastAPI (Render Starter, weekender/api.py) -> runner.run_all_agents(city, weekend)
   geocode: CITY_COORDS table -> Nominatim fallback
   Phase 1 (ThreadPool, 8 workers):
     concerts          Ticketmaster (music)                 [1 call]
     events_tm         Ticketmaster (sports/arts/family)    [3 calls]
     events_web        Parallel AI search                   [1 call]
     locations_google  Google Places Text Search            [8 calls]
     locations_web     Parallel AI search                   [1 call]
     neighborhoods     (was Tavily) -> Parallel + Claude Haiku / Haiku knowledge
   Phase 1b: restaurants_google [3 city-wide or 5 per-neighborhood calls], restaurants_web [Parallel]
   Phase 2: Claude Haiku turns web excerpts into structured events/restaurants/locations
            (only runs if web results exist), merged + de-duplicated with API results
   Redis (Upstash) cache, 3-day TTL, key = source + city + dates
```
Notes: concerts come only from Ticketmaster (the Parallel concert/venue-discovery code in `Langchain/Concert Agent` is not wired in). `weekender/{agent,agents,tools}.py` are an older LangGraph-agent path that nothing in production imports (only the unused CLI chain does).

## 2. External APIs

| API | Used for | Status (Dec 7) | Cost / limits |
|---|---|---|---|
| Ticketmaster Discovery v2 | concerts, events | OK | free, 5,000 calls/day and 5/s per key; ~4 calls per search |
| Google Places API (New) Text Search | restaurants, attractions | OK | Enterprise + Atmosphere SKU (field mask has rating, hours, editorialSummary): $40 per 1,000 after 1,000 free/month. 11-13 calls per uncached search, about $0.45-0.52 per search |
| Parallel AI | web events/dining/locations | **DOWN: `PARALLEL_API_KEY` not set on Render** | Search $1 (fast) to $5 (advanced) per 1,000; 600/min. Code uses legacy `/v1beta/search`; `/v1/search` is now GA and recommended |
| Anthropic Claude Haiku | aggregation, neighborhoods | **Was pointed at a retired model** (claude-3-5-haiku-20241022, retired Feb 19, 2026), fixed in PR #1 | per token; unverified live (no web results to process today) |
| Tavily | neighborhood discovery | **Dead: 401**, key likely revoked after it was committed to this public repo | removed in this PR |
| Nominatim (OSM) | geocoding unknown cities | OK | 1 req/s policy; fine at current volume |
| Open-Meteo | weather (browser) | OK | free, non-commercial |
| LangSmith | tracing | unverified | key present; free tier limits apply |
| Upstash Redis | cache | **Not connected** (`/cache-status` false although `REDIS_URL` is set) | |

## 3. Latency (live, `weekender=this`, all with web sources empty)

| City | run 1 | run 2 | results (concerts/dining/events/locations) |
|---|---|---|---|
| Denver | 6.4s (13s on the first cold call) | 5.9s | 36/20/21/51 |
| Fort Collins | 4.9s | 4.8s | 1/12/3/37 |
| San Francisco | 6.2s | 5.9s | 29/20/19/48 |
| Austin | 5.4s | 5.2s | 11/13/7/43 |
| Boise | 5.7s | 4.6s | 3/16/7/39 |

Expect roughly 10-15s once Parallel + Haiku aggregation run again (estimate, not measured). With Redis working, repeat searches should return in well under a second. Render memory ~120 MB of 512 MB; no restarts or failed deploys since Nov 1.

## 4. Findings

| # | Sev | Finding |
|---|---|---|
| 1 | High | Public repo history contains live-looking credentials (Google Places key, Ticketmaster key, Tavily key) in `API/test_apis.py`, `API/API_Information_GooglePlaces.rtf`, `Langchain/Tests/*` (commits 574e88c, c30f0b0). Not tested; rotate whichever are still in use. |
| 2 | High | `PARALLEL_API_KEY` was never set on Render after the Feb 16 switch to Parallel. Half of the data sources (all web search) have been empty for ~10 months. |
| 3 | High | `/search` is unauthenticated and un-rate-limited; each uncached call costs ~$0.5 in Google Places. Redis (the only brake) is down. Anyone can run up the bill. |
| 4 | High | The `async def` search handler ran blocking code on the event loop: `/health` took 4.6s during a search (measured). Fixed here. |
| 5 | High | Silent failures: Ticketmaster/Google/Parallel/Anthropic errors were swallowed into empty lists, so `errors: []` hid missing or expired keys. Fixed here. |
| 6 | Med | Retired Claude models in the pipeline (fixed in PR #1). |
| 7 | Med | Redis not connected and the first failed connect was cached forever (fixed in PR #1). Empty/failed results were cached for 3 days when Redis worked (fixed here). |
| 8 | Med | Vercel is not Git-connected (all deployments `source: cli`). The live bundle is older than `main`, and `/api/subscribe` (Mongo, unauthenticated) exists only on the deployed copy, not in the repo. |
| 9 | Med | Date mismatch: backend searches Thu-Sat, UI says Fri-Sun; the custom-date picker is never sent to the backend (frontend maps custom to "this", backend ignores `start_date`/`end_date`). Not changed (product decision). |
| 10 | Med | Junk input accepted: "Zzzzqqq Nowhere" returns restaurants from Rockville Centre, NY. Dining queries have no location bias. |
| 11 | Med | Google Places `photo_url` values return 403 (no key/size params) and the frontend never uses them; about 51 of 71 results carry a dead link. |
| 12 | Med | Ticketmaster API errors were logged with the full URL, including the API key, into Render logs. Fixed here (status/type only). |
| 13 | Low | CORS list contains `https://*.vercel.app`, which Starlette treats literally (never matches). Prod origin works; previews don't. Not a security boundary since the API is open. |
| 14 | Low | Dependencies are unpinned (`>=`), no lockfile. A fresh install today resolves cleanly (langchain 1.5, langgraph 1.2, langchain-anthropic 1.9, anthropic SDK 2.18, fastapi 0.165; pip-audit and npm audit report nothing). `runtime.txt` pins 3.11.7, which Render does not appear to read (its docs use `PYTHON_VERSION` or `.python-version`; verify the deployed version in a build log); unused `gunicorn`. Frontend: React 19.2, Vite 7.3, Node 24; minor updates available, no vulnerabilities. |
| 15 | Low | Tests/CI: there were none (only three manual agent scripts). Added pytest suite + GitHub Actions here. Frontend `eslint` has 12 pre-existing errors. |
| 16 | Low | Frontend: ~130 inline-style blocks, no `@media` queries, 1,955-line single component, a fixed 40px page padding, no explicit empty state. Loading state exists (button spinner). |
| 17 | Low | Observability: only `print` logs, no request IDs, no alerting; LangSmith tracing enabled but nothing verifies it works.. |
| 18 | Low | Hardcoded "2025" in Parallel search queries (fixed here). |

## 5. What changed in the draft PRs
See PR descriptions. Nothing was merged, deployed, or changed in Render/Vercel settings.
