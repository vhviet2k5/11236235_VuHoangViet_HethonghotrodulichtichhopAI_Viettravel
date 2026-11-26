import { useEffect, useRef, useState } from "react";
import { Loader2, MapPin, Search, X } from "lucide-react";
import { fetchPlaceTags } from "../../lib/api";
import type { SearchHit } from "../../lib/placesDb";
import { KIND_LABEL, kindLabel } from "../map/markers";

const REGION_LABEL: Record<string, string> = {
  north: "Miền Bắc",
  central: "Miền Trung",
  south: "Miền Nam",
};

/** Filter chips backed by the catalog's own `kind` vocabulary, most
 *  trip-relevant first. Works fully offline - filtering happens against the
 *  in-memory catalog. */
const KIND_CHIPS = [
  "attraction",
  "beach",
  "nature",
  "park",
  "historic",
  "religious",
  "museum",
  "viewpoint",
  "theme_park",
  "waterfall",
  "cave",
  "mountain",
  "hot_spring",
  "artwork",
];

/** Admin tags change rarely; cache per session so reopening the sheet is
 *  instant and offline use silently falls back to the kind chips only. */
let adminTagsCache: string[] | null = null;

interface DestinationSearchProps {
  open: boolean;
  title: string;
  placeholder?: string;
  search: (query: string, limit?: number) => SearchHit[];
  /** Chip browsing: kind tags filter the offline catalog, admin tags resolve
   *  on the server. Optional - without it the chip row stays hidden. */
  browseTag?: (tag: string, query: string, limit?: number) => Promise<SearchHit[]>;
  onPick: (hit: SearchHit) => void;
  onClose: () => void;
}

/** Bottom sheet searching the offline catalog across provinces and places,
 *  with a tag-chip row to filter by what the place is (beach, park, food...). */
export function DestinationSearch({
  open,
  title,
  placeholder = "Tìm tỉnh, thành phố hoặc địa điểm...",
  search,
  browseTag,
  onPick,
  onClose,
}: DestinationSearchProps) {
  const [query, setQuery] = useState("");
  const [activeTag, setActiveTag] = useState<string | null>(null);
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [searching, setSearching] = useState(false);
  const [adminTags, setAdminTags] = useState<string[]>(adminTagsCache ?? []);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setQuery("");
      setActiveTag(null);
      // Timeout lets the sheet finish mounting before stealing focus, which
      // stops mobile keyboards from opening against a half-rendered panel.
      const id = setTimeout(() => inputRef.current?.focus(), 50);
      return () => clearTimeout(id);
    }
  }, [open]);

  // Admin tags are fetched once per session, the first time the sheet opens.
  useEffect(() => {
    if (!open || adminTagsCache) return;
    let cancelled = false;
    fetchPlaceTags()
      .then((tags) => {
        adminTagsCache = tags.map((t) => t.tag);
        if (!cancelled) setAdminTags(adminTagsCache);
      })
      .catch(() => {
        /* offline: kind chips still cover the core filtering */
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setSearching(true);
    const run = async () => {
      const q = query.trim();
      try {
        if (activeTag && browseTag) {
          setHits(await browseTag(activeTag, q, 30));
        } else {
          setHits(q ? search(q, 30) : []);
        }
      } finally {
        if (!cancelled) setSearching(false);
      }
    };
    void run();
    return () => {
      cancelled = true;
    };
  }, [open, query, activeTag, browseTag, search]);

  if (!open) return null;

  const browsing = activeTag !== null && browseTag !== undefined;

  return (
    <div className="absolute inset-0 z-[1000] flex flex-col bg-white">
      <header className="flex items-center gap-2 border-b border-blue-100 px-3 py-2">
        <Search className="size-4 shrink-0 text-gray-400" />
        <input
          ref={inputRef}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={browsing ? `Tìm trong ${chipLabel(activeTag)}...` : placeholder}
          aria-label={title}
          className="min-w-0 flex-1 bg-transparent py-1.5 text-base outline-none placeholder:text-gray-400"
        />
        <button
          type="button"
          onClick={onClose}
          aria-label="Đóng"
          className="rounded-lg p-1.5 text-gray-400 hover:bg-gray-100"
        >
          <X className="size-4" />
        </button>
      </header>

      {browseTag && (
        <div
          role="group"
          aria-label="Lọc theo loại địa điểm"
          className="flex gap-1.5 overflow-x-auto border-b border-blue-100 px-3 py-2"
        >
          <Chip
            label="Tất cả"
            active={activeTag === null}
            onClick={() => setActiveTag(null)}
          />
          {KIND_CHIPS.map((kind) => (
            <Chip
              key={kind}
              label={kindLabel(kind)}
              active={activeTag === kind}
              onClick={() => setActiveTag(kind)}
            />
          ))}
          {adminTags
            .filter((t) => !KIND_CHIPS.some((k) => kindLabel(k) === t))
            .map((tag) => (
              <Chip
                key={`tag:${tag}`}
                label={tag}
                active={activeTag === tag}
                onClick={() => setActiveTag(tag)}
              />
            ))}
        </div>
      )}

      <div className="flex-1 overflow-y-auto">
        {searching && hits.length === 0 && (
          <p className="flex items-center justify-center gap-2 px-4 py-6 text-xs text-gray-400">
            <Loader2 className="size-3.5 animate-spin" /> Đang tìm...
          </p>
        )}
        {!query.trim() && !activeTag && !searching && (
          <p className="px-4 py-6 text-center text-xs text-gray-400">
            Gõ không dấu cũng được - "da lat", "ha long", "sapa". Hoặc chạm một nhãn để lọc địa
            điểm theo loại.
          </p>
        )}
        {query.trim() && !browsing && hits.length === 0 && !searching && (
          <p className="px-4 py-6 text-center text-xs text-gray-400">
            Không tìm thấy "{query}".
          </p>
        )}
        {browsing && hits.length === 0 && !searching && (
          <p className="px-4 py-6 text-center text-xs text-gray-400">
            Không có địa điểm nào thuộc "{chipLabel(activeTag)}"{query.trim() ? ` với từ khóa "${query.trim()}"` : ""}.
          </p>
        )}
        <ul>
          {hits.map((hit) => (
            <li key={`${hit.kind}:${hit.id}`}>
              <button
                type="button"
                onClick={() => onPick(hit)}
                className="flex w-full items-start gap-3 border-b border-gray-50 px-4 py-3 text-left
                  transition-colors active:bg-surface"
              >
                <MapPin
                  className={`mt-0.5 size-4 shrink-0 ${
                    hit.kind === "province" ? "text-primary" : "text-gray-400"
                  }`}
                />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium text-gray-900">
                    {hit.name}
                  </span>
                  <span className="block truncate text-xs text-gray-400">
                    {hit.kind === "province"
                      ? `${REGION_LABEL[hit.province?.region ?? ""] ?? "Việt Nam"} · ${hit.subtitle}`
                      : `${kindLabel(hit.place?.kind ?? "")} · ${hit.subtitle}`}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function chipLabel(tag: string | null): string {
  if (!tag) return "Tất cả";
  return KIND_LABEL[tag] ?? tag;
}

function Chip({
  label,
  active,
  onClick,
}: {
  label: string;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={`shrink-0 whitespace-nowrap rounded-full border px-3 py-1 text-xs font-medium
        transition-colors ${
          active
            ? "border-primary bg-primary text-white"
            : "border-gray-200 bg-white text-gray-600 hover:border-primary-light hover:text-primary"
        }`}
    >
      {label}
    </button>
  );
}
