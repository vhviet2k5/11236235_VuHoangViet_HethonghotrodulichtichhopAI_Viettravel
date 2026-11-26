import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, MapPin, Maximize2, Navigation, X } from "lucide-react";
import { Badge, Button } from "../ui";
import { kindLabel } from "./markers";
import { usePlaceMeta } from "../../hooks/usePlaceMeta";

/** Everything the sheet needs to identify a pin. Catalog places qualify
 *  directly; callers can add `province` / `distance_from_route_km`. */
export interface PlaceDetailPlace {
  id: string;
  name: string;
  kind: string;
  address?: string;
  province?: string;
  distance_from_route_km?: number | null;
}

interface PlaceDetailSheetProps {
  place: PlaceDetailPlace | null;
  onClose: () => void;
  /** Primary action under the metadata (the planner wires "add to route").
   *  `selected` restyles it as a remove action. */
  action?: { label: string; onClick: () => void; selected?: boolean };
}

/** Bottom sheet shown when a map pin is tapped: curated photo gallery plus
 *  metadata (kind, province, tags, description) and the primary action. */
export function PlaceDetailSheet({ place, onClose, action }: PlaceDetailSheetProps) {
  const metaById = usePlaceMeta(place ? [place.id] : []);
  const meta = place ? metaById[place.id] : undefined;
  const [fullscreenIndex, setFullscreenIndex] = useState<number | null>(null);

  useEffect(() => {
    if (!place) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (fullscreenIndex !== null) setFullscreenIndex(null);
        else onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [place, onClose, fullscreenIndex]);

  useEffect(() => setFullscreenIndex(null), [place?.id]);

  if (!place) return null;

  const images = meta?.images ?? [];
  const tags = meta?.tags ?? [];
  const description = meta?.description?.trim() ?? "";

  return (
    <div className="absolute inset-0 z-[1000] flex flex-col justify-end">
      <button
        type="button"
        aria-label="Đóng"
        onClick={onClose}
        className="absolute inset-0 cursor-default bg-slate-900/40"
      />
      <section
        role="dialog"
        aria-label={`Thông tin ${place.name}`}
        className="animate-[sheet-up_0.22s_ease-out] relative flex max-h-[90%] flex-col
          overflow-hidden rounded-t-2xl bg-white shadow-2xl"
      >
        <Gallery images={images} name={place.name} onOpen={setFullscreenIndex} />

        <div className="flex items-start gap-3 px-4 pt-3">
          <div className="min-w-0 flex-1">
            <h2 className="truncate text-base font-bold text-gray-900">{place.name}</h2>
            <p className="mt-0.5 flex items-center gap-1 text-xs text-gray-500">
              <MapPin className="size-3 shrink-0 text-primary" />
              {kindLabel(place.kind)}
              {place.province ? ` · ${place.province}` : ""}
            </p>
            {place.address && (
              <p className="mt-1 text-xs leading-relaxed text-gray-500">{place.address}</p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng"
            className="rounded-full p-1.5 text-gray-400 hover:bg-gray-100"
          >
            <X className="size-4" />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-2">
          {tags.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {tags.map((tag) => (
                <Badge key={tag}>{tag}</Badge>
              ))}
            </div>
          )}

          {description && (
            <p className="mt-2.5 whitespace-pre-line text-sm leading-relaxed text-gray-700">
              {description}
            </p>
          )}

          {place.distance_from_route_km != null && (
            <p className="mt-2.5 flex items-center gap-1.5 text-xs text-gray-500">
              <Navigation className="size-3 shrink-0 text-gray-400" />
              Cách tuyến đường {place.distance_from_route_km.toFixed(1)} km
            </p>
          )}

          {images.length === 0 && !description && tags.length === 0 && (
            <p className="mt-2 text-xs text-gray-400">
              Chưa có thông tin chi tiết cho địa điểm này.
            </p>
          )}
        </div>

        {action && (
          <div className="border-t border-blue-100 bg-white px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2.5">
            <Button
              fullWidth
              variant={action.selected ? "secondary" : "primary"}
              onClick={action.onClick}
            >
              {action.label}
            </Button>
          </div>
        )}
      </section>
      {fullscreenIndex !== null && images[fullscreenIndex] && (
        <div className="fixed inset-0 z-[2000] flex items-center justify-center bg-black/95" role="dialog" aria-label={`Xem ảnh ${place.name} toàn màn hình`}>
          <button type="button" onClick={() => setFullscreenIndex(null)} aria-label="Đóng ảnh toàn màn hình" className="absolute right-4 top-4 z-10 rounded-full bg-white/15 p-2 text-white hover:bg-white/25">
            <X className="size-6" />
          </button>
          {images.length > 1 && (
            <button type="button" onClick={() => setFullscreenIndex((fullscreenIndex - 1 + images.length) % images.length)} aria-label="Ảnh trước" className="absolute left-3 rounded-full bg-white/15 p-2 text-white hover:bg-white/25">
              <ChevronLeft className="size-7" />
            </button>
          )}
          <img src={images[fullscreenIndex]} alt={`${place.name} - ảnh ${fullscreenIndex + 1}`} className="max-h-screen max-w-full object-contain p-3 sm:p-8" />
          {images.length > 1 && (
            <button type="button" onClick={() => setFullscreenIndex((fullscreenIndex + 1) % images.length)} aria-label="Ảnh tiếp theo" className="absolute right-3 rounded-full bg-white/15 p-2 text-white hover:bg-white/25">
              <ChevronRight className="size-7" />
            </button>
          )}
          <span className="absolute bottom-4 rounded-full bg-white/15 px-3 py-1 text-xs text-white">{fullscreenIndex + 1}/{images.length}</span>
        </div>
      )}
    </div>
  );
}

function Gallery({ images, name, onOpen }: { images: string[]; name: string; onOpen: (index: number) => void }) {
  const [failed, setFailed] = useState<Set<number>>(new Set());

  useEffect(() => setFailed(new Set()), [images]);

  const alive = images.filter((_, i) => !failed.has(i));
  if (alive.length === 0) {
    return (
      <div
        className="flex h-36 items-center justify-center gap-2 bg-gradient-to-br
          from-primary-light/40 via-surface to-primary-light/25 text-primary-dark"
      >
        <MapPin className="size-6 opacity-60" />
        <span className="text-sm font-medium opacity-70">{name}</span>
      </div>
    );
  }

  return (
    <div className="relative">
      {/* Horizontal snap scroll: one swipe per photo, no carousel library. */}
      <div className="flex h-64 snap-x snap-mandatory overflow-x-auto sm:h-72">
        {images.map((src, i) =>
          failed.has(i) ? null : (
            <button key={src + i} type="button" onClick={() => onOpen(i)} aria-label={`Xem ảnh ${i + 1} toàn màn hình`} className="relative h-full w-full min-w-full snap-center">
              <img
                src={src}
                alt={`${name} - ảnh ${i + 1}`}
                loading="lazy"
                draggable={false}
                onError={() => setFailed((prev) => new Set(prev).add(i))}
                className="h-full w-full object-cover"
              />
              <span className="absolute right-2 top-2 rounded-full bg-slate-900/60 p-1.5 text-white"><Maximize2 className="size-3.5" /></span>
            </button>
          )
        )}
      </div>
      {alive.length > 1 && (
        <span className="absolute bottom-2 right-2 rounded-full bg-slate-900/60 px-2 py-0.5
          text-[10px] font-medium text-white">
          {alive.length} ảnh
        </span>
      )}
    </div>
  );
}
