"""Geodesic helpers shared by the catalog, the route tools and the agent.

Mirrored on the frontend by `web/src/lib/geo.ts` - keep the two in sync.
"""

from __future__ import annotations

import unicodedata
from math import asin, cos, degrees, radians, sin, sqrt
from typing import Any, Iterable, Sequence

EARTH_RADIUS_KM = 6371.0

# Latitude/longitude pair, always in (lat, lon) order.
Point = tuple[float, float]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two WGS84 points, in kilometres."""
    lat1, lon1, lat2, lon2 = map(radians, (lat1, lon1, lat2, lon2))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return EARTH_RADIUS_KM * 2 * asin(sqrt(h))


def project_on_segment(point: Point, start: Point, end: Point) -> tuple[float, float]:
    """`(distance_km, t)` for `point` against the segment `start`->`end`.

    `t` is the clamped position of the projection along the segment, 0 at
    `start` and 1 at `end`, which callers use to measure progress along a
    route.

    Uses an equirectangular projection around the point's latitude. Over the
    segment lengths we care about (OSRM emits a vertex every few hundred
    metres) the error is well under a percent, and it avoids the cost of a
    proper geodesic solution for what is ultimately a proximity filter.
    """
    lat0 = radians(point[0])
    kx = EARTH_RADIUS_KM * cos(lat0)  # km per radian of longitude at this latitude
    ky = EARTH_RADIUS_KM  # km per radian of latitude

    px, py = radians(point[1]) * kx, radians(point[0]) * ky
    ax, ay = radians(start[1]) * kx, radians(start[0]) * ky
    bx, by = radians(end[1]) * kx, radians(end[0]) * ky

    dx, dy = bx - ax, by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq == 0.0:
        return sqrt((px - ax) ** 2 + (py - ay) ** 2), 0.0

    # Projection parameter of the point onto the segment, clamped to it.
    t = ((px - ax) * dx + (py - ay) * dy) / seg_len_sq
    t = max(0.0, min(1.0, t))
    cx, cy = ax + t * dx, ay + t * dy
    return sqrt((px - cx) ** 2 + (py - cy) ** 2), t


def point_to_segment_km(point: Point, start: Point, end: Point) -> float:
    """Shortest distance from `point` to the segment `start`->`end`."""
    return project_on_segment(point, start, end)[0]


def point_to_polyline_km(point: Point, polyline: Sequence[Point]) -> float:
    """Shortest distance from `point` to any segment of `polyline`."""
    if not polyline:
        return float("inf")
    if len(polyline) == 1:
        return haversine_km(point[0], point[1], polyline[0][0], polyline[0][1])
    return min(
        point_to_segment_km(point, a, b) for a, b in zip(polyline, polyline[1:])
    )


def bbox_of(points: Iterable[Point], pad_km: float = 0.0) -> tuple[float, float, float, float]:
    """Bounding box `(min_lon, min_lat, max_lon, max_lat)` around `points`."""
    pts = list(points)
    if not pts:
        raise ValueError("bbox_of() needs at least one point")
    lats = [p[0] for p in pts]
    lons = [p[1] for p in pts]
    min_lat, max_lat = min(lats), max(lats)
    min_lon, max_lon = min(lons), max(lons)
    if pad_km > 0:
        dlat = degrees(pad_km / EARTH_RADIUS_KM)
        mid_lat = radians((min_lat + max_lat) / 2)
        # cos() guards against a division by zero at the poles; irrelevant for
        # Vietnam but cheap to keep correct.
        dlon = degrees(pad_km / (EARTH_RADIUS_KM * max(cos(mid_lat), 1e-6)))
        min_lat, max_lat = min_lat - dlat, max_lat + dlat
        min_lon, max_lon = min_lon - dlon, max_lon + dlon
    return (min_lon, min_lat, max_lon, max_lat)


def bbox_contains(bbox: Sequence[float], lat: float, lon: float) -> bool:
    """Is `(lat, lon)` inside `(min_lon, min_lat, max_lon, max_lat)`?"""
    min_lon, min_lat, max_lon, max_lat = bbox
    return min_lat <= lat <= max_lat and min_lon <= lon <= max_lon


def places_within_corridor(
    polyline: Sequence[Point],
    places: Iterable[dict[str, Any]],
    corridor_km: float = 15.0,
    limit: int = 40,
) -> list[dict[str, Any]]:
    """Places lying within `corridor_km` of the route.

    Each returned place is a shallow copy carrying `distance_from_route_km` and
    `route_progress` (0..1, how far along the route it sits) so callers can
    order stops without re-deriving the geometry.
    """
    if not polyline:
        return []

    cumulative = _cumulative_lengths(polyline)
    total = cumulative[-1] or 1.0

    hits: list[dict[str, Any]] = []
    # Cheap rejection box first: the corridor plus a little slack.
    box = bbox_of(polyline, pad_km=corridor_km * 1.2)
    for place in places:
        lat, lon = place.get("lat"), place.get("lon")
        if lat is None or lon is None or not bbox_contains(box, lat, lon):
            continue
        dist, progress_km = _nearest_on_polyline((lat, lon), polyline, cumulative)
        if dist > corridor_km:
            continue
        hits.append({
            **place,
            "distance_from_route_km": round(dist, 2),
            "route_progress": round(progress_km / total, 4),
        })

    # Closest to the road first, then by popularity when the catalog supplies it.
    hits.sort(key=lambda p: (p["distance_from_route_km"], -float(p.get("popularity") or 0)))
    return hits[:limit]


def _cumulative_lengths(polyline: Sequence[Point]) -> list[float]:
    """Running distance along the polyline, one entry per vertex."""
    out = [0.0]
    for a, b in zip(polyline, polyline[1:]):
        out.append(out[-1] + haversine_km(a[0], a[1], b[0], b[1]))
    return out


def _nearest_on_polyline(
    point: Point, polyline: Sequence[Point], cumulative: Sequence[float]
) -> tuple[float, float]:
    """`(distance_km, distance_along_route_km)` of the closest point on the line."""
    if len(polyline) == 1:
        return haversine_km(point[0], point[1], polyline[0][0], polyline[0][1]), 0.0

    best_dist = float("inf")
    best_along = 0.0
    for i, (a, b) in enumerate(zip(polyline, polyline[1:])):
        d, t = project_on_segment(point, a, b)
        if d < best_dist:
            best_dist = d
            # Interpolate inside the winning segment; stopping at its start
            # would report a place at the very end of a route as only
            # part-way along it.
            best_along = cumulative[i] + t * (cumulative[i + 1] - cumulative[i])
    return best_dist, best_along


# --------------------------------------------------------------------- text

_DIACRITIC_EXTRA = str.maketrans({"đ": "d", "Đ": "D", "-": " ", "_": " "})


def normalize_text(value: str) -> str:
    """Fold a Vietnamese string to lowercase ASCII for diacritic-blind search.

    "Đà Lạt" -> "da lat", so a user typing "da lat" still finds it. `đ` has no
    canonical decomposition, hence the explicit translation table, which also
    flattens separators so a slug ("lam-dong") and a name ("Lâm Đồng") fold to
    the same string.
    """
    folded = value.translate(_DIACRITIC_EXTRA)
    decomposed = unicodedata.normalize("NFD", folded)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(stripped.lower().split())
