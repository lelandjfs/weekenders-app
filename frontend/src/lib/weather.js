// Open-Meteo forecast (free, no key) for the searched weekend.

const WEATHER_CODES = {
  0: { icon: '☀️', desc: 'Clear' },
  1: { icon: '🌤️', desc: 'Mostly Clear' },
  2: { icon: '⛅', desc: 'Partly Cloudy' },
  3: { icon: '☁️', desc: 'Overcast' },
  45: { icon: '🌫️', desc: 'Foggy' },
  48: { icon: '🌫️', desc: 'Icy Fog' },
  51: { icon: '🌧️', desc: 'Light Drizzle' },
  53: { icon: '🌧️', desc: 'Drizzle' },
  55: { icon: '🌧️', desc: 'Heavy Drizzle' },
  61: { icon: '🌧️', desc: 'Light Rain' },
  63: { icon: '🌧️', desc: 'Rain' },
  65: { icon: '🌧️', desc: 'Heavy Rain' },
  66: { icon: '🌨️', desc: 'Freezing Rain' },
  67: { icon: '🌨️', desc: 'Heavy Freezing Rain' },
  71: { icon: '❄️', desc: 'Light Snow' },
  73: { icon: '❄️', desc: 'Snow' },
  75: { icon: '❄️', desc: 'Heavy Snow' },
  77: { icon: '🌨️', desc: 'Snow Grains' },
  80: { icon: '🌦️', desc: 'Light Showers' },
  81: { icon: '🌦️', desc: 'Showers' },
  82: { icon: '⛈️', desc: 'Heavy Showers' },
  85: { icon: '🌨️', desc: 'Snow Showers' },
  86: { icon: '🌨️', desc: 'Heavy Snow Showers' },
  95: { icon: '⛈️', desc: 'Thunderstorm' },
  96: { icon: '⛈️', desc: 'Thunderstorm + Hail' },
  99: { icon: '⛈️', desc: 'Heavy Thunderstorm' },
};

export const weatherInfo = (code) => WEATHER_CODES[code] || { icon: '🌡️', desc: 'Unknown' };

/** Returns an array of days, or 'unavailable'. */
export async function fetchWeather(lat, lon, startDate, endDate) {
  if (lat == null || lon == null || !startDate || !endDate) return 'unavailable';
  const daysOut = Math.ceil((new Date(`${startDate}T12:00:00`) - new Date()) / 86400000);
  if (daysOut > 14) return 'unavailable';
  try {
    const url = `https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}`
      + '&daily=weather_code,temperature_2m_max,temperature_2m_min,wind_speed_10m_max'
      + `&temperature_unit=fahrenheit&timezone=auto&start_date=${startDate}&end_date=${endDate}`;
    const res = await fetch(url);
    const data = await res.json();
    if (!data.daily?.time) return 'unavailable';
    return data.daily.time.map((date, i) => ({
      date,
      dayName: new Date(`${date}T12:00:00`).toLocaleDateString('en-US', { weekday: 'short' }),
      weatherCode: data.daily.weather_code[i],
      high: Math.round(data.daily.temperature_2m_max[i]),
      low: Math.round(data.daily.temperature_2m_min[i]),
      wind: Math.round(data.daily.wind_speed_10m_max[i]),
    }));
  } catch {
    return 'unavailable';
  }
}
