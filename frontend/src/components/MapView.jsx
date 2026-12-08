// Leaflet + OpenStreetMap tiles (free, attribution required). Lazy-loaded so
// Leaflet only downloads when someone opens the map.
import { useEffect, useMemo } from 'react';
import { CircleMarker, MapContainer, Popup, TileLayer, useMap } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import { formatDay, formatTime } from '../lib/dates';

const MAP_COLORS = { concerts: '#FF6B35', events: '#A78BFA', dining: '#34D399', locations: '#60A5FA' };
const LABELS = { concerts: 'Concerts', events: 'Events', dining: 'Dining', locations: 'Places' };

function FitBounds({ points, center }) {
  const map = useMap();
  // Refit only when the set of points actually changes (not on every render)
  const signature = points.map((p) => `${p.lat.toFixed(4)},${p.lng.toFixed(4)}`).join('|');
  const centerKey = center ? center.join(',') : '';
  useEffect(() => {
    if (points.length > 1) map.fitBounds(points.map((p) => [p.lat, p.lng]), { padding: [40, 40], maxZoom: 14 });
    else if (points.length === 1) map.setView([points[0].lat, points[0].lng], 13);
    else if (center) map.setView(center, 11);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, signature, centerKey]);
  return null;
}

const hasCoords = (i) => Number.isFinite(i?.lat) && Number.isFinite(i?.lng);

export default function MapView({ groups, center }) {
  // groups: [{category, items}]
  const points = useMemo(
    () => groups.flatMap(({ category, items }) => items.filter(hasCoords).map((item) => ({ ...item, category }))),
    [groups],
  );
  const missing = groups.reduce((n, g) => n + g.items.filter((i) => !hasCoords(i)).length, 0);
  const start = center || (points[0] ? [points[0].lat, points[0].lng] : [39.5, -98.35]);

  return (
    <>
      <div className="map-legend">
        {groups.map(({ category, items }) => (
          <span key={category}>
            <span className="dot" style={{ background: MAP_COLORS[category] }} />
            {LABELS[category]} ({items.filter(hasCoords).length})
          </span>
        ))}
        {missing > 0 && (
          <span className="map-note">
            {missing} more {missing === 1 ? 'result has' : 'results have'} no map location. See the List view.
          </span>
        )}
      </div>
      <div className="map-wrap">
        <MapContainer center={start} zoom={center ? 11 : 4} scrollWheelZoom>
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
            url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
            maxZoom={19}
          />
          <FitBounds points={points} center={center} />
          {points.map((p, i) => (
            <CircleMarker
              key={`${p.category}-${p.name}-${i}`}
              center={[p.lat, p.lng]}
              radius={7}
              pathOptions={{ color: '#0D0D0D', weight: 1.5, fillColor: MAP_COLORS[p.category], fillOpacity: 0.95 }}
            >
              <Popup>
                <div className="map-popup">
                  <h4>{p.name}</h4>
                  {(p.date || p.time) && <p>{[formatDay(p.date), formatTime(p.time)].filter(Boolean).join(' • ')}</p>}
                  <p>{p.venue || p.address || p.neighborhood}</p>
                  {(p.url || p.website || p.google_maps_url) && (
                    <a href={p.url || p.website || p.google_maps_url} target="_blank" rel="noopener noreferrer">Open →</a>
                  )}
                </div>
              </Popup>
            </CircleMarker>
          ))}
        </MapContainer>
      </div>
    </>
  );
}
