"""POI (attractions/check-in spots) search via OpenStreetMap Overpass API."""

from __future__ import annotations

from typing import Any

import httpx

_OVERPASS = "https://overpass-api.de/api/interpreter"


async def search_pois(lat: float, lon: float, radius_m: int = 20000, limit: int = 10) -> list[dict[str, Any]]:
    """Find tourist attractions, viewpoints, beaches etc. near a point."""
    query = f"""
    [out:json][timeout:25];
    (
      node["tourism"~"^(attraction|viewpoint|beach_resort|museum|zoo|theme_park|artwork)$"](around:{radius_m},{lat},{lon});
      way["tourism"~"^(attraction|viewpoint|beach_resort|museum|zoo|theme_park)$"](around:{radius_m},{lat},{lon});
      node["natural"="beach"](around:{radius_m},{lat},{lon});
      way["natural"="beach"](around:{radius_m},{lat},{lon});
    );
    out center {limit * 3};
    """
    async with httpx.AsyncClient(timeout=35) as client:
        resp = await client.post(_OVERPASS, data={"data": query})
        resp.raise_for_status()
        data = resp.json()

    seen: set[str] = set()
    pois: list[dict[str, Any]] = []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        name = tags.get("name") or tags.get("name:vi")
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        lat_ = el.get("lat") or (el.get("center") or {}).get("lat")
        lon_ = el.get("lon") or (el.get("center") or {}).get("lon")
        if lat_ is None or lon_ is None:
            continue
        pois.append({
            "name": name,
            "lat": lat_,
            "lon": lon_,
            "kind": tags.get("tourism") or tags.get("natural", "attraction"),
            "description": _describe(tags),
        })
        if len(pois) >= limit:
            break
    return pois


def _describe(tags: dict[str, str]) -> str:
    parts = [v.title() for k, v in tags.items() if k in ("tourism", "natural", "historic")]
    return ", ".join(parts)
