// Weekend date math. Mirrors weekender/runner.py get_weekend_dates():
// "this weekend" is the current/upcoming Fri–Sun and never starts before today
// (Saturday -> Sat–Sun). The app always sends explicit dates to the API, so
// what the picker shows is exactly what gets searched.

const pad = (n) => String(n).padStart(2, '0');

export const toISO = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

export const fromISO = (iso) => {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d, 12); // noon avoids DST edge cases
};

const addDays = (d, n) => {
  const out = new Date(d);
  out.setDate(out.getDate() + n);
  return out;
};

export function weekendRange(weeksAhead = 0, now = new Date()) {
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 12);
  const dow = today.getDay(); // Sun=0 ... Sat=6
  let friday;
  if (dow >= 1 && dow <= 5) friday = addDays(today, 5 - dow);
  else if (dow === 6) friday = addDays(today, -1);
  else friday = addDays(today, -2);
  friday = addDays(friday, 7 * weeksAhead);
  const sunday = addDays(friday, 2);
  const start = weeksAhead === 0 && friday < today ? today : friday;
  return { start: toISO(start), end: toISO(sunday) };
}

export const DATE_PRESETS = [
  { key: 'this-weekend', label: 'This Weekend', weeksAhead: 0 },
  { key: 'next-weekend', label: 'Next Weekend', weeksAhead: 1 },
  { key: 'two-weeks', label: 'In 2 Weeks', weeksAhead: 2 },
];

export const MAX_CUSTOM_DAYS = 7;

export function rangeFor(dateKey, customStart, customEnd, now = new Date()) {
  const preset = DATE_PRESETS.find((p) => p.key === dateKey);
  if (preset) return weekendRange(preset.weeksAhead, now);
  if (customStart && customEnd) return { start: customStart, end: customEnd };
  return null;
}

export function validateCustomRange(start, end, now = new Date()) {
  if (!start || !end) return 'Pick a start and end date.';
  if (end < start) return 'End date must be on or after the start date.';
  const days = Math.round((fromISO(end) - fromISO(start)) / 86400000) + 1;
  if (days > MAX_CUSTOM_DAYS) return `Pick a range of ${MAX_CUSTOM_DAYS} days or fewer.`;
  if (end < toISO(now)) return 'Those dates are in the past.';
  return '';
}

/** Which picker option a start/end pair corresponds to (for share links). */
export function matchPreset(start, end, now = new Date()) {
  const hit = DATE_PRESETS.find((p) => {
    const r = weekendRange(p.weeksAhead, now);
    return r.start === start && r.end === end;
  });
  return hit ? hit.key : 'custom';
}

const shortMonthDay = (iso) => fromISO(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });

export function formatRange(start, end) {
  if (!start || !end) return '';
  if (start === end) return shortMonthDay(start);
  const s = fromISO(start);
  const e = fromISO(end);
  if (s.getMonth() === e.getMonth()) return `${shortMonthDay(start)} – ${e.getDate()}`;
  return `${shortMonthDay(start)} – ${shortMonthDay(end)}`;
}

export function formatDay(iso) {
  if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso || '';
  return fromISO(iso).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' });
}

export function weekdayShort(iso) {
  if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null;
  return fromISO(iso).toLocaleDateString('en-US', { weekday: 'short' });
}

export function formatTime(t) {
  if (!t) return '';
  const [h, m = '00'] = t.split(':');
  const hour = parseInt(h, 10);
  if (Number.isNaN(hour)) return t;
  return `${hour % 12 || 12}:${m} ${hour >= 12 ? 'PM' : 'AM'}`;
}
