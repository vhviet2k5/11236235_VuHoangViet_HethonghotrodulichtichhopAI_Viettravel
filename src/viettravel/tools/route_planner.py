"""Route planning + stop-order optimization via OSRM (free public server).

`route_with_geometry` drives both the /trip service (an approximate TSP that
picks a visiting order) and the /route service (follow the given order), and
adds the road polyline the map needs.

Every call degrades to straight-line haversine estimates when OSRM is
unreachable, so the planner keeps working offline - the caller can tell the two
apart via `geometry_source`.
"""

from __future__ import annotations

from typing import Any

import httpx

from viettravel.places.geo import haversine_km

_OSRM_BASE = "https://router.project-osrm.org"

# Average road speed used when we have to estimate a leg ourselves.
_FALLBACK_SPEED_KMH = 40.0


async def route_with_geometry(
    stops: list[dict[str, Any]], optimize: bool = False
) -> dict[str, Any]:
    """Route through `stops`, returning legs plus a drawable polyline.

    `optimize=True` reorders the stops (first one pinned as the origin);
    `optimize=False` follows the order given, which is what the manual planner
    wants once the user has arranged the stops themselves.

    Returns `geometry` as `[[lat, lon], ...]` - already flipped from GeoJSON's
    `[lon, lat]` so Leaflet can consume it directly.
    """
    if len(stops) < 2:
        return {
            "stops": [{**s, "arrival_order": i} for i, s in enumerate(stops)],
            "legs": [],
            "total_distance_km": 0.0,
            "total_duration_min": 0.0,
            "order_optimized": False,
            "geometry": [[s["lat"], s["lon"]] for s in stops],
            "geometry_source": "straight_line",
        }

    coords = ";".join(f"{s['lon']:.6f},{s['lat']:.6f}" for s in stops)
    service = "trip" if optimize else "route"
    url = f"{_OSRM_BASE}/{service}/v1/driving/{coords}"
    params: dict[str, str] = {"overview": "full", "geometries": "geojson"}
    if optimize:
        params.update({"roundtrip": "false", "source": "first"})

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            data = resp.json()
    except Exception:  # noqa: BLE001 - any failure means we estimate locally
        data = {"code": "error"}

    if data.get("code") != "Ok":
        return _straight_line_route(stops)

    return _parse_osrm(data, stops, optimize)


def _parse_osrm(
    data: dict[str, Any], stops: list[dict[str, Any]], optimize: bool
) -> dict[str, Any]:
    route = (data.get("trips") or data.get("routes"))[0]
    geometry = [[lat, lon] for lon, lat in route["geometry"]["coordinates"]]

    if optimize:
        # /trip lists waypoints in *input* order; each one carries the position
        # it was given in the optimized tour. Inverting that mapping is what
        # actually yields the visiting order.
        ordered: list[dict[str, Any]] = [{}] * len(stops)
        for input_index, waypoint in enumerate(data["waypoints"]):
            ordered[waypoint["waypoint_index"]] = stops[input_index]
    else:
        ordered = list(stops)

    legs = []
    for i, leg in enumerate(route["legs"]):
        legs.append({
            "from_stop": ordered[i]["name"],
            "to_stop": ordered[i + 1]["name"],
            "distance_km": round(leg["distance"] / 1000, 1),
            "duration_min": round(leg["duration"] / 60),
        })

    return {
        "stops": [
            {"name": s["name"], "lat": s["lat"], "lon": s["lon"], "arrival_order": i}
            for i, s in enumerate(ordered)
        ],
        "legs": legs,
        "total_distance_km": round(route["distance"] / 1000, 1),
        "total_duration_min": round(route["duration"] / 60),
        "order_optimized": optimize,
        "geometry": geometry,
        "geometry_source": "osrm",
    }


def _straight_line_route(stops: list[dict[str, Any]]) -> dict[str, Any]:
    """Haversine estimate in the given order, used when OSRM is unavailable."""
    legs, total = [], 0.0
    for a, b in zip(stops, stops[1:]):
        d = haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])
        legs.append({
            "from_stop": a["name"],
            "to_stop": b["name"],
            "distance_km": round(d, 1),
            "duration_min": round(d / _FALLBACK_SPEED_KMH * 60),
        })
        total += d
    return {
        "stops": [
            {"name": s["name"], "lat": s["lat"], "lon": s["lon"], "arrival_order": i}
            for i, s in enumerate(stops)
        ],
        "legs": legs,
        "total_distance_km": round(total, 1),
        "total_duration_min": sum(leg["duration_min"] for leg in legs),
        "order_optimized": False,
        "geometry": [[s["lat"], s["lon"]] for s in stops],
        "geometry_source": "straight_line",
    }
