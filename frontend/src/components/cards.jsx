import { formatDay, formatTime } from '../lib/dates';
import { downloadICS, isCalendarable, slug } from '../lib/ics';
import { cuisineOf } from '../lib/filters';

const SOURCE_LABELS = {
  ticketmaster: 'Ticketmaster',
  google_places: 'Google',
  parallel_places: 'Parallel',
  atlas_obscura: 'Atlas Obscura',
  timeout: 'Time Out',
  infatuation: 'Infatuation',
};
const sourceLabel = (s) => (s ? SOURCE_LABELS[s] || String(s).replace(/_/g, ' ') : null);

function Title({ href, children }) {
  return (
    <h3>
      {href ? <a className="stretched" href={href} target="_blank" rel="noopener noreferrer">{children}</a> : children}
    </h3>
  );
}

function CalendarButton({ item }) {
  if (!isCalendarable(item)) return null;
  return (
    <button
      type="button"
      className="cal"
      title="Download .ics"
      onClick={() => downloadICS(`${slug(item.name)}-${item.date}`, [item])}
    >
      + Calendar
    </button>
  );
}

export function TicketCard({ item, tag }) {
  const when = [formatDay(item.date), formatTime(item.time)].filter(Boolean).join(' • ');
  return (
    <article className={`card${item.url ? ' linked' : ''}`}>
      <div className="card-top">
        <p className="card-when">{when || 'Date TBA'}</p>
        {tag && <span className="tag">{tag}</span>}
      </div>
      <Title href={item.url}>{item.name}</Title>
      <p className="sub">{[item.venue, item.location].filter(Boolean).join(' · ') || item.description}</p>
      <div className="card-foot">
        <CalendarButton item={item} />
        {item.price_range && <span>{item.price_range}</span>}
        <span className="src">{sourceLabel(item.source)}</span>
      </div>
    </article>
  );
}

function Rating({ item }) {
  if (item.rating) return <span className="stars">★ {Number(item.rating).toFixed(1)}</span>;
  if (item.rating_tier) return <span className="tag neutral" style={{ textTransform: 'capitalize' }}>{item.rating_tier}</span>;
  return null;
}

export function DiningCard({ item }) {
  const href = item.website || item.google_maps_url;
  const cuisine = cuisineOf(item);
  return (
    <article className={`card${href ? ' linked' : ''}`}>
      <div className="card-top">
        <div className="tags">
          {cuisine && <span className="tag">{cuisine}</span>}
          {item.price_level && <span className="tag neutral">{item.price_level}</span>}
        </div>
        <Rating item={item} />
      </div>
      <Title href={href}>{item.name}</Title>
      <p className="sub">{item.description || item.neighborhood || item.address}</p>
      <div className="card-foot">
        {item.review_count ? <span>{item.review_count.toLocaleString()} reviews</span> : null}
        <span className="src">{sourceLabel(item.source)}</span>
      </div>
    </article>
  );
}

export function PlaceCard({ item }) {
  const href = item.website || item.google_maps_url;
  return (
    <article className={`card${href ? ' linked' : ''}`}>
      <div className="card-top">
        {item.category ? <span className="tag">{item.category}</span> : <span />}
        <Rating item={item} />
      </div>
      <Title href={href}>{item.name}</Title>
      <p className="sub">{item.description || item.address}</p>
      <div className="card-foot">
        {item.price && <span>{item.price}</span>}
        <span className="src">{sourceLabel(item.source)}</span>
      </div>
    </article>
  );
}

export function ResultCard({ category, item }) {
  if (category === 'concerts') return <TicketCard item={item} tag={item.genre} />;
  if (category === 'events') return <TicketCard item={item} tag={item.category} />;
  if (category === 'dining') return <DiningCard item={item} />;
  return <PlaceCard item={item} />;
}

export function SkeletonCard() {
  return (
    <div className="card skeleton" aria-hidden="true">
      <div className="skel-line w30" />
      <div className="skel-line tall w80" />
      <div className="skel-line w60" />
    </div>
  );
}
