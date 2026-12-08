import { describe, expect, it } from 'vitest';
import { formatRange, matchPreset, validateCustomRange, weekendRange } from '../dates';
import { buildICS } from '../ics';
import { buildShareUrl, readShareParams } from '../share';
import { applyFilters, EMPTY_FILTERS, filterOptions } from '../filters';

const at = (iso) => new Date(`${iso}T10:00:00`);

describe('weekendRange (mirrors backend get_weekend_dates)', () => {
  it.each([
    ['2026-12-07', 0, '2026-12-11', '2026-12-13'], // Monday
    ['2026-12-11', 0, '2026-12-11', '2026-12-13'], // Friday
    ['2026-12-12', 0, '2026-12-12', '2026-12-13'], // Saturday: rest of weekend
    ['2026-12-13', 0, '2026-12-13', '2026-12-13'], // Sunday
    ['2026-12-07', 1, '2026-12-18', '2026-12-20'],
    ['2026-12-12', 1, '2026-12-18', '2026-12-20'],
    ['2026-12-07', 2, '2026-12-25', '2026-12-27'],
  ])('%s +%i weeks', (today, weeks, start, end) => {
    expect(weekendRange(weeks, at(today))).toEqual({ start, end });
  });

  it('labels and presets', () => {
    expect(formatRange('2026-12-11', '2026-12-13')).toBe('Dec 11 – 13');
    expect(formatRange('2026-12-31', '2027-01-02')).toBe('Dec 31 – Jan 2');
    expect(matchPreset('2026-12-18', '2026-12-20', at('2026-12-07'))).toBe('next-weekend');
    expect(matchPreset('2026-12-24', '2026-12-26', at('2026-12-07'))).toBe('custom');
  });

  it('validates custom ranges', () => {
    const now = at('2026-12-07');
    expect(validateCustomRange('2026-12-24', '2026-12-26', now)).toBe('');
    expect(validateCustomRange('2026-12-26', '2026-12-24', now)).toMatch(/after/);
    expect(validateCustomRange('2026-12-01', '2026-12-20', now)).toMatch(/7 days/);
    expect(validateCustomRange('2026-11-01', '2026-11-02', now)).toMatch(/past/);
  });
});

describe('share links', () => {
  it('round-trips city and dates', () => {
    const url = buildShareUrl({ city: 'Fort Collins, CO', start: '2026-12-11', end: '2026-12-13' }, 'https://weekenderapp.xyz/?old=1#x');
    expect(url).toBe('https://weekenderapp.xyz/?city=Fort+Collins%2C+CO&start=2026-12-11&end=2026-12-13');
    expect(readShareParams(new URL(url).search)).toEqual({ city: 'Fort Collins, CO', start: '2026-12-11', end: '2026-12-13' });
    expect(readShareParams('?city=Denver&start=nope')).toEqual({ city: 'Denver', start: null, end: null });
    expect(readShareParams('?foo=1')).toBeNull();
  });
});

describe('ics export', () => {
  it('builds valid VEVENTs with CRLF, escaping and all-day fallback', () => {
    const ics = buildICS([
      { name: 'Show, with; commas', venue: 'Ogden Theatre', location: 'Denver, CO', date: '2026-12-11', time: '23:30:00', url: 'https://tm.com/e/1' },
      { name: 'Festival', date: '2026-12-12' },
      { name: 'No date' },
    ], new Date(Date.UTC(2026, 11, 7, 12)));
    expect(ics.startsWith('BEGIN:VCALENDAR\r\nVERSION:2.0\r\n')).toBe(true);
    expect(ics.match(/BEGIN:VEVENT/g)).toHaveLength(2);
    expect(ics).toContain('SUMMARY:Show\\, with\\; commas');
    expect(ics).toContain('DTSTART:20261211T233000');
    expect(ics).toContain('DTEND:20261212T013000'); // crosses midnight
    expect(ics).toContain('DTSTART;VALUE=DATE:20261212');
    expect(ics).toContain('DTEND;VALUE=DATE:20261213');
    expect(ics).toContain('DTSTAMP:20261207T120000Z');
    expect(ics.split('\r\n').every((l) => new TextEncoder().encode(l).length <= 75)).toBe(true);
  });
});

describe('filters', () => {
  const results = {
    concerts: [{ name: 'A', genre: 'Rock', date: '2026-12-11', time: '20:00:00' }, { name: 'B', genre: 'Jazz', date: '2026-12-12', time: '14:00:00' }],
    dining: [{ name: 'R', cuisine_type: 'Thai', price_level: '$$', rating: 4.6 }, { name: 'S', cuisine_type: 'BBQ', price_level: '$', rating: 4.1 }],
    events: [],
    locations: [{ name: 'P', category: 'Parks', rating_tier: 'excellent' }, { name: 'Q', category: 'Parks', rating_tier: 'good' }],
  };
  it('uses cuisine_type for dining options and filters', () => {
    expect(filterOptions(results).cuisines).toEqual(['BBQ', 'Thai']);
    const f = { ...EMPTY_FILTERS.dining, cuisines: ['Thai'] };
    expect(applyFilters('dining', results.dining, f).map((d) => d.name)).toEqual(['R']);
  });
  it('treats Parallel rating tiers as stars for 4.5+', () => {
    const f = { ...EMPTY_FILTERS.locations, ratings: ['4.5'] };
    expect(applyFilters('locations', results.locations, f).map((d) => d.name)).toEqual(['P']);
  });
  it('filters concerts by day and time of day', () => {
    const f = { ...EMPTY_FILTERS.concerts, days: ['Sat'], times: ['afternoon'] };
    expect(applyFilters('concerts', results.concerts, f).map((d) => d.name)).toEqual(['B']);
  });
});
