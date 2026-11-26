/** Geodesic helpers for the map planner.
 *
 * Mirrors src/viettravel/places/geo.py so corridor selection behaves the same
 * whether it runs in the browser (offline) or on the server. Keep both in sync.
 */

import type { LatLon, Place } from "./types";

export const EARTH_RADIUS_KM = 6371;

const toRad = (deg: number) => (deg * Math.PI) / 180;
const toDeg = (rad: number) => (rad * 180) / Math.PI;

/** Great-circle distance between two WGS84 points, in kilometres. */
export function haversineKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return EARTH_RADIUS_KM * 2 * Math.asin(Math.sqrt(h));
}

/** Distance to a segment plus the clamped projection parameter along it. */
export function projectOnSegment(
  point: LatLon,
  start: LatLon,
  end: LatLon
): { km: number; t: number } {
  // Equirectangular projection around the point's latitude: over the segment
  // lengths OSRM emits, the error is far below what a proximity filter cares
  // about, and it avoids a geodesic solve per vertex.
  const kx = EARTH_RADIUS_KM * Math.cos(toRad(point[0]));
  const ky = EARTH_RADIUS_KM;

  const px = toRad(point[1]) * kx;
  const py = toRad(point[0]) * ky;
  const ax = toRad(start[1]) * kx;
  const ay = toRad(start[0]) * ky;
  const bx = toRad(end[1]) * kx;
  const by = toRad(end[0]) * ky;

  const dx = bx - ax;
  const dy = by - ay;
  const lenSq = dx * dx + dy * dy;
  if (lenSq === 0) return { km: Math.hypot(px - ax, py - ay), t: 0 };

  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lenSq));
  return { km: Math.hypot(px - (ax + t * dx), py - (ay + t * dy)), t };
}

export interface Bounds {
  minLat: number;
  minLon: number;
  maxLat: number;
  maxLon: number;
}

export function boundsOf(points: LatLon[], padKm = 0): Bounds | null {
  if (points.length === 0) return null;
  let minLat = Infinity;
  let minLon = Infinity;
  let maxLat = -Infinity;
  let maxLon = -Infinity;
  for (const [lat, lon] of points) {
    minLat = Math.min(minLat, lat);
    maxLat = Math.max(maxLat, lat);
    minLon = Math.min(minLon, lon);
    maxLon = Math.max(maxLon, lon);
  }
  if (padKm > 0) {
    const dLat = toDeg(padKm / EARTH_RADIUS_KM);
    const midLat = toRad((minLat + maxLat) / 2);
    const dLon = toDeg(padKm / (EARTH_RADIUS_KM * Math.max(Math.cos(midLat), 1e-6)));
    minLat -= dLat;
    maxLat += dLat;
    minLon -= dLon;
    maxLon += dLon;
  }
  return { minLat, minLon, maxLat, maxLon };
}

export function boundsContain(b: Bounds, lat: number, lon: number): boolean {
  return lat >= b.minLat && lat <= b.maxLat && lon >= b.minLon && lon <= b.maxLon;
}

export interface CorridorPlace extends Place {
  distance_from_route_km: number;
  route_progress: number;
}

/** Places lying within `corridorKm` of the drawn route.
 *
 * Results carry how far off the road they are and how far along it they sit,
 * so the planner can list them in the order the traveller meets them.
 */
export function placesWithinCorridor(
  polyline: LatLon[],
  places: Place[],
  corridorKm = 15,
  limit = 60
): CorridorPlace[] {
  if (polyline.length === 0) return [];

  const cumulative = cumulativeLengths(polyline);
  const total = cumulative[cumulative.length - 1] || 1;
  // Cheap rejection box before the per-segment scan.
  const box = boundsOf(polyline, corridorKm * 1.2)!;

  const hits: CorridorPlace[] = [];
  for (const place of places) {
    if (!boundsContain(box, place.lat, place.lon)) continue;
    const { km, along } = nearestOnPolyline([place.lat, place.lon], polyline, cumulative);
    if (km > corridorKm) continue;
    hits.push({
      ...place,
      distance_from_route_km: Math.round(km * 100) / 100,
      route_progress: Math.round((along / total) * 10000) / 10000,
    });
  }

  hits.sort(
    (a, b) => a.distance_from_route_km - b.distance_from_route_km || b.popularity - a.popularity
  );
  return hits.slice(0, limit);
}

function cumulativeLengths(polyline: LatLon[]): number[] {
  const out = [0];
  for (let i = 0; i < polyline.length - 1; i += 1) {
    out.push(
      out[i] + haversineKm(polyline[i][0], polyline[i][1], polyline[i + 1][0], polyline[i + 1][1])
    );
  }
  return out;
}

function nearestOnPolyline(
  point: LatLon,
  polyline: LatLon[],
  cumulative: number[]
): { km: number; along: number } {
  if (polyline.length === 1) {
    return { km: haversineKm(point[0], point[1], polyline[0][0], polyline[0][1]), along: 0 };
  }
  let bestKm = Infinity;
  let bestAlong = 0;
  for (let i = 0; i < polyline.length - 1; i += 1) {
    const { km, t } = projectOnSegment(point, polyline[i], polyline[i + 1]);
    if (km < bestKm) {
      bestKm = km;
      // Interpolate inside the winning segment: stopping at its start would
      // report a place at the very end of a route as only part-way along it.
      bestAlong = cumulative[i] + t * (cumulative[i + 1] - cumulative[i]);
    }
  }
  return { km: bestKm, along: bestAlong };
}

/** Fold a Vietnamese string to lowercase ASCII, matching normalize_text(). */
export function normalizeText(value: string): string {
  return value
    .replace(/[đĐ]/g, (c) => (c === "đ" ? "d" : "D"))
    .replace(/[-_]/g, " ")
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .join(" ");
}
