"""Weather Checker sub-agent.

Own focused pipeline: geocode -> Open-Meteo forecast -> verdict.
Returns a structured digest for the supervisor agent to synthesize.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from viettravel.tools.geocode import resolve_vietnam_location
from viettravel.tools.weather import get_forecast


async def run_weather_agent(
    location: str,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any]:
    """Returns {location, lat, lon, display_name, verdict, summary, days}.

    Raises ValueError if the location can't be resolved in Vietnam.
    """
    geo = await resolve_vietnam_location(location)
    forecast = await get_forecast(geo["lat"], geo["lon"], start_date, end_date)
    return {
        "location": location,
        "lat": geo["lat"],
        "lon": geo["lon"],
        "display_name": geo["display_name"],
        "verdict": forecast["verdict"],
        "summary": forecast["summary"],
        "days": forecast["days"],
    }
