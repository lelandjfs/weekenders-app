// Talks to the FastAPI backend. Prefers the streaming endpoint (NDJSON: one
// event per line) and falls back to the classic /search on older backends.

export const API_BASE = (import.meta.env.VITE_API_URL || 'https://weekenders-app.onrender.com').replace(/\/$/, '');

export const CATEGORIES = ['concerts', 'events', 'dining', 'locations'];

export class SearchError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

async function toError(res) {
  let detail = '';
  try {
    const body = await res.json();
    detail = typeof body.detail === 'string'
      ? body.detail
      : Array.isArray(body.detail) ? body.detail.map((d) => d.msg).join('; ') : '';
  } catch {
    /* not JSON */
  }
  if (res.status === 429) {
    return new SearchError(detail || 'Too many searches right now. Please try again in a few minutes.', 429);
  }
  if (res.status === 400 || res.status === 422) {
    return new SearchError(detail || 'Check the city and dates and try again.', res.status);
  }
  return new SearchError('Search failed. Please try again.', res.status);
}

const post = (path, body, signal) => fetch(`${API_BASE}${path}`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
  signal,
});

/**
 * Run a search, calling onEvent for each pipeline event:
 *   {type:'meta', city, start_date, end_date, coordinates}
 *   {type:'section', category, items, final}
 *   {type:'done', errors, timings_ms}
 * Throws SearchError for validation / rate-limit problems (before any event).
 */
export async function streamSearch(body, onEvent, { signal } = {}) {
  let res = await post('/search/stream', body, signal);

  if (res.status === 404 || res.status === 405) {
    // Backend without streaming: one blocking request, replayed as events
    res = await post('/search', body, signal);
    if (!res.ok) throw await toError(res);
    const data = await res.json();
    onEvent({ type: 'meta', city: data.city, start_date: data.start_date, end_date: data.end_date, coordinates: null });
    CATEGORIES.forEach((category) => onEvent({ type: 'section', category, items: data[category] || [], final: true }));
    onEvent({ type: 'done', errors: data.errors || [], timings_ms: data.timings_ms || {} });
    return;
  }
  if (!res.ok) throw await toError(res);

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  const flush = (line) => {
    const trimmed = line.trim();
    if (!trimmed) return;
    try {
      onEvent(JSON.parse(trimmed));
    } catch {
      /* ignore a malformed line rather than killing the whole search */
    }
  };
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let nl;
    while ((nl = buffer.indexOf('\n')) >= 0) {
      flush(buffer.slice(0, nl));
      buffer = buffer.slice(nl + 1);
    }
  }
  flush(buffer);
}
