import { lazy, Suspense, useMemo, useState } from 'react';
import ResultSection from './ResultSection';
import FilterBar from './FilterBar';
import WeatherBar from './WeatherBar';
import SourceWarnings from './SourceWarnings';
import { CATEGORIES } from '../lib/api';
import { formatRange } from '../lib/dates';
import { applyFilters, filterOptions, hasActiveFilters } from '../lib/filters';

const MapView = lazy(() => import('./MapView'));

const TAB_LABELS = { all: 'All', concerts: 'Concerts', dining: 'Dining', events: 'Events', locations: 'Places' };
const TAB_ORDER = ['all', 'concerts', 'dining', 'events', 'locations'];
const PREVIEW = 4;

export default function ResultsView({
  cityLabel, results, status, done, weather, center, activeCategory, onCategory,
  filters, onFiltersChange, onClearFilters, onNewSearch, onShare,
}) {
  const [view, setView] = useState('list');
  const options = useMemo(() => filterOptions(results), [results]);

  const counts = Object.fromEntries(CATEGORIES.map((c) => [c, results[c].length]));
  const total = CATEGORIES.reduce((n, c) => n + counts[c], 0);
  const anyLoading = CATEGORIES.some((c) => status[c] === 'loading');
  // Sections with source data but web picks still being merged are "partial".
  // The header must not show a final count until every section is final and the
  // stream has ended.
  const stillSearching = !done || CATEGORIES.some((c) => status[c] !== 'final');

  const visible = activeCategory === 'all' ? ['concerts', 'dining', 'events', 'locations'] : [activeCategory];
  const groups = visible.map((category) => {
    const all = results[category];
    const items = activeCategory === 'all' ? all : applyFilters(category, all, filters[category]);
    return { category, items, all };
  });

  const finishedEmpty = done && total === 0;

  return (
    <>
      <div className="results-head">
        <div>
          <h1>{cityLabel}</h1>
          <p className="meta">
            {formatRange(results.start_date, results.end_date)}
            {' • '}
            {stillSearching ? (
              <span className="searching" role="status">
                <span className="spinner tiny" aria-hidden="true" />
                {total > 0 ? `Searching… ${total} so far` : 'Searching…'}
              </span>
            ) : `${total} results`}
          </p>
        </div>
        <div className="results-actions">
          <button type="button" className={`btn-small${view === 'list' ? ' on' : ''}`} onClick={() => setView('list')} aria-pressed={view === 'list'}>List</button>
          <button type="button" className={`btn-small${view === 'map' ? ' on' : ''}`} onClick={() => setView('map')} aria-pressed={view === 'map'}>Map</button>
          <button type="button" className="btn-small" onClick={onShare}>Share</button>
          <button type="button" className="btn-small" onClick={onNewSearch}>New Search</button>
        </div>
      </div>

      <WeatherBar weather={weather} />
      <SourceWarnings errors={results.errors} />

      {finishedEmpty ? (
        <div className="empty-all">
          <div className="big">🗺️</div>
          <h2 style={{ marginBottom: 8 }}>Nothing turned up</h2>
          <p style={{ color: 'rgba(255,255,255,0.5)', marginBottom: 20 }}>
            We couldn&apos;t find anything for {cityLabel} on these dates. Try a different weekend or a nearby larger city.
          </p>
          <button type="button" className="btn-small" onClick={onNewSearch}>New Search</button>
        </div>
      ) : (
        <>
          <div className="cats" role="tablist" aria-label="Categories">
            {TAB_ORDER.map((key) => {
              const loading = key === 'all' ? anyLoading : status[key] === 'loading';
              const count = key === 'all' ? total : counts[key];
              return (
                <button
                  key={key}
                  type="button"
                  role="tab"
                  aria-selected={activeCategory === key}
                  className={`cat${activeCategory === key ? ' active' : ''}`}
                  onClick={() => onCategory(key)}
                >
                  {TAB_LABELS[key]} <span className="count">{loading && count === 0 ? '…' : count}</span>
                </button>
              );
            })}
          </div>

          <FilterBar
            category={activeCategory}
            options={options}
            filters={filters}
            onChange={onFiltersChange}
            onClear={onClearFilters}
          />

          {view === 'map' ? (
            <Suspense fallback={<div className="map-wrap" />}>
              <MapView groups={groups.map(({ category, items }) => ({ category, items }))} center={center} />
            </Suspense>
          ) : (
            groups.map(({ category, items, all }) => (
              <ResultSection
                key={category}
                category={category}
                items={activeCategory === 'all' ? items.slice(0, PREVIEW) : items}
                total={all.length}
                status={status[category]}
                preview={activeCategory === 'all'}
                onViewAll={() => onCategory(category)}
                filtered={activeCategory !== 'all' && hasActiveFilters(filters[category]) && all.length > 0}
                onClearFilters={() => onClearFilters(category)}
                city={cityLabel}
              />
            ))
          )}
        </>
      )}
    </>
  );
}
