import ScrollFade from './ScrollFade';
import { hasActiveFilters, toggle } from '../lib/filters';

function Pills({ values, selected, onToggle, render = (v) => v }) {
  return values.map((v) => (
    <button key={v} type="button" className={`pill${selected.includes(v) ? ' on' : ''}`} aria-pressed={selected.includes(v)} onClick={() => onToggle(v)}>
      {render(v)}
    </button>
  ));
}

const Divider = () => <span className="divider" />;

export default function FilterBar({ category, options, filters, onChange, onClear }) {
  if (category === 'all') return null;
  const f = filters[category];
  const set = (field) => (v) => onChange(category, { ...f, [field]: toggle(f[field], v) });
  const star = (v) => `${v} ★`;

  let content = null;
  if (category === 'concerts') {
    content = (
      <>
        <Pills values={options.genres} selected={f.genres} onToggle={set('genres')} />
        {options.genres.length > 0 && <Divider />}
        {options.concertDays.length > 1 && <Pills values={options.concertDays} selected={f.days} onToggle={set('days')} />}
        <Pills values={['evening', 'afternoon']} selected={f.times} onToggle={set('times')} render={(v) => v[0].toUpperCase() + v.slice(1)} />
      </>
    );
  } else if (category === 'dining') {
    content = (
      <>
        <Pills values={options.cuisines} selected={f.cuisines} onToggle={set('cuisines')} />
        {options.cuisines.length > 0 && <Divider />}
        <Pills values={['$', '$$', '$$$', '$$$$']} selected={f.prices} onToggle={set('prices')} />
        <Divider />
        <Pills values={['4', '4.5']} selected={f.ratings} onToggle={set('ratings')} render={(v) => `${v}+ ★`} />
      </>
    );
  } else if (category === 'events') {
    content = (
      <>
        <Pills values={options.eventCategories} selected={f.categories} onToggle={set('categories')} />
        {options.eventCategories.length > 0 && options.eventDays.length > 1 && <Divider />}
        {options.eventDays.length > 1 && <Pills values={options.eventDays} selected={f.days} onToggle={set('days')} />}
      </>
    );
  } else if (category === 'locations') {
    content = (
      <>
        <Pills values={options.placeCategories} selected={f.categories} onToggle={set('categories')} />
        {options.placeCategories.length > 0 && <Divider />}
        <Pills values={['4', '4.5']} selected={f.ratings} onToggle={set('ratings')} render={(v) => star(`${v}+`)} />
      </>
    );
  }

  return (
    <ScrollFade className="filters" role="group" aria-label="Filters">
      {content}
      {hasActiveFilters(f) && (
        <>
          <Divider />
          <button type="button" className="pill clear" onClick={() => onClear(category)}>Clear</button>
        </>
      )}
    </ScrollFade>
  );
}
