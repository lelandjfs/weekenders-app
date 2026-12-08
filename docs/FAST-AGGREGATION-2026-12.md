# Faster, reliable Claude web-pick aggregation (Dec 2026)

## Problem
After PRs #1-#3, a full `/search` took 36-48 s. The Claude step that extracts web
picks for events, dining and locations was the bottleneck: it sent 3 pages per
call and asked for one big pretty-printed JSON object. Calls generated up to the
4,000-token output cap (30-40 s each), and truncated output failed to parse
("Parse error: Expecting ',' delimiter"), so whole batches were lost. Separately,
the events step waited for Ticketmaster, which made three classification
searches one after another (~11-12 s).

## Fix
* `weekender/extraction.py`: shared extractor used by the Events, Dining and
  Locations aggregation tools.
  * Pages are split into ~2,500-character chunks on line boundaries (the
    SOURCE/URL/TITLE header is repeated on each chunk). Every chunk is one
    Claude Haiku 4.5 call, and all chunks run in parallel (global cap
    `EXTRACTION_MAX_CONCURRENCY`, default 24).
  * Output is JSON Lines: one compact object per line, with a short optional
    description (at most 10 words). This is far fewer output tokens.
  * Each line is parsed on its own, so a cut-off or malformed line only loses
    that item. If a call stops at `max_tokens`, it is continued once from the
    last complete item.
* Events: web pages are extracted as soon as they arrive, in parallel with
  Ticketmaster, and then merged (dedupe + sort, no Claude call).
* Ticketmaster events: the three classification searches run in parallel.
* Dedupe: same-name/same-date events whose venue is missing or compatible are
  merged. Web locations without an address are merged into the Parallel Places
  record with the same name.

Tunables (env): `ANTHROPIC_HAIKU_MODEL`, `EXTRACTION_MAX_TOKENS` (3000),
`EXTRACTION_CHUNK_CHARS` (2500, 0 = no splitting), `EXTRACTION_MAX_CONCURRENCY`
(24), `EXTRACTION_LOG_CALLS` (per-call timing/tokens).

## Local measurement (full pipeline, live APIs, this weekend 2026-12-11..13)
| City | Before (main) | After |
|---|---|---|
| Denver | 41.0 s (1 parse error) | 7-8 s, no parse errors |
| Fort Collins | 38.6 s (1 parse error) | 7.5-8.7 s, no parse errors |
