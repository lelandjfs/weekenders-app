// App shell: owns search state and wires the pieces together.
// UI pieces live in ./components, pure helpers in ./lib.
import { useCallback, useEffect, useRef, useState } from 'react';
import './styles.css';
import Header from './components/Header';
import SearchForm from './components/SearchForm';
import ResultsView from './components/ResultsView';
import SubscribeTab from './components/SubscribeTab';
import { CATEGORIES, SearchError, streamSearch } from './lib/api';
import { CITIES } from './lib/cities';
import { matchPreset, rangeFor, toISO, validateCustomRange, weekendRange } from './lib/dates';
import { EMPTY_FILTERS } from './lib/filters';
import { buildShareUrl, readShareParams, syncUrl } from './lib/share';
import { fetchWeather } from './lib/weather';

const emptyResults = (start = null, end = null) => ({
  city: null, start_date: start, end_date: end, coordinates: null,
  concerts: [], dining: [], events: [], locations: [], errors: [],
});
const allStatus = (value) => Object.fromEntries(CATEGORIES.map((c) => [c, value]));

const findCity = (text) => {
  const t = text.trim().toLowerCase();
  return CITIES.find((c) => `${c.name}, ${c.state}`.toLowerCase() === t || c.name.toLowerCase() === t) || null;
};

