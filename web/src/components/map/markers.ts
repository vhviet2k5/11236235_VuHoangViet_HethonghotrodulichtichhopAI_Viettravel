/** Leaflet marker icons.
 *
 * Leaflet's bundled default icon resolves its PNGs by relative URL, which
 * breaks under a bundler. Rather than re-point those paths we draw every
 * marker as a `divIcon`, which also lets selection state be a class swap.
 */

import L from "leaflet";

export type MarkerRole = "origin" | "destination" | "selected" | "candidate";

const BASE =
  "flex items-center justify-center rounded-full border-2 border-white " +
  "font-semibold text-white shadow-md transition-transform";

const ROLE_CLASS: Record<MarkerRole, string> = {
  origin: `${BASE} size-7 bg-emerald-600 text-[11px]`,
  destination: `${BASE} size-7 bg-rose-600 text-[11px]`,
  selected: `${BASE} size-6 bg-primary text-[10px]`,
  // Muted and smaller: these are suggestions, not part of the plan yet.
  candidate: `${BASE} size-4 bg-slate-400/80 text-[0px]`,
};

const ROLE_SIZE: Record<MarkerRole, number> = {
  origin: 28,
  destination: 28,
  selected: 24,
  candidate: 16,
};

/** Cached because Leaflet re-creates markers on every render pass. */
const cache = new Map<string, L.DivIcon>();

export function placeIcon(role: MarkerRole, label = "", title = ""): L.DivIcon {
  const key = `${role}:${label}:${title}`;
  const hit = cache.get(key);
  if (hit) return hit;

  const size = ROLE_SIZE[role];
  // `title` doubles as a hover tooltip and the only way to tell the unnamed
  // circular pins apart (they carry no text).
  const titleAttr = title ? ` title="${escapeHtml(title)}"` : "";
  const icon = L.divIcon({
    className: "", // suppress Leaflet's own styling
    html: `<div class="${ROLE_CLASS[role]}"${titleAttr}>${escapeHtml(label)}</div>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
    popupAnchor: [0, -size / 2],
  });
  cache.set(key, icon);
  return icon;
}

/** Large, pointed pin used while an admin confirms a newly entered address.
 * Unlike the circular route markers, its bottom tip indicates the exact map
 * coordinate and is therefore easier to position by dragging. */
export function locationPinIcon(title = "Vị trí đã chọn"): L.DivIcon {
  const key = `location-pin:${title}`;
  const hit = cache.get(key);
  if (hit) return hit;
  const icon = L.divIcon({
    className: "",
    html: `<div title="${escapeHtml(title)}" style="width:38px;height:46px;filter:drop-shadow(0 3px 3px rgba(15,23,42,.35));">
      <svg viewBox="0 0 24 30" width="38" height="46" aria-hidden="true">
        <path d="M12 1C5.9 1 1 5.9 1 12c0 8.2 11 17 11 17s11-8.8 11-17C23 5.9 18.1 1 12 1Z" fill="#2455d6" stroke="#fff" stroke-width="1.7"/>
        <circle cx="12" cy="12" r="4.2" fill="#fff"/>
        <circle cx="12" cy="12" r="2" fill="#2455d6"/>
      </svg>
    </div>`,
    iconSize: [38, 46],
    iconAnchor: [19, 46],
    popupAnchor: [0, -44],
  });
  cache.set(key, icon);
  return icon;
}

function escapeHtml(value: string): string {
  return value.replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] ?? c
  );
}

/** Vietnamese labels for the catalog's `kind` vocabulary. */
export const KIND_LABEL: Record<string, string> = {
  attraction: "Điểm tham quan",
  viewpoint: "Ngắm cảnh",
  beach: "Bãi biển",
  museum: "Bảo tàng",
  historic: "Di tích",
  nature: "Thiên nhiên",
  waterfall: "Thác nước",
  mountain: "Núi",
  cave: "Hang động",
  hot_spring: "Suối nước nóng",
  park: "Công viên",
  religious: "Đền chùa",
  theme_park: "Khu vui chơi",
  artwork: "Nghệ thuật",
  restaurant: "Nhà hàng",
  cafe: "Quán cà phê",
  hotel: "Khách sạn",
  homestay: "Homestay",
};

export function kindLabel(kind: string): string {
  return KIND_LABEL[kind] ?? kind;
}
