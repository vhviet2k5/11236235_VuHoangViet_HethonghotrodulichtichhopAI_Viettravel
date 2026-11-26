import { ChevronDown, ChevronUp, GripVertical, Plus, Search, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { normalizeText, type CorridorPlace } from "../../lib/geo";
import type { RouteStopRef } from "../../lib/types";
import { kindLabel } from "../map/markers";

interface StopListProps {
  selected: RouteStopRef[];
  candidates: CorridorPlace[];
  provinceNameById: Map<string, string>;
  onAdd: (place: CorridorPlace) => void;
  onRemove: (id: string) => void;
  onMove: (id: string, direction: -1 | 1) => void;
  optimizeOrder: boolean;
}

/** Step 4: the stops the user picked, plus what else is near the road.
 *
 * Reordering is buttons rather than drag-and-drop: this is a one-handed mobile
 * surface and HTML5 drag does not work on touch without a dependency.
 */
export function StopList({
  selected,
  candidates,
  provinceNameById,
  onAdd,
  onRemove,
  onMove,
  optimizeOrder,
}: StopListProps) {
  const [limit, setLimit] = useState(40);
  const [query, setQuery] = useState("");
  const selectedIds = new Set(selected.map((s) => s.id));
  const unselected = candidates.filter((c) => !selectedIds.has(c.id));
  const filtered = useMemo(() => {
    const needle = normalizeText(query.trim());
    if (!needle) return unselected;
    return unselected.filter((place) =>
      normalizeText(
        `${place.name} ${kindLabel(place.kind)} ${provinceNameById.get(place.province_id) ?? place.province_id}`
      ).includes(needle)
    );
  }, [unselected, query, provinceNameById]);

  useEffect(() => setLimit(40), [query]);

  return (
    <div className="space-y-4 p-4">
      <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-400">
          Điểm dừng đã chọn ({selected.length})
        </h3>
        {selected.length === 0 ? (
          <p className="rounded-lg bg-surface px-3 py-2.5 text-xs text-gray-500">
            Chạm vào các chấm xám trên bản đồ để thêm điểm dừng dọc đường.
          </p>
        ) : (
          <ul className="space-y-1.5">
            {selected.map((stop, i) => (
              <li
                key={stop.id}
                className="flex items-center gap-2 rounded-xl border border-blue-100 bg-white px-2.5 py-2"
              >
                <span
                  className="flex size-6 shrink-0 items-center justify-center rounded-full
                    bg-primary text-[10px] font-semibold text-white"
                >
                  {i + 1}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm text-gray-900">{stop.name}</span>
                  {stop.province && (
                    <span className="block truncate text-xs text-gray-400">{stop.province}</span>
                  )}
                </span>
                {!optimizeOrder && (
                  <span className="flex shrink-0 flex-col">
                    <button
                      type="button"
                      aria-label={`Đưa ${stop.name} lên trên`}
                      disabled={i === 0}
                      onClick={() => onMove(stop.id, -1)}
                      className="text-gray-300 hover:text-primary disabled:opacity-30"
                    >
                      <ChevronUp className="size-4" />
                    </button>
                    <button
                      type="button"
                      aria-label={`Đưa ${stop.name} xuống dưới`}
                      disabled={i === selected.length - 1}
                      onClick={() => onMove(stop.id, 1)}
                      className="text-gray-300 hover:text-primary disabled:opacity-30"
                    >
                      <ChevronDown className="size-4" />
                    </button>
                  </span>
                )}
                {optimizeOrder && (
                  <span title="Thứ tự do tính năng tối ưu quyết định" className="shrink-0">
                    <GripVertical className="size-4 text-gray-200" aria-hidden />
                  </span>
                )}
                <button
                  type="button"
                  aria-label={`Bỏ ${stop.name}`}
                  onClick={() => onRemove(stop.id)}
                  className="shrink-0 rounded-lg p-1 text-gray-400 hover:bg-red-50 hover:text-red-600"
                >
                  <X className="size-4" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-400">
          Gợi ý dọc đường ({query.trim() ? `${filtered.length}/${unselected.length}` : unselected.length})
        </h3>
        <label className="mb-3 flex items-center gap-2 rounded-xl border border-blue-100 bg-white px-3 py-2 focus-within:border-primary">
          <Search className="size-4 shrink-0 text-gray-400" />
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Tìm địa điểm để thêm..."
            aria-label="Tìm địa điểm dọc đường"
            className="min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-gray-400"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery("")}
              aria-label="Xóa nội dung tìm kiếm"
              className="rounded-full p-1 text-gray-400 hover:bg-gray-100"
            >
              <X className="size-3.5" />
            </button>
          )}
        </label>
        {unselected.length === 0 ? (
          <p className="text-xs text-gray-400">
            Không có địa điểm nào trong bán kính đã chọn. Thử tăng bán kính.
          </p>
        ) : filtered.length === 0 ? (
          <p className="rounded-lg bg-surface px-3 py-3 text-center text-xs text-gray-500">
            Không tìm thấy địa điểm “{query.trim()}” trong phạm vi tuyến đường.
          </p>
        ) : (
          <ul className="space-y-1">
            {filtered.slice(0, limit).map((place) => (
              <li key={place.id}>
                <button
                  type="button"
                  onClick={() => onAdd(place)}
                  className="flex w-full items-center gap-2 rounded-xl px-2.5 py-2 text-left
                    transition-colors hover:bg-surface active:bg-surface"
                >
                  <Plus className="size-4 shrink-0 text-primary" />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm text-gray-800">{place.name}</span>
                    <span className="block truncate text-xs text-gray-400">
                      {kindLabel(place.kind)}
                      {provinceNameById.get(place.province_id) && ` · ${provinceNameById.get(place.province_id)}`}
                      {place.distance_from_route_km != null && ` · cách tuyến ${place.distance_from_route_km.toFixed(1)} km`}
                    </span>
                  </span>
                </button>
              </li>
            ))}
            {filtered.length > limit && (
              <li>
                <button
                  type="button"
                  onClick={() => setLimit((l) => l + 40)}
                  className="w-full rounded-xl px-2.5 py-2 text-center text-xs font-medium
                    text-primary transition-colors hover:bg-surface"
                >
                  Hiển thị thêm ({filtered.length - limit} gợi ý còn lại)
                </button>
              </li>
            )}
          </ul>
        )}
      </section>
    </div>
  );
}
