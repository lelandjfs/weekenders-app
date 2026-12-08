// Share links: ?city=Denver%2C%20CO&start=2026-12-11&end=2026-12-13
// Explicit dates (not "this weekend") so a link means the same thing next week.

export function readShareParams(search = window.location.search) {
  const p = new URLSearchParams(search);
  const city = (p.get('city') || '').trim();
  if (!city) return null;
  const start = p.get('start');
  const end = p.get('end');
  const iso = /^\d{4}-\d{2}-\d{2}$/;
  return {
    city,
    start: start && iso.test(start) ? start : null,
    end: end && iso.test(end) ? end : null,
  };
}

export function buildShareUrl({ city, start, end }, base = window.location.href) {
  const url = new URL(base);
  url.search = '';
  url.hash = '';
  if (city) url.searchParams.set('city', city);
  if (start && end) {
    url.searchParams.set('start', start);
    url.searchParams.set('end', end);
  }
  return url.toString();
}

export function syncUrl(params) {
  const next = params ? buildShareUrl(params) : buildShareUrl({});
  if (next !== window.location.href) window.history.replaceState(null, '', next);
}
