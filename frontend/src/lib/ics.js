// .ics export (RFC 5545). Times are "floating" local times: an 8 PM show in
// Denver imports at 8 PM, which is what people expect for a trip calendar.

const pad = (n) => String(n).padStart(2, '0');

const escapeText = (s) => String(s ?? '')
  .replace(/\\/g, '\\\\')
  .replace(/;/g, '\\;')
  .replace(/,/g, '\\,')
  .replace(/\r?\n/g, '\\n');

// Lines longer than 75 octets are folded with CRLF + space
function fold(line) {
  const bytes = new TextEncoder().encode(line);
  if (bytes.length <= 75) return line;
  const out = [];
  let current = '';
  let size = 0;
  for (const ch of line) {
    const n = new TextEncoder().encode(ch).length;
    if (size + n > (out.length ? 74 : 75)) {
      out.push(current);
      current = '';
      size = 0;
    }
    current += ch;
    size += n;
  }
  out.push(current);
  return out.join('\r\n ');
}

const stamp = (d) => `${d.getUTCFullYear()}${pad(d.getUTCMonth() + 1)}${pad(d.getUTCDate())}T${pad(d.getUTCHours())}${pad(d.getUTCMinutes())}${pad(d.getUTCSeconds())}Z`;
const local = (d) => `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}T${pad(d.getHours())}${pad(d.getMinutes())}00`;
const dateOnly = (d) => `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}`;

function hash(s) {
  let h = 0;
  for (let i = 0; i < s.length; i += 1) h = (Math.imul(31, h) + s.charCodeAt(i)) | 0;
  return (h >>> 0).toString(36);
}

export const isCalendarable = (item) => /^\d{4}-\d{2}-\d{2}$/.test(item?.date || '');

function vevent(item, now) {
  const [y, m, d] = item.date.split('-').map(Number);
  const lines = ['BEGIN:VEVENT'];
  lines.push(`UID:${hash(`${item.name}|${item.venue}|${item.date}|${item.time}`)}@weekenderapp.xyz`);
  lines.push(`DTSTAMP:${stamp(now)}`);
  const time = /^(\d{1,2}):(\d{2})/.exec(item.time || '');
  if (time) {
    const start = new Date(y, m - 1, d, Number(time[1]), Number(time[2]));
    const end = new Date(start.getTime() + 2 * 3600 * 1000);
    lines.push(`DTSTART:${local(start)}`, `DTEND:${local(end)}`);
  } else {
    const start = new Date(y, m - 1, d);
    const end = new Date(y, m - 1, d + 1);
    lines.push(`DTSTART;VALUE=DATE:${dateOnly(start)}`, `DTEND;VALUE=DATE:${dateOnly(end)}`);
  }
  lines.push(`SUMMARY:${escapeText(item.name)}`);
  const where = [item.venue, item.location].filter(Boolean).join(', ');
  if (where) lines.push(`LOCATION:${escapeText(where)}`);
  if (item.url) lines.push(`URL:${item.url}`);
  const desc = [item.price_range && `Tickets: ${item.price_range}`, item.url, 'Found with Weekender'].filter(Boolean).join('\n');
  lines.push(`DESCRIPTION:${escapeText(desc)}`);
  lines.push('END:VEVENT');
  return lines;
}

export function buildICS(items, now = new Date()) {
  const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Weekender//weekenderapp.xyz//EN', 'CALSCALE:GREGORIAN', 'METHOD:PUBLISH'];
  items.filter(isCalendarable).forEach((item) => lines.push(...vevent(item, now)));
  lines.push('END:VCALENDAR');
  return `${lines.map(fold).join('\r\n')}\r\n`;
}

export function downloadICS(filename, items) {
  const blob = new Blob([buildICS(items)], { type: 'text/calendar;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename.endsWith('.ics') ? filename : `${filename}.ics`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const slug = (s) => String(s || 'weekend').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60) || 'weekend';
