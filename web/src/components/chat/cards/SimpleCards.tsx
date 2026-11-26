import { AlertTriangle, MessageSquareWarning, Navigation, Sparkles } from "lucide-react";
import { Badge } from "../../ui";
import { TripMap } from "../../map/TripMap";
import type { AlertLevel, RefusalEvent, RouteCardEvent, SuggestionEvent } from "../../../lib/types";

const ALERT_LABEL: Record<AlertLevel, string> = {
  high: "cao",
  medium: "trung bình",
  low: "thấp",
};

export function TrafficAlertView({ level, reason }: { level: AlertLevel; reason: string }) {
  const tone = level === "high" ? "red" : level === "medium" ? "amber" : "green";
  return (
    <div className="w-full rounded-2xl border border-blue-200 bg-white p-4">
      <div className="flex items-start gap-2.5">
        <AlertTriangle
          className={`mt-0.5 size-5 shrink-0 ${level === "high" ? "text-red-500" : level === "medium" ? "text-amber-500" : "text-green-600"}`}
        />
        <div>
          <div className="mb-1 flex items-center gap-2">
            <h3 className="text-sm font-semibold text-gray-900">Đông đúc & giao thông</h3>
            <Badge tone={tone}>{ALERT_LABEL[level]}</Badge>
          </div>
          <p className="text-xs text-gray-600">{reason}</p>
        </div>
      </div>
    </div>
  );
}

export function SuggestionCardView({ event }: { event: SuggestionEvent }) {
  return (
    <div className="w-full rounded-2xl bg-surface p-4">
      <p className="mb-1 flex items-center gap-1.5 text-sm font-semibold text-primary-dark">
        <Sparkles className="size-4" /> Gợi ý
      </p>
      <p className="text-xs text-gray-700">{event.text}</p>
      {event.alternatives.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {event.alternatives.map((alt) => (
            <Badge key={alt}>{alt}</Badge>
          ))}
        </div>
      )}
    </div>
  );
}

export function RouteCardView({ event }: { event: RouteCardEvent }) {
  const points = event.stops
    .filter((s) => s.lat !== null && s.lon !== null)
    .map((s, i) => ({
      name: s.name,
      lat: s.lat as number,
      lon: s.lon as number,
      role: i === 0 ? ("origin" as const) : undefined,
    }));

  return (
    <div className="w-full rounded-2xl border border-blue-200 bg-white p-4">
      <h3 className="mb-2 flex items-center gap-1.5 text-sm font-semibold text-gray-900">
        <Navigation className="size-4 text-primary" /> Lộ trình tối ưu
      </h3>
      {points.length > 0 && (
        <div className="mb-3">
          <TripMap
            points={points}
            geometry={event.geometry}
            geometrySource={event.geometry_source}
          />
        </div>
      )}
      <ol className="space-y-1.5">
        {event.stops.map((stop, i) => (
          <li key={i} className="flex items-center gap-2 text-xs text-gray-700">
            <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-primary text-[10px] font-bold text-white">
              {i + 1}
            </span>
            {stop.name}
          </li>
        ))}
      </ol>
      <p className="mt-2.5 border-t border-blue-100 pt-2 text-xs text-gray-500">
        Tổng: ~{Math.round(event.total_distance_km)} km · ~{Math.round(event.total_duration_min / 6) / 10} giờ di chuyển
      </p>
    </div>
  );
}

export function RefusalCardView({ event }: { event: RefusalEvent }) {
  return (
    <div className="w-full rounded-2xl border border-red-200 bg-red-50 p-4">
      <p className="flex items-center gap-1.5 text-sm font-semibold text-red-700">
        <MessageSquareWarning className="size-4" /> Ngoài phạm vi hỗ trợ
      </p>
      <p className="mt-1 text-xs text-red-600">{event.message}</p>
    </div>
  );
}
