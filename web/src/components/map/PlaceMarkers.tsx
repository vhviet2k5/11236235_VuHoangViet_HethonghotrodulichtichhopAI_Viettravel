import { useMemo, useState } from "react";
import { Marker, Popup, useMapEvents } from "react-leaflet";
import type { Place } from "../../lib/types";
import { placeIcon, type MarkerRole } from "./markers";

/** Hard cap on rendered pins. Leaflet slows to a crawl well before the
 *  catalog's few thousand places, and a wall of pins is unreadable anyway. */
const MAX_MARKERS = 200;

export interface MarkerPlace extends Place {
  distance_from_route_km?: number;
}

interface PlaceMarkersProps<T extends MarkerPlace> {
  places: T[];
  selectedIds: Set<string>;
  /** Tapping a pin opens the detail bottom sheet; adding/removing a stop
   *  happens there (or in the stop list), not on the raw pin. */
  onSelect: (place: T) => void;
  /** Order shown on selected pins, keyed by place id. */
  orderById?: Map<string, number>;
}

/** Corridor places, filtered to the viewport so the map stays responsive.
 *  Generic so callers keep whatever extra fields they carry (route distance,
 *  progress) through the select callback. */
export function PlaceMarkers<T extends MarkerPlace>({
  places,
  selectedIds,
  onSelect,
  orderById,
}: PlaceMarkersProps<T>) {
  const [viewport, setViewport] = useState(0);
  const map = useMapEvents({
    moveend: () => setViewport((v) => v + 1),
    zoomend: () => setViewport((v) => v + 1),
  });

  const visible = useMemo(() => {
    const bounds = map.getBounds();
    const inView = places.filter(
      (p) => selectedIds.has(p.id) || bounds.contains([p.lat, p.lon])
    );
    // Selected stops always survive the cap: they are the user's own choices.
    const selected = inView.filter((p) => selectedIds.has(p.id));
    const rest = inView
      .filter((p) => !selectedIds.has(p.id))
      .sort((a, b) => b.popularity - a.popularity)
      .slice(0, Math.max(0, MAX_MARKERS - selected.length));
    return [...selected, ...rest];
    // `viewport` is the dependency that actually matters here: it ticks on
    // every pan/zoom and forces the bounds to be re-read.
  }, [places, selectedIds, map, viewport]);

  return (
    <>
      {visible.map((place) => {
        const isSelected = selectedIds.has(place.id);
        const role: MarkerRole = isSelected ? "selected" : "candidate";
        const label = isSelected ? String((orderById?.get(place.id) ?? 0) + 1) : "";
        return (
          <Marker
            key={place.id}
            position={[place.lat, place.lon]}
            icon={placeIcon(role, label, place.name)}
            eventHandlers={{ click: () => onSelect(place) }}
            zIndexOffset={isSelected ? 500 : 0}
            alt={place.name}
          />
        );
      })}
    </>
  );
}

interface EndpointMarkerProps {
  role: "origin" | "destination";
  lat: number;
  lon: number;
  name: string;
}

export function EndpointMarker({ role, lat, lon, name }: EndpointMarkerProps) {
  return (
    <Marker
      position={[lat, lon]}
      icon={placeIcon(role, role === "origin" ? "A" : "B")}
      zIndexOffset={1000}
    >
      <Popup>
        <p className="text-xs font-semibold text-gray-900">{name}</p>
        <p className="text-xs text-gray-500">
          {role === "origin" ? "Điểm xuất phát" : "Điểm đến"}
        </p>
      </Popup>
    </Marker>
  );
}