export default function WeekenderApp() {
  const [activeTab, setActiveTab] = useState('search');
  const [phase, setPhase] = useState('form');
  const [cityInput, setCityInput] = useState('');
  const [dates, setDates] = useState({ dateKey: 'this-weekend', customStart: '', customEnd: '' });
  const [searching, setSearching] = useState(false);
  const [formError, setFormError] = useState('');
  const [searchedCity, setSearchedCity] = useState('');
  const [results, setResults] = useState(emptyResults());
  const [status, setStatus] = useState(allStatus('loading'));
  const [done, setDone] = useState(false);
  const [weather, setWeather] = useState(null);
  const [center, setCenter] = useState(null);
  const [activeCategory, setActiveCategory] = useState('all');
  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const [toast, setToast] = useState('');
  const abortRef = useRef(null);
  const bootedRef = useRef(false);
  const toastTimer = useRef(null);

  const showToast = useCallback((msg) => {
    setToast(msg);
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(''), 2600);
  }, []);

  const runSearch = useCallback(async (cityText, range) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    const known = findCity(cityText);
    setSearching(true);
    setFormError('');
    setSearchedCity(known ? `${known.name}, ${known.state}` : cityText.trim());
    setResults(emptyResults(range.start, range.end));
    setStatus(allStatus('loading'));
    setDone(false);
    setWeather(null);
    setCenter(known ? [known.lat, known.lon] : null);
    setActiveCategory('all');
    setFilters(EMPTY_FILTERS);
    setPhase('results');

    let gotMeta = false;
    const onEvent = (event) => {
      if (controller.signal.aborted) return;
      if (event.type === 'meta') {
        gotMeta = true;
        setResults((r) => ({ ...r, city: event.city, start_date: event.start_date, end_date: event.end_date, coordinates: event.coordinates }));
        syncUrl({ city: cityText.trim(), start: event.start_date, end: event.end_date });
        const [lat, lon] = known ? [known.lat, known.lon] : event.coordinates || [];
        if (!known && lat != null) setCenter([lat, lon]);
        fetchWeather(lat, lon, event.start_date, event.end_date).then((w) => {
          if (!controller.signal.aborted) setWeather(w);
        });
      } else if (event.type === 'section') {
        setResults((r) => ({ ...r, [event.category]: event.items || [] }));
        setStatus((s) => ({ ...s, [event.category]: event.final ? 'final' : 'partial' }));
      } else if (event.type === 'done') {
        setResults((r) => ({ ...r, errors: event.errors || [] }));
      }
    };

    try {
      await streamSearch({ city: cityText.trim(), start_date: range.start, end_date: range.end }, onEvent, { signal: controller.signal });
    } catch (err) {
      if (controller.signal.aborted) return;
      if (!gotMeta) {
        setPhase('form');
        setFormError(err instanceof SearchError ? err.message : 'Failed to connect. Please try again.');
      } else {
        setResults((r) => ({ ...r, errors: [...r.errors, { source: 'Connection', type: 'error', message: 'Connection lost' }] }));
      }
    } finally {
      if (!controller.signal.aborted) {
        setSearching(false);
        setDone(true);
        setStatus((s) => Object.fromEntries(Object.entries(s).map(([k]) => [k, 'final'])));
      }
    }
  }, []);

  // Open a shared link: ?city=Denver%2C%20CO&start=YYYY-MM-DD&end=YYYY-MM-DD
  useEffect(() => {
    if (bootedRef.current) return;
    bootedRef.current = true;
    const shared = readShareParams();
    if (!shared) return;
    setCityInput(shared.city);
    let range = shared.start && shared.end ? { start: shared.start, end: shared.end } : null;
    if (range && (validateCustomRange(range.start, range.end) || range.end < toISO(new Date()))) {
      showToast('That weekend has passed. Showing this weekend instead.');
      range = null;
    }
    if (!range) range = weekendRange(0);
    const key = matchPreset(range.start, range.end);
    setDates({ dateKey: key, customStart: key === 'custom' ? range.start : '', customEnd: key === 'custom' ? range.end : '' });
    runSearch(shared.city, range);
  }, [runSearch, showToast]);

  useEffect(() => () => abortRef.current?.abort(), []);

  const range = rangeFor(dates.dateKey, dates.customStart, dates.customEnd);
  const canSearch = cityInput.trim().length >= 2 && !!range;

  const onSearch = () => {
    if (!canSearch) {
      if (!range) setFormError('Pick your custom dates first.');
      return;
    }
    runSearch(cityInput, range);
  };

  const onNewSearch = () => {
    abortRef.current?.abort();
    setSearching(false);
    setPhase('form');
    setResults(emptyResults());
    setWeather(null);
    syncUrl(null);
  };

  const onShare = async () => {
    const url = buildShareUrl({ city: searchedCity, start: results.start_date, end: results.end_date });
    try {
      if (navigator.share && window.matchMedia('(max-width: 760px)').matches) {
        await navigator.share({ title: `Weekend in ${searchedCity}`, url });
        return;
      }
      await navigator.clipboard.writeText(url);
      showToast('Link copied');
    } catch {
      window.prompt('Copy this link', url);
    }
  };

  return (
    <div className="app">
      <Header
        activeTab={activeTab}
        onTab={setActiveTab}
        onHome={() => { setActiveTab('search'); onNewSearch(); }}
      />
      <main className="main">
        {activeTab === 'subscribe' ? (
          <SubscribeTab />
        ) : phase === 'form' ? (
          <SearchForm
            city={cityInput}
            onCityChange={(v) => { setCityInput(v); setFormError(''); }}
            onCitySelect={(c) => { setCityInput(`${c.name}, ${c.state}`); setFormError(''); }}
            dates={dates}
            onDatesChange={(d) => { setDates((prev) => ({ ...prev, ...d })); setFormError(''); }}
            onSearch={onSearch}
            searching={searching}
            error={formError}
            canSearch={canSearch}
          />
        ) : (
          <ResultsView
            cityLabel={searchedCity}
            results={results}
            status={status}
            done={done}
            weather={weather}
            center={center}
            activeCategory={activeCategory}
            onCategory={setActiveCategory}
            filters={filters}
            onFiltersChange={(category, f) => setFilters((prev) => ({ ...prev, [category]: f }))}
            onClearFilters={(category) => setFilters((prev) => ({ ...prev, [category]: EMPTY_FILTERS[category] }))}
            onNewSearch={onNewSearch}
            onShare={onShare}
          />
        )}
      </main>
      {toast && <div className="toast" role="status">{toast}</div>}
    </div>
  );
}
