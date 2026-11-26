import { useCallback, useState } from "react";

export type GeoStatus = "idle" | "locating" | "granted" | "denied" | "unavailable";

export interface GeoState {
  status: GeoStatus;
  lat: number | null;
  lon: number | null;
  accuracyM: number | null;
  error: string | null;
}

const INITIAL: GeoState = {
  status: "idle",
  lat: null,
  lon: null,
  accuracyM: null,
  error: null,
};

/** Browser GPS, requested only when the user asks for it.
 *
 * Never auto-fires on mount: a permission prompt the user did not initiate is
 * the fastest way to get permanently denied.
 */
export function useGeolocation() {
  const [state, setState] = useState<GeoState>(INITIAL);

  const request = useCallback(() => {
    if (!("geolocation" in navigator)) {
      setState({
        ...INITIAL,
        status: "unavailable",
        error: "Trình duyệt không hỗ trợ định vị.",
      });
      return;
    }

    setState((s) => ({ ...s, status: "locating", error: null }));
    navigator.geolocation.getCurrentPosition(
      (position) => {
        setState({
          status: "granted",
          lat: position.coords.latitude,
          lon: position.coords.longitude,
          accuracyM: position.coords.accuracy,
          error: null,
        });
      },
      (error) => {
        setState({
          ...INITIAL,
          status: error.code === error.PERMISSION_DENIED ? "denied" : "unavailable",
          error:
            error.code === error.PERMISSION_DENIED
              ? "Bạn đã từ chối quyền truy cập vị trí."
              : "Không lấy được vị trí hiện tại.",
        });
      },
      // A cached fix up to a minute old is plenty for trip planning and much
      // faster than forcing a fresh GPS lock.
      { enableHighAccuracy: false, timeout: 15000, maximumAge: 60000 }
    );
  }, []);

  const reset = useCallback(() => setState(INITIAL), []);

  return { ...state, request, reset };
}
