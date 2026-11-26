import { useEffect, useMemo, useState } from "react";
import { fetchPlacesMeta } from "../lib/api";
import type { PlaceMeta } from "../lib/types";

/**
 * Shared cache of admin-curated place metadata (images, tags, description).
 *
 * Module-level so the marker sheet and the destination picker hit one cache:
 * a place fetched once stays in memory for the session, and admin edits can
 * refresh it in place via setCachedPlaceMeta without a reload.
 */
const cache = new Map<string, PlaceMeta>();

export function setCachedPlaceMeta(placeId: string, meta: PlaceMeta): void {
  cache.set(placeId, meta);
}

export function cachedPlaceMeta(placeId: string): PlaceMeta | undefined {
  return cache.get(placeId);
}

/** Metadata for the given ids, fetched in one batched call per new set.
 *  Missing ids resolve to EMPTY_PLACE_META; failures (e.g. offline) leave
 *  the UI working with just the catalog data. */
export function usePlaceMeta(ids: string[]): Record<string, PlaceMeta> {
  const [fetched, setFetched] = useState<Record<string, PlaceMeta>>({});

  // Stable key: one fetch per unique id set, not per render.
  const key = [...new Set(ids)].sort().join(",");

  useEffect(() => {
    if (!key) return;
    const idList = key.split(",");
    const missing = idList.filter((id) => !cache.has(id));
    if (missing.length === 0) return;
    let cancelled = false;
    fetchPlacesMeta(missing)
      .then((meta) => {
        for (const [id, value] of Object.entries(meta)) {
          cache.set(id, value);
          // Keep image URLs warm so the sheet's <img> tags load instantly.
          for (const url of value.images) {
            const img = new Image();
            img.src = url;
          }
        }
        if (!cancelled) setFetched((prev) => ({ ...prev, ...meta }));
      })
      .catch(() => {
        /* offline or logged out: the sheet just shows no curated extras */
      });
    return () => {
      cancelled = true;
    };
  }, [key]);

  return useMemo(() => {
    const out: Record<string, PlaceMeta> = {};
    if (!key) return out;
    for (const id of key.split(",")) {
      const meta = cache.get(id);
      if (meta) out[id] = meta;
    }
    // `fetched` in the deps makes admin edits (setCachedPlaceMeta + state
    // bump in the same session) re-render here too.
    return { ...out, ...fetched };
  }, [key, fetched]);
}
