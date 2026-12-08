// Category filters (multiselect; an empty list means "no filter").
import { weekdayShort } from './dates';

export const EMPTY_FILTERS = {
  concerts: { genres: [], days: [], times: [] },
  dining: { cuisines: [], prices: [], ratings: [] },
  events: { categories: [], days: [] },
  locations: { categories: [], ratings: [] },
};

const DAY_ORDER = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const uniq = (values) => Array.from(new Set(values.filter(Boolean)));
const byDay = (a, b) => DAY_ORDER.indexOf(a) - DAY_ORDER.indexOf(b);

export const cuisineOf = (d) => d.cuisine_type || d.cuisine || null;

// Parallel Places returns a tier instead of stars
const TIER_SCORE = { excellent: 4.6, great: 4.3, 'very good': 4.2, good: 4.0 };
export function ratingScore(item) {
  const r = parseFloat(item.rating);
  if (!Number.isNaN(r)) return r;
  return TIER_SCORE[String(item.rating_tier || '').toLowerCase()] || 0;
}

export function filterOptions(results) {
  return {
    genres: uniq((results.concerts || []).map((c) => c.genre)).sort(),
    concertDays: uniq((results.concerts || []).map((c) => weekdayShort(c.date))).sort(byDay),
    cuisines: uniq((results.dining || []).map(cuisineOf)).sort(),
    eventCategories: uniq((results.events || []).map((e) => e.category)).sort(),
    eventDays: uniq((results.events || []).map((e) => weekdayShort(e.date))).sort(byDay),
    placeCategories: uniq((results.locations || []).map((l) => l.category)).sort(),
  };
}

const passRating = (item, wanted) => !wanted.length || wanted.some((r) => ratingScore(item) >= parseFloat(r));

export function applyFilters(category, items, f) {
  if (!f) return items;
  switch (category) {
    case 'concerts':
      return items.filter((c) => (!f.genres.length || f.genres.includes(c.genre))
        && (!f.days.length || f.days.includes(weekdayShort(c.date)))
        && (!f.times.length || !c.time || f.times.includes(parseInt(c.time, 10) < 18 ? 'afternoon' : 'evening')));
    case 'dining':
      return items.filter((d) => (!f.cuisines.length || f.cuisines.includes(cuisineOf(d)))
        && (!f.prices.length || f.prices.includes('$'.repeat(((d.price_level || d.price || '').match(/\$/g) || []).length)))
        && passRating(d, f.ratings));
    case 'events':
      return items.filter((e) => (!f.categories.length || f.categories.includes(e.category))
        && (!f.days.length || f.days.includes(weekdayShort(e.date))));
    case 'locations':
      return items.filter((l) => (!f.categories.length || f.categories.includes(l.category)) && passRating(l, f.ratings));
    default:
      return items;
  }
}

export const hasActiveFilters = (f) => !!f && Object.values(f).some((v) => v.length > 0);

export const toggle = (list, value) => (list.includes(value) ? list.filter((v) => v !== value) : [...list, value]);
