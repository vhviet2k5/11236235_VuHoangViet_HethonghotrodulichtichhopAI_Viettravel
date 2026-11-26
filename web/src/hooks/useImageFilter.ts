import { useEffect, useState } from "react";
import { fetchPlaceSettings, fetchPlacesWithImages } from "../lib/api";

export interface ImageFilterState {
  /** The admin's "only use destinations that have an image" toggle. */
  enabled: boolean;
  /** Ids that can show at least one photo. Null while loading - and never
   *  paired with enabled=true, so callers can treat "enabled" as "ids ready". */
  ids: Set<string> | null;
}

/**
 * Shared, session-long cache of the admin image policy, fetched once no
 * matter how many pages ask for it (planner map, destination picker, admin
 * toggle). Admin edits call invalidateImageFilter + refreshImageFilter so the
 * planner picks up the change without a reload.
 */
let cache: ImageFilterState | null = null;
let inflight: Promise<ImageFilterState> | null = null;

async function load(): Promise<ImageFilterState> {
  const settings = await fetchPlaceSettings();
  if (!settings.require_images) return { enabled: false, ids: null };
  // A failed id list keeps the filter off rather than blanking the map.
  const ids = await fetchPlacesWithImages().catch(() => null);
  if (ids === null) return { enabled: false, ids: null };
  return { enabled: true, ids };
}

function startLoad(): Promise<ImageFilterState> {
  if (!inflight) {
    inflight = load()
      .then((state) => {
        cache = state;
        return state;
      })
      .catch(() => {
        cache = { enabled: false, ids: null };
        return cache;
      })
      .finally(() => {
        inflight = null;
      });
  }
  return inflight;
}

/** Drop the cached policy - call after an admin changes the toggle. */
export function invalidateImageFilter(): void {
  cache = null;
  inflight = null;
}

/** Re-fetch the policy right now (e.g. the admin page after saving). */
export function refreshImageFilter(): Promise<ImageFilterState> {
  invalidateImageFilter();
  return startLoad();
}

export function useImageFilter(): ImageFilterState {
  const [state, setState] = useState<ImageFilterState>(
    cache ?? { enabled: false, ids: null }
  );

  useEffect(() => {
    if (cache) {
      // The cache may have been refreshed by another page since this
      // component first rendered.
      setState(cache);
      return;
    }
    let cancelled = false;
    void startLoad().then((next) => {
      if (!cancelled) setState(next);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  return state;
}
