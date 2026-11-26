import { useEffect, type ReactNode } from "react";
import { MapContainer, TileLayer, useMap, useMapEvents } from "react-leaflet";
import type { LatLngBoundsExpression, LatLngExpression } from "leaflet";
import type { Bounds } from "../../lib/geo";

/** Centre of Vietnam, used before the user has picked anything. */
export const VIETNAM_CENTER: LatLngExpression = [16.0, 107.5];
export const VIETNAM_ZOOM = 5;

/** OpenStreetMap's standard raster tiles: no API key, no billing.
 *  The attribution is required by the tile usage policy - do not remove it. */
const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';

interface FitBoundsProps {
  bounds: Bounds | null;
  /** Bump this to re-fit even when the bounds object is structurally equal. */
  trigger?: unknown;
}

/** Pan/zoom the map to cover `bounds`, once per change. */
export function FitBounds({ bounds, trigger }: FitBoundsProps) {
  const map = useMap();
  useEffect(() => {
    if (!bounds) return;
    const box: LatLngBoundsExpression = [
      [bounds.minLat, bounds.minLon],
      [bounds.maxLat, bounds.maxLon],
    ];
    map.fitBounds(box, { padding: [32, 32], maxZoom: 14 });
    // `trigger` lets callers force a refit after a selection change.
  }, [map, bounds?.minLat, bounds?.minLon, bounds?.maxLat, bounds?.maxLon, trigger]);
  return null;
}

/** Click on empty map to drop a pin. */
export function MapClickHandler({
  onPick,
}: {
  onPick: (lat: number, lon: number) => void;
}) {
  useMapEvents({
    click: (e) => onPick(e.latlng.lat, e.latlng.lng),
  });
  return null;
}

interface MapViewProps {
  children?: ReactNode;
  center?: LatLngExpression;
  zoom?: number;
  className?: string;
  /** Disable interaction for the small read-only maps inside cards. */
  static?: boolean;
  /** Offline trip maps show saved geometry without requesting network tiles. */
  showTiles?: boolean;
}

export function MapView({
  children,
  center = VIETNAM_CENTER,
  zoom = VIETNAM_ZOOM,
  className = "h-full w-full",
  static: isStatic = false,
  showTiles = true,
}: MapViewProps) {
  return (
    <MapContainer
      center={center}
      zoom={zoom}
      className={className}
      scrollWheelZoom={!isStatic}
      dragging={!isStatic}
      doubleClickZoom={!isStatic}
      zoomControl={!isStatic}
      attributionControl
    >
      {showTiles && <TileLayer url={TILE_URL} attribution={ATTRIBUTION} maxZoom={19} />}
      {children}
    </MapContainer>
  );
}
