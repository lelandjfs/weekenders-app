import { ResultCard, SkeletonCard } from './cards';
import { downloadICS, isCalendarable, slug } from '../lib/ics';

const SECTION_META = {
  concerts: { title: '♪ Concerts', noun: 'concerts', empty: 'No concerts on Ticketmaster for these dates.' },
  events: { title: '◈ Events', noun: 'events', empty: 'No events found for these dates.' },
  dining: { title: '◎ Dining', noun: 'restaurants', empty: 'No restaurants found.' },
  locations: { title: '◇ Places', noun: 'places', empty: 'No places found.' },
};

/**
 * status: 'loading' (nothing yet) | 'partial' (source data, web merge pending) | 'final'
 */
export default function ResultSection({
  category, items, total, status, preview, onViewAll, filtered, onClearFilters, city,
}) {
  const meta = SECTION_META[category];
  const calendarItems = items.filter(isCalendarable);
  return (
    <section className="section" aria-busy={status !== 'final'}>
      <div className="section-head">
        <h2>
          {meta.title}
          {status === 'partial' && <span className="updating">Adding local picks…</span>}
        </h2>
        <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
          {!preview && calendarItems.length > 1 && (
            <button
              type="button"
              className="link-btn"
              onClick={() => downloadICS(`${slug(city)}-${category}`, calendarItems)}
            >
              Export {calendarItems.length} to calendar
            </button>
          )}
          {preview && total > items.length && (
            <button type="button" className="link-btn" onClick={onViewAll}>View all {total} →</button>
          )}
        </div>
      </div>
      {status === 'loading' && items.length === 0 ? (
        <div className="grid">{[0, 1, 2, 3].map((i) => <SkeletonCard key={i} />)}</div>
      ) : items.length === 0 ? (
        <div className="empty">
          {filtered ? (
            <>
              <strong>Nothing matches these filters</strong>
              <button type="button" className="link-btn" onClick={onClearFilters}>Clear filters</button>
            </>
          ) : (
            <>
              <strong>{meta.empty}</strong>
              {category === 'concerts' || category === 'events'
                ? 'Try another weekend or a nearby bigger city.'
                : 'Try a nearby bigger city.'}
            </>
          )}
        </div>
      ) : (
        <div className="grid">
          {items.map((item, idx) => <ResultCard key={`${item.name}-${idx}`} category={category} item={item} />)}
        </div>
      )}
    </section>
  );
}
