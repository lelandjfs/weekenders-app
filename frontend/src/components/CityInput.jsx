import { useEffect, useRef, useState } from 'react';
import { CITIES } from '../lib/cities';

const matches = (query) => {
  const q = query.trim().toLowerCase();
  if (!q) return CITIES;
  return CITIES.filter((c) => c.name.toLowerCase().includes(q)
    || c.state.toLowerCase() === q
    || `${c.name}, ${c.state}`.toLowerCase().includes(q));
};

export default function CityInput({ value, onChange, onSelect, onSubmit }) {
  const [open, setOpen] = useState(false);
  const [highlight, setHighlight] = useState(-1);
  const ref = useRef(null);
  const options = matches(value).slice(0, 8);

  useEffect(() => {
    const close = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, []);

  const choose = (city) => {
    onSelect(city);
    setOpen(false);
    setHighlight(-1);
  };

  const onKeyDown = (e) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setOpen(true);
      setHighlight((h) => Math.min(h + 1, options.length - 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setHighlight((h) => Math.max(h - 1, 0));
    } else if (e.key === 'Enter') {
      if (open && highlight >= 0 && options[highlight]) {
        e.preventDefault();
        choose(options[highlight]);
      } else {
        setOpen(false);
        onSubmit?.();
      }
    } else if (e.key === 'Escape') {
      setOpen(false);
    }
  };

  return (
    <div ref={ref} className="city-field">
      <input
        className="city-input"
        type="text"
        placeholder="Search for a city..."
        aria-label="City"
        autoComplete="off"
        role="combobox"
        aria-expanded={open && options.length > 0}
        aria-controls="city-options"
        value={value}
        maxLength={80}
        onChange={(e) => { onChange(e.target.value); setOpen(true); setHighlight(-1); }}
        onFocus={() => setOpen(true)}
        onKeyDown={onKeyDown}
      />
      {open && options.length > 0 && (
        <div className="dropdown" id="city-options" role="listbox">
          {options.map((city, i) => (
            <button
              key={`${city.name}-${city.state}`}
              type="button"
              role="option"
              aria-selected={i === highlight}
              className={`dropdown-item${i === highlight ? ' highlight' : ''}`}
              onClick={() => choose(city)}
            >
              <span className="pin">◎</span>
              <span>{city.name}</span>
              <span className="state">{city.state}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
