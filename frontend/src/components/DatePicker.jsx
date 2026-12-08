import { useEffect, useRef, useState } from 'react';
import { DATE_PRESETS, formatRange, toISO, validateCustomRange, weekendRange } from '../lib/dates';

export default function DatePicker({ dateKey, customStart, customEnd, onChange }) {
  const [open, setOpen] = useState(false);
  const [draftStart, setDraftStart] = useState(customStart);
  const [draftEnd, setDraftEnd] = useState(customEnd);
  const ref = useRef(null);
  const today = toISO(new Date());
  const customError = dateKey === 'custom' && (draftStart || draftEnd) ? validateCustomRange(draftStart, draftEnd) : '';

  useEffect(() => {
    const close = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, []);

  const preset = DATE_PRESETS.find((p) => p.key === dateKey);
  const label = preset
    ? preset.label
    : customStart && customEnd ? formatRange(customStart, customEnd) : 'Custom Dates';

  return (
    <div ref={ref} className="date-field">
      <button type="button" className="date-button" aria-haspopup="listbox" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span>{label}</span>
        <span className={`chev${open ? ' open' : ''}`}>▾</span>
      </button>
      {open && (
        <div className="dropdown date-menu" role="listbox">
          {DATE_PRESETS.map((p) => {
            const r = weekendRange(p.weeksAhead);
            return (
              <button
                key={p.key}
                type="button"
                role="option"
                aria-selected={dateKey === p.key}
                className={`dropdown-item date-option${dateKey === p.key ? ' selected' : ''}`}
                onClick={() => { onChange({ dateKey: p.key }); setOpen(false); }}
              >
                <span>{p.label}</span>
                <span className="sub">{formatRange(r.start, r.end)}</span>
              </button>
            );
          })}
          <button
            type="button"
            role="option"
            aria-selected={dateKey === 'custom'}
            className={`dropdown-item date-option${dateKey === 'custom' ? ' selected' : ''}`}
            onClick={() => onChange({ dateKey: 'custom' })}
          >
            <span>Custom Dates</span>
            <span className="sub">Up to 7 days</span>
          </button>
          {dateKey === 'custom' && (
            <div className="custom-dates">
              <div>
                <label htmlFor="start-date">Start date</label>
                <input id="start-date" type="date" min={today} value={draftStart} onChange={(e) => setDraftStart(e.target.value)} />
              </div>
              <div>
                <label htmlFor="end-date">End date</label>
                <input id="end-date" type="date" min={draftStart || today} value={draftEnd} onChange={(e) => setDraftEnd(e.target.value)} />
              </div>
              {customError && <div className="field-error">{customError}</div>}
              <button
                type="button"
                className="btn-primary"
                style={{ padding: 12, fontSize: 14 }}
                disabled={!draftStart || !draftEnd || !!customError}
                onClick={() => { onChange({ dateKey: 'custom', customStart: draftStart, customEnd: draftEnd }); setOpen(false); }}
              >
                Apply Dates
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
