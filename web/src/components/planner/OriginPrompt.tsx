import { Crosshair, MapPin, Search } from "lucide-react";
import { Button } from "../ui";
import type { GeoState } from "../../hooks/useGeolocation";

interface OriginPromptProps {
  geo: GeoState;
  onUseGps: () => void;
  onSearch: () => void;
  onDropPin: () => void;
  pinMode: boolean;
}

/** Step 1: where is the user starting from?
 *
 * GPS is offered first but is never the only path - permission can be denied,
 * and a user planning a future trip is often not at the origin anyway. */
export function OriginPrompt({
  geo,
  onUseGps,
  onSearch,
  onDropPin,
  pinMode,
}: OriginPromptProps) {
  // No point letting the user tap GPS again when the browser already said no.
  const gpsUnavailable = geo.status === "unavailable" || geo.status === "denied";
  return (
    <div className="space-y-3 p-4">
      <div>
        <h2 className="text-sm font-semibold text-primary-dark">Bạn xuất phát từ đâu?</h2>
        <p className="mt-0.5 text-xs text-gray-500">
          Chọn vị trí hiện tại, tìm theo tên, hoặc chạm lên bản đồ.
        </p>
      </div>

      <Button
        fullWidth
        size="lg"
        loading={geo.status === "locating"}
        disabled={gpsUnavailable}
        title={gpsUnavailable ? "Không dùng được định vị - hãy tìm theo tên hoặc chọn trên bản đồ" : undefined}
        onClick={onUseGps}
        icon={<Crosshair className="size-4" />}
      >
        Dùng vị trí hiện tại
      </Button>

      <div className="grid grid-cols-2 gap-2">
        <Button variant="secondary" onClick={onSearch} icon={<Search className="size-4" />}>
          Tìm theo tên
        </Button>
        <Button
          variant={pinMode ? "primary" : "secondary"}
          onClick={onDropPin}
          icon={<MapPin className="size-4" />}
        >
          {pinMode ? "Chạm lên bản đồ..." : "Chọn trên bản đồ"}
        </Button>
      </div>

      {geo.error && (
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-700">
          {geo.error} Bạn vẫn có thể tìm theo tên hoặc chọn trên bản đồ.
        </p>
      )}
    </div>
  );
}
