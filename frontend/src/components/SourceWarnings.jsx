// Shown when a source failed (missing/expired key, rate limit, outage).
export default function SourceWarnings({ errors }) {
  if (!errors?.length) return null;
  const sources = Array.from(new Set(errors.map((e) => e.source)));
  const rateLimited = errors.some((e) => e.type === 'rate_limit');
  return (
    <div className="warn" role="status">
      <span style={{ color: '#FBBF24', fontSize: 18 }} aria-hidden="true">⚠</span>
      <div>
        <p className="title">{rateLimited ? 'Some sources hit their limits' : 'Some sources unavailable'}</p>
        <p className="detail">{sources.join(', ')} — results may be incomplete</p>
      </div>
    </div>
  );
}
