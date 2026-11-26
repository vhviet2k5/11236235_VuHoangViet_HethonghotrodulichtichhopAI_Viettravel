import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ArrowRight, Flag, MapPin, RefreshCw } from "lucide-react";
import { AppBar } from "../components/layout/AppBar";
import { BottomNav } from "../components/layout/BottomNav";
import {
  FitBounds,
  MapClickHandler,
  MapView,
  VIETNAM_CENTER,
  VIETNAM_ZOOM,
} from "../components/map/MapView";
import { PlaceDetailSheet } from "../components/map/PlaceDetailSheet";
import { EndpointMarker, PlaceMarkers } from "../components/map/PlaceMarkers";
import { RouteLine } from "../components/map/RouteLine";
import { CorridorSlider } from "../components/planner/CorridorSlider";
import { DestinationSearch } from "../components/planner/DestinationSearch";
import { OriginPrompt } from "../components/planner/OriginPrompt";
import { PlannerSummary } from "../components/planner/PlannerSummary";
import { StopList } from "../components/planner/StopList";
import { Button, Modal, Spinner } from "../components/ui";
import { useGeolocation } from "../hooks/useGeolocation";
import { useImageFilter } from "../hooks/useImageFilter";
import { useOfflinePlaces } from "../hooks/useOfflinePlaces";
import {
  OfflineQueuedError,
  apiCreateTrip,
  fetchPlacesByTag,
  fetchRoutePlan,
  saveRoutePlan,
} from "../lib/api";
import { boundsOf, haversineKm, normalizeText, placesWithinCorridor, type CorridorPlace } from "../lib/geo";
import type { SearchHit } from "../lib/placesDb";
import { KIND_LABEL } from "../components/map/markers";
import type { Place } from "../lib/types";
import { MAX_ROUTE_STOPS, fetchRoute, type RoutePoint } from "../lib/routing";
import type { GeometrySource, LatLon, RouteStopRef } from "../lib/types";

const DRAFT_KEY = "vt_route_plan_draft";
/** Rapid marker taps would otherwise fire one routing request each. */
const ROUTE_DEBOUNCE_MS = 400;

type SheetTarget = "origin" | "destination" | null;

/** Notices: errors stay until the next action; success/info self-dismiss. */
interface Notice {
  text: string;
  tone: "info" | "error" | "success";
}

interface Endpoint {
  id: string;
  name: string;
  lat: number;
  lon: number;
}

interface DraftState {
  origin: Endpoint | null;
  destination: Endpoint | null;
  stops: RouteStopRef[];
  corridorKm: number;
  optimizeOrder: boolean;
}

const EMPTY_DRAFT: DraftState = {
  origin: null,
  destination: null,
  stops: [],
  corridorKm: 15,
  optimizeOrder: false,
};

function readDraft(): DraftState {
  try {
    const raw = localStorage.getItem(DRAFT_KEY);
    return raw ? { ...EMPTY_DRAFT, ...(JSON.parse(raw) as DraftState) } : EMPTY_DRAFT;
  } catch {
    return EMPTY_DRAFT;
  }
}

function toEndpoint(ref: RouteStopRef | null): Endpoint | null {
  return ref ? { id: ref.id, name: ref.name, lat: ref.lat, lon: ref.lon } : null;
}

function hitToEndpoint(hit: SearchHit): Endpoint {
  return { id: hit.id, name: hit.name, lat: hit.lat, lon: hit.lon };
}

/** Manual trip planner: pick an origin and a destination, see the road drawn
 *  between them with catalog places along the corridor, and toggle stops on
 *  and off to reshape the route. */
