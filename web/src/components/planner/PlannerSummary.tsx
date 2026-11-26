import { MessageSquare, Route, Save, Shuffle, TriangleAlert } from "lucide-react";
import { formatDistance, formatDuration } from "../../lib/routing";
import type { GeometrySource } from "../../lib/types";
import { Button } from "../ui";

interface PlannerSummaryProps {
  distanceKm: number | null;
  durationMin: number | null;
  stopCount: number;
  geometrySource: GeometrySource;
  routing: boolean;
  optimizeOrder: boolean;
  onToggleOptimize: () => void;
  onSave: () => void;
  onAskAgent: () => void;
  saving: boolean;
  saveLabel: string;
}

/** Route totals plus the two ways out of the planner: save it, or hand it to
 *  the agent for a day-by-day plan. */
export function PlannerSummary({
  distanceKm,
  durationMin,
  stopCount,
  geometrySource,
  routing,
  optimizeOrder,
  onToggleOptimize,
  onSave,
  onAskAgent,
  saving,
  saveLabel,
}: PlannerSummaryProps) {
  return (
    <div className="space-y-2 border-t border-blue-100 bg-white px-4 py-3">
      <div className="flex items-center gap-3 text-sm">
        <Route className="size-4 shrink-0 text-primary" />
        <span className="font-semibold text-gray-900">
          {routing ? "Đang tính..." : formatDistance(distanceKm)}
        </span>
        <span className="text-gray-400">·</span>
        <span className="text-gray-600">{routing ? "" : formatDuration(durationMin)}</span>
        <span className="ml-auto text-xs text-gray-400">{stopCount} điểm dừng</span>
      </div>

      {geometrySource === "straight_line" && !routing && (
        <p className="flex items-start gap-1.5 rounded-lg bg-amber-50 px-2.5 py-1.5 text-xs text-amber-700">
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
          Đang offline - đây là ước tính đường chim bay, không phải quãng đường thực tế.
        </p>
      )}

      <div className="flex flex-wrap gap-2">
        <Button
          variant={optimizeOrder ? "primary" : "secondary"}
          size="sm"
          onClick={onToggleOptimize}
          icon={<Shuffle className="size-3.5" />}
        >
          Tối ưu thứ tự
        </Button>
        <Button
          variant="secondary"
          size="sm"
          onClick={onAskAgent}
          icon={<MessageSquare className="size-3.5" />}
        >
          Hỏi trợ lý
        </Button>
        <Button
          size="sm"
          className="ml-auto"
          loading={saving}
          onClick={onSave}
          icon={<Save className="size-3.5" />}
        >
          {saveLabel}
        </Button>
      </div>
    </div>
  );
}
