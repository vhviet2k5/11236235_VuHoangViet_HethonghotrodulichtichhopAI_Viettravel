import { useCallback, useEffect, useMemo, useState } from "react";
import {
  allPlaces,
  allProvinces,
  ensureCatalog,
  rankSearch,
  type CatalogProgress,
  type SearchHit,
} from "../lib/placesDb";
import type { Place, Province } from "../lib/types";
import { fetchCustomPlaces } from "../lib/api";

interface OfflinePlacesState {
  places: Place[];
  provinces: Province[];
  progress: CatalogProgress;
  error: string | null;
}

const INITIAL_PROGRESS: CatalogProgress = { phase: "idle", loaded: 0, total: 0 };

/** Loads the offline catalog into memory once, downloading it if needed.
 *
 * The whole search index is a few thousand rows, so keeping it in memory makes
 * search instant and lets corridor selection run without touching IndexedDB
 * per keystroke.
 */
export function useOfflinePlaces() {
  const [state, setState] = useState<OfflinePlacesState>({
    places: [],
    provinces: [],
    progress: INITIAL_PROGRESS,
    error: null,
  });

  const load = useCallback(async () => {
    try {
      await ensureCatalog((progress) => setState((s) => ({ ...s, progress })));
      const [generated, provinces, custom] = await Promise.all([
        allPlaces(),
        allProvinces(),
        fetchCustomPlaces().catch(() => []),
      ]);
      const customIds = new Set(custom.map((place) => place.id));
      const places = [...custom, ...generated.filter((place) => !customIds.has(place.id))];
      setState((s) => ({ ...s, places, provinces, error: null }));
    } catch (err) {
      setState((s) => ({
        ...s,
        progress: { phase: "error", loaded: 0, total: 0 },
        error: err instanceof Error ? err.message : "Không tải được dữ liệu địa điểm.",
      }));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const search = useCallback(
    (query: string, limit = 20): SearchHit[] =>
      rankSearch(query, state.places, state.provinces, limit),
    [state.places, state.provinces]
  );

  const provinceById = useMemo(
    () => new Map(state.provinces.map((p) => [p.id, p])),
    [state.provinces]
  );

  return {
    places: state.places,
    provinces: state.provinces,
    provinceById,
    progress: state.progress,
    error: state.error,
    ready: state.places.length > 0,
    search,
    reload: load,
  };
}
