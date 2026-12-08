import CityInput from './CityInput';
import DatePicker from './DatePicker';

export default function SearchForm({
  city, onCityChange, onCitySelect, dates, onDatesChange, onSearch, searching, error, canSearch,
}) {
  return (
    <div className="hero">
      <h1>Discover your<br />perfect weekend</h1>
      <p className="lede">AI-powered search across concerts, dining, events &amp; attractions</p>
      <div className="search-row">
        <CityInput value={city} onChange={onCityChange} onSelect={onCitySelect} onSubmit={() => canSearch && onSearch()} />
        <DatePicker {...dates} onChange={onDatesChange} />
      </div>
      <button type="button" className="btn-primary" onClick={onSearch} disabled={!canSearch || searching}>
        {searching ? (
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 12 }}>
            <span className="spinner" /> Searching…
          </span>
        ) : 'Search Weekend'}
      </button>
      {error && <p className="form-error" role="alert">{error}</p>}
      <p className="sources-note">Sources: Ticketmaster • Google Places • Parallel • Eater • The Infatuation • Reddit • Atlas Obscura</p>
    </div>
  );
}
