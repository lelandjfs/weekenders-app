import { weatherInfo } from '../lib/weather';

export default function WeatherBar({ weather }) {
  if (!weather) return null;
  if (weather === 'unavailable') {
    return <div className="notice">Weather forecast not yet available for this date range</div>;
  }
  return (
    <div className="weather">
      {weather.map((day) => {
        const w = weatherInfo(day.weatherCode);
        return (
          <div key={day.date} className="weather-day">
            <span className="icon" aria-hidden="true">{w.icon}</span>
            <div>
              <div className="day">{day.dayName}</div>
              <div className="desc">{w.desc}</div>
              {day.wind > 20 && <div className="wind">{day.wind} mph wind</div>}
            </div>
            <div className="temps">
              {day.high}°
              <div className="low">{day.low}°</div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
