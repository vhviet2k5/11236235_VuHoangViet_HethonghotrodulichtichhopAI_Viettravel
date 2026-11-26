import { Polyline } from "react-leaflet";
import type { GeometrySource, LatLon } from "../../lib/types";

interface RouteLineProps {
  geometry: LatLon[];
  source?: GeometrySource;
}

/** The drawn route. A straight-line fallback is dashed and muted so an
 *  offline estimate never reads as a real road. */
export function RouteLine({ geometry, source = "osrm" }: RouteLineProps) {
  if (geometry.length < 2) return null;
  const estimated = source === "straight_line";
  return (
    <>
      {/* Casing underneath makes the line readable over busy tiles. */}
      <Polyline positions={geometry} pathOptions={{ color: "#ffffff", weight: 8, opacity: 0.9 }} />
      <Polyline
        positions={geometry}
        pathOptions={{
          color: estimated ? "#94a3b8" : "#1d4ed8",
          weight: 4,
          opacity: 0.95,
          dashArray: estimated ? "8 8" : undefined,
        }}
      />
    </>
  );
}
