import { MapPinned } from "lucide-react";
import { TripMap, type TripMapPoint } from "../../map/TripMap";
import { kindLabel } from "../../map/markers";
import { formatDistance, formatDuration } from "../../../lib/routing";
import type { MapCardEvent } from "../../../lib/types";

/** Places (and optionally a route) the agent wants shown on a map. */
export function MapCardView({ event }: { event: MapCardEvent }) {
  const points: TripMapPoint[] = [];
  if (event.origin) {
    points.push({ ...toPoint(event.origin), role: "origin" });
  }
  points.push(...event.places.map(toPoint));
  if (event.destination) {
    points.push({ ...toPoint(event.destination), role: "destination" });
  }

  const hasRoute = event.route_geometry.length > 1;

  return (
    <div className="w-full rounded-2xl border border-blue-200 bg-white p-4">
      <h3 className="mb-2 flex items-center gap-1.5 text-sm font-semibold text-gray-900">
        <MapPinned className="size-4 text-primary" />
        {event.title || "Địa điểm"}
      </h3>

      <TripMap
        points={points}
        geometry={event.route_geometry}
        geometrySource={event.geometry_source}
        className="h-52 w-full overflow-hidden rounded-xl"
      />

      {event.places.length > 0 && (
        <ol className="mt-2.5 space-y-1">
          {event.places.map((place, i) => (
            <li key={place.id || `${place.name}-${i}`} className="flex items-start gap-2 text-xs">
              <span
                className="mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full
                  bg-primary text-[9px] font-bold text-white"
              >
                {i + 1}
              </span>
              <span className="min-w-0 flex-1">
                <span className="text-gray-800">{place.name}</span>
                <span className="text-gray-400">
                  {" · "}
                  {kindLabel(place.kind)}
                  {place.province ? ` · ${place.province}` : ""}
                  {place.distance_from_route_km != null
                    ? ` · cách tuyến ${place.distance_from_route_km.toFixed(1)} km`
                    : ""}
                </span>
              </span>
            </li>
          ))}
        </ol>
      )}

      {hasRoute && (
        <p className="mt-2.5 border-t border-blue-100 pt-2 text-xs text-gray-500">
          {formatDistance(event.total_distance_km)} · {formatDuration(event.total_duration_min)}
          {event.corridor_km !== null && ` · tìm trong bán kính ${event.corridor_km} km`}
          {event.geometry_source === "straight_line" && " · ước tính"}
        </p>
      )}
    </div>
  );
}

function toPoint(place: { name: string; lat: number; lon: number }): TripMapPoint {
  return { name: place.name, lat: place.lat, lon: place.lon };
}
