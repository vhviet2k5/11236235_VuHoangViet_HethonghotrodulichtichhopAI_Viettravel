/** Road routing for the map planner.
 *
 * Goes through the API so OSRM access, caching and the agent all share one
 * code path. When the server cannot be reached the route degrades to straight
 * lines computed locally, which is what keeps /planner usable offline; callers
 * must surface `geometry_source === "straight_line"` to the user.
 */

import { authHeader, API_URL } from "./api";
import { haversineKm } from "./geo";
import type { LatLon, RouteResult } from "./types";

export interface RoutePoint {
  name: string;
  lat: number;
  lon: number;
}

/** Average road speed for locally estimated legs. Matches the Python side. */
const FALLBACK_SPEED_KMH = 40;

/** OSRM's public /trip service refuses long tours; mirror the API's own cap. */
export const MAX_ROUTE_STOPS = 25;

export async function fetchRoute(
  stops: RoutePoint[],
  optimize = false,
  signal?: AbortSignal
): Promise<RouteResult> {
  if (stops.length < 2) return straightLineRoute(stops);

  try {
    const resp = await fetch(`${API_URL}/api/route`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: await authHeader() },
      body: JSON.stringify({ stops, optimize }),
      signal,
    });
    if (!resp.ok) throw new Error(`API ${resp.status}`);
    return (await resp.json()) as RouteResult;
  } catch (err) {
    // An aborted request is a newer selection superseding this one, not a
    // failure to route: let the caller drop it rather than drawing a fake line.
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    return straightLineRoute(stops);
  }
}

/** Crow-flies estimate in the given order. Used when the API is unreachable. */
export function straightLineRoute(stops: RoutePoint[]): RouteResult {
  const legs = [];
  let total = 0;
  for (let i = 0; i < stops.length - 1; i += 1) {
    const a = stops[i];
    const b = stops[i + 1];
    const km = haversineKm(a.lat, a.lon, b.lat, b.lon);
    total += km;
    legs.push({
      from_stop: a.name,
      to_stop: b.name,
      distance_km: Math.round(km * 10) / 10,
      duration_min: Math.round((km / FALLBACK_SPEED_KMH) * 60),
    });
  }
  return {
    stops: stops.map((s, i) => ({ name: s.name, lat: s.lat, lon: s.lon, arrival_order: i })),
    legs,
    total_distance_km: Math.round(total * 10) / 10,
    total_duration_min: legs.reduce((sum, l) => sum + l.duration_min, 0),
    order_optimized: false,
    geometry: stops.map((s) => [s.lat, s.lon] as LatLon),
    geometry_source: "straight_line",
  };
}

export function formatDuration(minutes: number | null | undefined): string {
  if (!minutes) return "-";
  const h = Math.floor(minutes / 60);
  const m = Math.round(minutes % 60);
  return h ? `${h} giờ ${m ? `${m} phút` : ""}`.trim() : `${m} phút`;
}

export function formatDistance(km: number | null | undefined): string {
  if (km === null || km === undefined) return "-";
  return km < 10 ? `${km.toFixed(1)} km` : `${Math.round(km)} km`;
}