export function PlannerPage() {
  const { tripId } = useParams<{ tripId?: string }>();
  const navigate = useNavigate();
  const geo = useGeolocation();
  const catalog = useOfflinePlaces();
  const imageFilter = useImageFilter();

  // Admin toggle "only use destinations that have an image": drops imageless
  // places from the map candidates, the picker search and the kind chips.
  // Province hits stay - they are area anchors, not destinations themselves.
  const allowPlace = useCallback(
    (id: string) =>
      !imageFilter.enabled || (imageFilter.ids !== null && imageFilter.ids.has(id)),
    [imageFilter]
  );

  // Opening a specific trip must not inherit an unrelated draft from the Map
  // tab; the saved plan is fetched below.
  const [draft, setDraft] = useState<DraftState>(() => (tripId ? EMPTY_DRAFT : readDraft()));
  const [sheet, setSheet] = useState<SheetTarget>(null);
  const [detail, setDetail] = useState<CorridorPlace | null>(null);
  const [pinMode, setPinMode] = useState(false);
  const [geometry, setGeometry] = useState<LatLon[]>([]);
  const [geometrySource, setGeometrySource] = useState<GeometrySource>("osrm");
  const [distanceKm, setDistanceKm] = useState<number | null>(null);
  const [durationMin, setDurationMin] = useState<number | null>(null);
  const [routing, setRouting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [confirmReset, setConfirmReset] = useState(false);

  const noticeTimerRef = useRef<number | null>(null);
  const showNotice = useCallback((text: string, tone: Notice["tone"] = "info") => {
    setNotice({ text, tone });
    if (noticeTimerRef.current !== null) window.clearTimeout(noticeTimerRef.current);
    if (tone !== "error") {
      noticeTimerRef.current = window.setTimeout(() => setNotice(null), 3500);
    }
  }, []);
  useEffect(
    () => () => {
      if (noticeTimerRef.current !== null) window.clearTimeout(noticeTimerRef.current);
    },
    []
  );

  const { origin, destination, stops, corridorKm, optimizeOrder } = draft;
  const patch = useCallback(
    (next: Partial<DraftState>) => setDraft((d) => ({ ...d, ...next })),
    []
  );

  // ------------------------------------------------------------ persistence

  // Load an existing saved plan when opened for a trip; otherwise the draft
  // from localStorage is already in state.
  useEffect(() => {
    if (!tripId) return;
    let cancelled = false;
    void fetchRoutePlan(tripId)
      .then((plan) => {
        if (cancelled || !plan) return;
        setDraft({
          origin: toEndpoint(plan.origin),
          destination: toEndpoint(plan.destination),
          stops: plan.stops,
          corridorKm: plan.corridor_km,
          optimizeOrder: plan.optimize_order,
        });
      })
      .catch(() => {
        // No saved plan, or offline: fall through to whatever the draft holds.
      });
    return () => {
      cancelled = true;
    };
  }, [tripId]);

  useEffect(() => {
    if (tripId) return; // saved plans persist server-side, not as a draft
    try {
      localStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
    } catch {
      /* storage full or unavailable */
    }
  }, [draft, tripId]);

  // ----------------------------------------------------------------- routing

  const routePoints = useMemo<RoutePoint[]>(() => {
    const points: RoutePoint[] = [];
    if (origin) points.push({ name: origin.name, lat: origin.lat, lon: origin.lon });
    points.push(...stops.map((s) => ({ name: s.name, lat: s.lat, lon: s.lon })));
    if (destination) {
      points.push({ name: destination.name, lat: destination.lat, lon: destination.lon });
    }
    return points;
  }, [origin, destination, stops]);

  // Re-drive the route whenever the selection changes, debounced so a burst of
  // marker taps issues one request.
  const abortRef = useRef<AbortController | null>(null);
  useEffect(() => {
    if (routePoints.length < 2) {
      setGeometry([]);
      setDistanceKm(null);
      setDurationMin(null);
      return;
    }

    const timer = setTimeout(() => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setRouting(true);

      void fetchRoute(routePoints, optimizeOrder, controller.signal)
        .then((result) => {
          setGeometry(result.geometry);
          setGeometrySource(result.geometry_source);
          setDistanceKm(result.total_distance_km);
          setDurationMin(result.total_duration_min);
          // With optimisation on, OSRM decides the visiting order; mirror it
          // back into the list so the numbers on the map match the sidebar.
          if (optimizeOrder && result.order_optimized) {
            setDraft((d) => {
              const next = reorderStops(d.stops, result.stops);
              // Same reference means nothing moved; returning `d` unchanged
              // avoids a render (and a re-route) on every recalculation.
              return next === d.stops ? d : { ...d, stops: next };
            });
          }
        })
        .catch((err) => {
          if (!(err instanceof DOMException && err.name === "AbortError")) {
            showNotice("Không tính được lộ trình. Hãy kiểm tra mạng hoặc thay đổi các điểm dừng.", "error");
          }
        })
        .finally(() => setRouting(false));
    }, ROUTE_DEBOUNCE_MS);

    return () => clearTimeout(timer);
  }, [routePoints, optimizeOrder]);

  // --------------------------------------------------------------- corridor

  const candidates = useMemo<CorridorPlace[]>(() => {
    if (geometry.length < 2 || !catalog.ready) return [];
    // Filter before the corridor scan so imaged places just past the cap of
    // 120 still make the cut.
    return placesWithinCorridor(
      geometry,
      imageFilter.enabled ? catalog.places.filter((p) => allowPlace(p.id)) : catalog.places,
      corridorKm,
      120
    );
  }, [geometry, catalog.places, catalog.ready, corridorKm, imageFilter.enabled, allowPlace]);

  /** Provinces represented by the chosen endpoints and by points along the
   *  routed road. Province bounding boxes are intentionally used here: the
   *  goal is discovery, so including an adjacent province is preferable to
   *  hiding a useful stop near an administrative border. */
  const routeProvinceIds = useMemo(() => {
    const ids = new Set<string>();
    const provinceIds = new Set(catalog.provinces.map((province) => province.id));
    if (origin && provinceIds.has(origin.id)) ids.add(origin.id);
    if (destination && provinceIds.has(destination.id)) ids.add(destination.id);

    const points: LatLon[] = geometry.length > 0
      ? geometry
      : [origin, destination]
          .filter((point): point is Endpoint => point !== null)
          .map((point): LatLon => [point.lat, point.lon]);
    const step = Math.max(1, Math.floor(points.length / 150));
    for (let index = 0; index < points.length; index += step) {
      const [lat, lon] = points[index];
      for (const province of catalog.provinces) {
        const bbox = province.bbox;
        if (bbox && lon >= bbox[0] && lat >= bbox[1] && lon <= bbox[2] && lat <= bbox[3]) {
          ids.add(province.id);
        }
      }
    }
    return ids;
  }, [catalog.provinces, geometry, origin, destination]);

  /** Search/list candidates are broader than map markers: include every
   *  catalog place in the destination and traversed provinces, while keeping
   *  the map itself limited to the visual corridor. */
  const stopCandidates = useMemo<CorridorPlace[]>(() => {
    const merged = new Map(candidates.map((place) => [place.id, place]));
    const routePoints: LatLon[] = geometry.length > 0
      ? geometry
      : [origin, destination]
          .filter((point): point is Endpoint => point !== null)
          .map((point): LatLon => [point.lat, point.lon]);
    const step = Math.max(1, Math.floor(routePoints.length / 150));
    const sampled = routePoints.filter((_, index) => index % step === 0);
    if (routePoints.length > 0 && sampled[sampled.length - 1] !== routePoints[routePoints.length - 1]) {
      sampled.push(routePoints[routePoints.length - 1]);
    }

    for (const place of catalog.places) {
      if (merged.has(place.id) || !routeProvinceIds.has(place.province_id) || !allowPlace(place.id)) continue;
      let nearestKm = Infinity;
      let nearestIndex = 0;
      sampled.forEach(([lat, lon], index) => {
        const km = haversineKm(place.lat, place.lon, lat, lon);
        if (km < nearestKm) {
          nearestKm = km;
          nearestIndex = index;
        }
      });
      merged.set(place.id, {
        ...place,
        distance_from_route_km: Number.isFinite(nearestKm) ? Math.round(nearestKm * 100) / 100 : 0,
        route_progress: sampled.length > 1 ? nearestIndex / (sampled.length - 1) : 1,
      });
    }
    return [...merged.values()].sort(
      (a, b) => a.distance_from_route_km - b.distance_from_route_km || b.popularity - a.popularity
    );
  }, [candidates, catalog.places, routeProvinceIds, allowPlace, geometry, origin, destination]);

  const selectedIds = useMemo(() => new Set(stops.map((s) => s.id)), [stops]);
  const orderById = useMemo(
    () => new Map(stops.map((s, i) => [s.id, i])),
    [stops]
  );

  /** Stops in the order they are met along the road, so a place added last
   *  does not land at the end of a route it sits in the middle of. */
  const insertInRouteOrder = useCallback(
    (place: CorridorPlace): RouteStopRef[] => {
      const progressById = new Map(stopCandidates.map((c) => [c.id, c.route_progress]));
      const next: RouteStopRef[] = [
        ...stops,
        {
          id: place.id,
          name: place.name,
          lat: place.lat,
          lon: place.lon,
          kind: place.kind,
          province: catalog.provinceById.get(place.province_id)?.name ?? "",
          order: 0,
        },
      ];
      next.sort((a, b) => (progressById.get(a.id) ?? 1) - (progressById.get(b.id) ?? 1));
      return next.map((s, i) => ({ ...s, order: i }));
    },
    [stops, stopCandidates, catalog.provinceById]
  );

  const toggleStop = useCallback(
    (place: CorridorPlace) => {
      if (selectedIds.has(place.id)) {
        patch({ stops: stops.filter((s) => s.id !== place.id).map((s, i) => ({ ...s, order: i })) });
        return;
      }
      if (stops.length + 2 >= MAX_ROUTE_STOPS) {
        showNotice(`Tối đa ${MAX_ROUTE_STOPS - 2} điểm dừng cho một tuyến.`, "error");
        return;
      }
      patch({ stops: insertInRouteOrder(place) });
    },
    [selectedIds, stops, patch, insertInRouteOrder]
  );

  const moveStop = useCallback(
    (id: string, direction: -1 | 1) => {
      const index = stops.findIndex((s) => s.id === id);
      const target = index + direction;
      if (index < 0 || target < 0 || target >= stops.length) return;
      const next = [...stops];
      [next[index], next[target]] = [next[target], next[index]];
      patch({ stops: next.map((s, i) => ({ ...s, order: i })) });
    },
    [stops, patch]
  );

  // ----------------------------------------------------------------- picking

  const handlePick = useCallback(
    (hit: SearchHit) => {
      const endpoint = hitToEndpoint(hit);
      patch(sheet === "origin" ? { origin: endpoint } : { destination: endpoint });
      setSheet(null);
    },
    [sheet, patch]
  );

  /** Tag browsing for the destination sheet: catalog kinds are filtered from
   *  the in-memory catalog (works offline); admin tags resolve on the server
   *  (already image-filtered there when the policy is on). */
  const browseTag = useCallback(
    async (tag: string, query: string, limit = 30): Promise<SearchHit[]> => {
      const toHit = (place: Place): SearchHit => ({
        kind: "place",
        id: place.id,
        name: place.name,
        subtitle: catalog.provinceById.get(place.province_id)?.name ?? place.province_id,
        lat: place.lat,
        lon: place.lon,
        place,
        score: place.popularity / 10,
      });

      if (KIND_LABEL[tag] !== undefined) {
        const needle = normalizeText(query);
        return catalog.places
          .filter(
            (p) =>
              p.kind === tag &&
              allowPlace(p.id) &&
              (!needle || normalizeText(p.name).includes(needle))
          )
          .sort((a, b) => b.popularity - a.popularity)
          .slice(0, limit)
          .map(toHit);
      }
      try {
        return (await fetchPlacesByTag(tag, query, limit)).map(toHit);
      } catch {
        return [];
      }
    },
    [catalog, allowPlace]
  );

  /** Same search as the catalog's, minus imageless places when the admin's
   *  image-only policy is on. */
  const searchForSheet = useCallback(
    (query: string, limit?: number) =>
      catalog
        .search(query, limit)
        .filter((hit) => hit.kind === "province" || allowPlace(hit.id)),
    [catalog, allowPlace]
  );

  const handleMapClick = useCallback(
    (lat: number, lon: number) => {
      if (!pinMode) return;
      const pin: Endpoint = {
        id: `pin:${lat.toFixed(5)},${lon.toFixed(5)}`,
        name: origin ? "Điểm đến đã chọn" : "Vị trí đã chọn",
        lat,
        lon,
      };
      patch(origin ? { destination: pin } : { origin: pin });
      setPinMode(false);
    },
    [pinMode, origin, patch]
  );

  // GPS only fills the origin when the user actually asked for it; a fix that
  // lands late must never silently replace a place picked by search or pin.
  const gpsWantedRef = useRef(false);
  const requestGps = useCallback(() => {
    gpsWantedRef.current = true;
    geo.request();
  }, [geo.request]);

  useEffect(() => {
    if (!gpsWantedRef.current) return;
    if (geo.status === "granted" && geo.lat !== null && geo.lon !== null) {
      patch({
        origin: { id: "gps", name: "Vị trí của bạn", lat: geo.lat, lon: geo.lon },
      });
    }
  }, [geo.status, geo.lat, geo.lon, patch]);

  // ------------------------------------------------------------------ saving

  const handleSave = useCallback(async () => {
    setSaving(true);
    setNotice(null);
    try {
      // A draft built from the Map tab has no trip behind it yet; create one
      // named after the destination rather than making the user go and do it.
      let targetId = tripId;
      if (!targetId) {
        const trip = await apiCreateTrip({
          title: destination ? `Chuyến đi ${destination.name}` : "Chuyến đi mới",
          destination: destination?.name ?? null,
          status: "planning",
        });
        targetId = trip.id;
      }

      await saveRoutePlan(targetId, {
        name: "",
        origin: origin ? { ...origin, kind: "attraction", province: "", order: 0 } : null,
        destination: destination
          ? { ...destination, kind: "attraction", province: "", order: 0 }
          : null,
        stops,
        geometry,
        geometry_source: geometrySource,
        corridor_km: corridorKm,
        total_distance_km: distanceKm,
        total_duration_min: durationMin,
        optimize_order: optimizeOrder,
      });

      if (targetId !== tripId) {
        // Re-open on the trip's own URL so later saves update it in place, and
        // clear the draft now that it lives server-side.
        try {
          localStorage.removeItem(DRAFT_KEY);
        } catch {
          /* storage unavailable */
        }
        navigate(`/planner/${targetId}`, { replace: true });
      }
      showNotice("Đã lưu lộ trình.", "success");
    } catch (err) {
      showNotice(
        err instanceof OfflineQueuedError
          ? "Mất mạng - đã lưu tạm trên máy, sẽ đồng bộ khi có mạng lại."
          : "Không lưu được lộ trình. Hãy thử lại.",
        err instanceof OfflineQueuedError ? "success" : "error"
      );
    } finally {
      setSaving(false);
    }
  }, [
    tripId, navigate, origin, destination, stops, geometry, geometrySource,
    corridorKm, distanceKm, durationMin, optimizeOrder, showNotice,
  ]);

  const handleAskAgent = useCallback(() => {
    const names = stops.map((s) => s.name);
    const seedMessage = origin && destination
      ? `Tôi đã tự vẽ một lộ trình trên bản đồ: đi từ ${origin.name} đến ${destination.name}` +
        (names.length ? `, dừng ở ${names.join(", ")}` : "") +
        `. Tổng khoảng ${distanceKm ?? "?"} km. Hãy xem lộ trình của tôi và lập kế hoạch theo ngày giúp tôi.`
      : "Tôi muốn lập kế hoạch từ lộ trình tôi vẽ trên bản đồ.";
    navigate(tripId ? `/chat/${tripId}` : "/chat", { state: { seedMessage } });
  }, [origin, destination, stops, distanceKm, tripId, navigate]);

  // ------------------------------------------------------------------ render

  const mapBounds = useMemo(() => {
    const points: LatLon[] = [...geometry];
    if (origin) points.push([origin.lat, origin.lon]);
    if (destination) points.push([destination.lat, destination.lon]);
    return boundsOf(points, 5);
  }, [geometry, origin, destination]);

  const step = !origin ? "origin" : !destination ? "destination" : "stops";

  if (catalog.progress.phase === "error") {
    return (
      <div className="flex h-full flex-col">
        <AppBar />
        <main className="flex flex-1 flex-col items-center justify-center gap-3 px-6 text-center">
          <p className="text-sm text-gray-600">{catalog.error}</p>
          <Button onClick={() => void catalog.reload()} icon={<RefreshCw className="size-4" />}>
            Thử lại
          </Button>
        </main>
        <BottomNav />
      </div>
    );
  }

  if (!catalog.ready) {
    const { loaded, total, phase } = catalog.progress;
    const pct = total ? Math.round((loaded / total) * 100) : 0;
    return (
      <div className="flex h-full flex-col">
        <AppBar />
        <main className="flex flex-1 flex-col items-center justify-center gap-3 px-8 text-center">
          <Spinner />
          <p className="text-sm text-gray-600">
            {phase === "checking" ? "Đang kiểm tra dữ liệu địa điểm..." : "Đang tải bản đồ địa điểm..."}
          </p>
          {total > 0 && (
            <>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface">
                <div className="h-full bg-primary transition-all" style={{ width: `${pct}%` }} />
              </div>
              <p className="text-xs text-gray-400">
                {loaded.toLocaleString("vi-VN")} / {total.toLocaleString("vi-VN")} địa điểm
              </p>
            </>
          )}
          <p className="text-xs text-gray-400">Chỉ tải một lần, sau đó dùng được offline.</p>
        </main>
        <BottomNav />
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <AppBar />

      <div className="relative h-[46%] shrink-0">
        <MapView center={VIETNAM_CENTER} zoom={VIETNAM_ZOOM}>
          <RouteLine geometry={geometry} source={geometrySource} />
          <PlaceMarkers
            places={candidates}
            selectedIds={selectedIds}
            onSelect={setDetail}
            orderById={orderById}
          />
          {origin && (
            <EndpointMarker role="origin" lat={origin.lat} lon={origin.lon} name={origin.name} />
          )}
          {destination && (
            <EndpointMarker
              role="destination"
              lat={destination.lat}
              lon={destination.lon}
              name={destination.name}
            />
          )}
          <FitBounds bounds={mapBounds} />
          <MapClickHandler onPick={handleMapClick} />
        </MapView>

        {pinMode && (
          <p
            className="pointer-events-none absolute inset-x-3 top-3 z-[500] rounded-lg bg-primary/95
              px-3 py-2 text-center text-xs font-medium text-white shadow"
          >
            Chạm lên bản đồ để chọn vị trí
          </p>
        )}
      </div>

      <main className="relative flex-1 overflow-y-auto">
        {step === "origin" && (
          <OriginPrompt
            geo={geo}
            onUseGps={requestGps}
            onSearch={() => setSheet("origin")}
            onDropPin={() => setPinMode((p) => !p)}
            pinMode={pinMode}
          />
        )}

        {step === "destination" && (
          <div className="space-y-3 p-4">
            <div className="flex items-center gap-2 rounded-xl bg-surface px-3 py-2.5">
              <MapPin className="size-4 shrink-0 text-emerald-600" />
              <span className="min-w-0 flex-1 truncate text-sm text-gray-800">{origin?.name}</span>
              <button
                type="button"
                onClick={() => patch({ origin: null })}
                className="shrink-0 text-xs font-medium text-primary"
              >
                Đổi
              </button>
            </div>
            <h2 className="text-sm font-semibold text-primary-dark">Bạn muốn đi đâu?</h2>
            <Button
              fullWidth
              size="lg"
              onClick={() => setSheet("destination")}
              icon={<Flag className="size-4" />}
            >
              Chọn điểm đến
            </Button>
            <Button
              fullWidth
              variant="secondary"
              onClick={() => setPinMode((p) => !p)}
              icon={<MapPin className="size-4" />}
            >
              {pinMode ? "Chạm lên bản đồ..." : "Chọn trên bản đồ"}
            </Button>
          </div>
        )}

        {step === "stops" && (
          <>
            <div className="flex items-center gap-2 border-b border-blue-100 px-4 py-2.5 text-sm">
              <span className="min-w-0 flex-1 truncate text-gray-800">{origin?.name}</span>
              <ArrowRight className="size-3.5 shrink-0 text-gray-400" />
              <span className="min-w-0 flex-1 truncate text-right text-gray-800">
                {destination?.name}
              </span>
              <button
                type="button"
                onClick={() => setConfirmReset(true)}
                className="shrink-0 text-xs font-medium text-primary"
              >
                Đặt lại
              </button>
            </div>
            <CorridorSlider
              value={corridorKm}
              onChange={(km) => patch({ corridorKm: km })}
              disabled={geometry.length < 2}
            />
            <StopList
              selected={stops}
              candidates={stopCandidates}
              provinceNameById={new Map(catalog.provinces.map((province) => [province.id, province.name]))}
              onAdd={toggleStop}
              onRemove={(id) =>
                patch({ stops: stops.filter((s) => s.id !== id).map((s, i) => ({ ...s, order: i })) })
              }
              onMove={moveStop}
              optimizeOrder={optimizeOrder}
            />
          </>
        )}

      </main>

      {/* Sibling of <main> so the sheet covers the map too: the app shell in
          App.tsx is the positioned ancestor. */}
      <DestinationSearch
        open={sheet !== null}
        title={sheet === "origin" ? "Tìm điểm xuất phát" : "Tìm điểm đến"}
        search={searchForSheet}
        browseTag={browseTag}
        onPick={handlePick}
        onClose={() => setSheet(null)}
      />

      <PlaceDetailSheet
        place={
          detail
            ? {
                ...detail,
                province: catalog.provinceById.get(detail.province_id)?.name,
              }
            : null
        }
        onClose={() => setDetail(null)}
        action={
          detail
            ? {
                label: selectedIds.has(detail.id) ? "Bỏ khỏi lộ trình" : "Thêm vào lộ trình",
                selected: selectedIds.has(detail.id),
                // Toggling from the sheet keeps it open so the button flips in
                // place and the user can undo a miscall immediately.
                onClick: () => toggleStop(detail),
              }
            : undefined
        }
      />

      <Modal open={confirmReset} title="Đặt lại lộ trình?" onClose={() => setConfirmReset(false)}>
        <p className="text-sm text-gray-600">
          Xóa điểm đi, điểm đến và {stops.length} điểm dừng đang chọn? Lộ trình đã lưu trên chuyến đi
          không bị ảnh hưởng cho đến khi bạn lưu lại.
        </p>
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setConfirmReset(false)}>
            Hủy
          </Button>
          <Button
            variant="danger"
            onClick={() => {
              setDraft({ ...EMPTY_DRAFT, corridorKm, optimizeOrder });
              setConfirmReset(false);
            }}
          >
            Đặt lại
          </Button>
        </div>
      </Modal>

      {notice && (
        <p
          role={notice.tone === "error" ? "alert" : "status"}
          className={`px-4 py-2 text-center text-xs font-medium ${
            notice.tone === "error"
              ? "bg-red-50 text-red-700"
              : notice.tone === "success"
                ? "bg-green-50 text-green-700"
                : "bg-surface text-primary-dark"
          }`}
        >
          {notice.text}
        </p>
      )}

      {step === "stops" && (
        <PlannerSummary
          distanceKm={distanceKm}
          durationMin={durationMin}
          stopCount={stops.length}
          geometrySource={geometrySource}
          routing={routing}
          optimizeOrder={optimizeOrder}
          onToggleOptimize={() => patch({ optimizeOrder: !optimizeOrder })}
          onSave={() => void handleSave()}
          onAskAgent={handleAskAgent}
          saving={saving}
          saveLabel={tripId ? "Lưu" : "Lưu vào chuyến đi"}
        />
      )}

      <BottomNav />
    </div>
  );
}

