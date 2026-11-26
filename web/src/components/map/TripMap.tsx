import { Marker, Popup } from "react-leaflet";
import { boundsOf } from "../../lib/geo";
import type { GeometrySource, LatLon } from "../../lib/types";
import { FitBounds, MapView } from "./MapView";
import { RouteLine } from "./RouteLine";
import { placeIcon } from "./markers";

export interface TripMapPoint {
  name: string;
  lat: number;
  lon: number;
  role?: "origin" | "destination" | "selected";
}

interface TripMapProps {
  points: TripMapPoint[];
  geometry?: LatLon[];
  geometrySource?: GeometrySource;
  className?: string;
  offline?: boolean;
}

/** Small read-only map, reused by chat cards and the trip itinerary tab.
 *  Returns null when there is nothing to show, so callers can render it
 *  unconditionally. */
export function TripMap({
  points,
  geometry = [],
  geometrySource = "osrm",
  className = "h-48 w-full overflow-hidden rounded-xl",
  offline = false,
}: TripMapProps) {
  if (points.length === 0 && geometry.length === 0) return null;

  const all: LatLon[] = [
    ...points.map((p) => [p.lat, p.lon] as LatLon),
    ...geometry,
  ];
  const bounds = boundsOf(all, 2);

  return (
    <div className={`${className} ${offline ? "bg-slate-100" : ""}`}>
      <MapView static showTiles={!offline}>
        <RouteLine geometry={geometry} source={geometrySource} />
        {points.map((p, i) => (
          <Marker
            key={`${p.name}-${i}`}
            position={[p.lat, p.lon]}
            icon={placeIcon(p.role ?? "selected", p.role ? "" : String(i + 1))}
          >
            <Popup>
              <p className="text-xs font-semibold text-gray-900">{p.name}</p>
            </Popup>
          </Marker>
        ))}
        <FitBounds bounds={bounds} />
      </MapView>
    </div>
  );
}
