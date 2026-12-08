import { weatherInfo } from '../lib/weather';

// Compact one-row forecast strip (matches the live site). Hidden when no
// forecast is available yet (more than ~2 weeks out).
export default function WeatherBar({ weather }) {
  if (!Array.isArray(weather) || weather.length === 0) return null;
  return (
    <div className="weather" aria-label="Weekend forecast">
      {weather.map((day) => {
        const w = weatherInfo(day.weatherCode);
        const date = new Date(`${day.date}T12:00:00`).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
        return (
          <div key={day.date} className="weather-day" title={w.desc}>
            <div className="when">
              <div className="day">{day.dayName}</div>
              <div className="date">{date}</div>
            </div>
            <span className="icon" role="img" aria-label={w.desc}>{w.icon}</span>
            <div className="temps">
              <span className="high">{day.high}°</span>
              <span className="low">{day.low}°</span>
            </div>
          </div>
        );
      })}
    </div>
  );
}