/** Re-sort the stop list to match the order OSRM returned, matching stops by
 *  position (duplicate place names made name matching mis-rank). */
function reorderStops(
  current: RouteStopRef[],
  routed: { name: string; lat: number | null; lon: number | null; arrival_order: number }[]
): RouteStopRef[] {
  const remaining = new Map(current.map((s) => [s.id, s]));
  const rankById = new Map<string, number>();
  for (const routedStop of [...routed].sort((a, b) => a.arrival_order - b.arrival_order)) {
    if (routedStop.lat === null || routedStop.lon === null) continue;
    let bestId: string | null = null;
    let bestDist = Infinity;
    for (const stop of remaining.values()) {
      const dist = (stop.lat - routedStop.lat) ** 2 + (stop.lon - routedStop.lon) ** 2;
      if (dist < bestDist) {
        bestDist = dist;
        bestId = stop.id;
      }
    }
    if (bestId !== null) {
      rankById.set(bestId, routedStop.arrival_order);
      remaining.delete(bestId);
    }
  }
  const next = [...current].sort(
    (a, b) => (rankById.get(a.id) ?? Number.MAX_SAFE_INTEGER) - (rankById.get(b.id) ?? Number.MAX_SAFE_INTEGER)
  );
  const unchanged = next.every((s, i) => s.id === current[i]?.id);
  // Returning the same array keeps the routing effect from looping.
  return unchanged ? current : next.map((s, i) => ({ ...s, order: i }));
}
