"""Weather via Open-Meteo (free, no API key).

Provides daily forecasts and a simple go/no-go verdict for travel dates.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import httpx

_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_WMO_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Depositing rime fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Dense drizzle",
    61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    71: "Slight snow", 73: "Snow", 75: "Heavy snow",
    80: "Rain showers", 81: "Moderate showers", 82: "Violent showers",
    95: "Thunderstorm", 96: "Thunderstorm w/ hail", 99: "Severe thunderstorm",
}


def _verdict_from_days(days: list[dict[str, Any]]) -> tuple[str, str]:
    """Return (verdict, summary) over the whole window."""
    if not days:
        return "caution", "No forecast data available"
    heavy_rain = sum(1 for d in days if d["rain_chance"] >= 60 or d["weather_code"] in (65, 82, 95, 96, 99))
    wet_days = sum(1 for d in days if d["rain_chance"] >= 40)
    avg_temp = sum((d["temp_min"] + d["temp_max"]) / 2 for d in days) / len(days)

    ratio_heavy = heavy_rain / len(days)
    if ratio_heavy > 0.5:
        return "bad", f"Heavy rain expected on {heavy_rain}/{len(days)} days"
    if ratio_heavy > 0.2 or wet_days > len(days) / 2:
        return "caution", f"Unstable weather: rain likely on {wet_days}/{len(days)} days"
    if avg_temp > 35:
        return "caution", "Extremely hot — plan indoor/shaded activities"
    return "good", f"Mostly favourable conditions across {len(days)} day(s), avg ~{avg_temp:.0f}C"


async def get_forecast(lat: float, lon: float, start: date | None = None, end: date | None = None) -> dict[str, Any]:
    """Daily forecast for [start..end], clamped to Open-Meteo's 16-day horizon."""
    today = date.today()
    start = start or today
    end = max(end or start, start)
    # clamp: forecast horizon is today..today+16
    start = max(start, today)
    end = min(end, today + timedelta(days=16))
    if end < start:
        end = start

    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
        "timezone": "Asia/Ho_Chi_Minh",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
    }
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(_FORECAST_URL, params=params)
        resp.raise_for_status()
        data = resp.json()

    daily = data["daily"]
    days = [
        {
            "date": daily["time"][i],
            "temp_min": round(daily["temperature_2m_min"][i]),
            "temp_max": round(daily["temperature_2m_max"][i]),
            "rain_chance": daily["precipitation_probability_max"][i],
            "conditions": _WMO_CODES.get(daily["weather_code"][i], "Unknown"),
            "weather_code": daily["weather_code"][i],
        }
        for i in range(len(daily["time"]))
    ]
    verdict, summary = _verdict_from_days(days)
    return {"days": days, "verdict": verdict, "summary": summary}
