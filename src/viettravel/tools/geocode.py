"""Geocoding via OpenStreetMap Nominatim (free). Results cached in-memory."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

_NOMINATIM = "https://nominatim.openstreetmap.org/search"
_HEADERS = {"User-Agent": "VietTravelCLI/0.1 (travel planning)"}
_cache: dict[str, Any] = {}


async def geocode(name: str) -> dict[str, Any] | None:
    """Resolve a place name to {name, lat, lon, display_name} or None."""
    key = name.strip().lower()
    if key in _cache:
        return _cache[key]

    params = {"q": name, "format": "json", "limit": 1, "accept-language": "vi"}
    async with httpx.AsyncClient(headers=_HEADERS, timeout=15) as client:
        resp = await client.get(_NOMINATIM, params=params)
        resp.raise_for_status()
        results = resp.json()

    if not results:
        _cache[key] = None
        return None

    r = results[0]
    out = {
        "name": name,
        "lat": float(r["lat"]),
        "lon": float(r["lon"]),
        "display_name": r.get("display_name", ""),
    }
    _cache[key] = out
    return out


async def resolve_vietnam_location(name: str) -> dict[str, Any]:
    """Geocode and verify the result is in Vietnam. Raises ValueError otherwise."""
    result = await geocode(f"{name}, Vietnam") or await geocode(name)
    if not result:
        raise ValueError(f"Could not find location: {name}")
    if "vietnam" not in result["display_name"].lower() and "việt nam" not in result["display_name"].lower():
        raise ValueError(f"{name} does not appear to be in Vietnam")
    return result


if __name__ == "__main__":
    print(asyncio.run(geocode("Ha Long")))
