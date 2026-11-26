import type { ChatEvent } from "../../lib/types";
import {
  approvalDecisionLabel,
  friendlyStatusMessage,
  statusReasonLabel,
  toolNameLabel,
} from "../../lib/labels";
import { PlanCardView } from "./cards/PlanCardView";
import { WeatherCardView } from "./cards/WeatherCardView";
import { MapCardView } from "./cards/MapCardView";
import { RefusalCardView, RouteCardView, SuggestionCardView, TrafficAlertView } from "./cards/SimpleCards";

interface EventRendererProps {
  event: ChatEvent;
}

/** Note: ask_user events are handled by ChatWindow's dedicated question card
 *  and are never rendered inline in the message list. */
export function EventRenderer({ event }: EventRendererProps) {
  switch (event.type) {
    case "weather_card":
      return <WeatherCardView event={event} />;
    case "plan_card":
      return <PlanCardView event={event} />;
    case "route_card":
      return <RouteCardView event={event} />;
    case "map_card":
      return <MapCardView event={event} />;
    case "traffic_alert":
      return <TrafficAlertView level={event.level} reason={event.reason} />;
    case "suggestion":
      return <SuggestionCardView event={event} />;
    case "refusal":
      return <RefusalCardView event={event} />;
    case "ask_user":
      return null;
    case "approval_request":
      return (
        <div className="w-full max-w-md rounded-xl border border-red-200 bg-red-50 px-4 py-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-red-600">
            Cần bạn phê duyệt · {toolNameLabel(event.tool)}
          </p>
          <p className="mt-1 text-sm text-gray-800">{event.effect}</p>
          {!event.reversible && (
            <p className="mt-1 text-xs font-medium text-red-600">Hành động này không thể hoàn tác.</p>
          )}
          <p className="mt-2 text-[11px] text-gray-400">Hãy trả lời ở khung câu hỏi bên dưới.</p>
        </div>
      );
    case "approval_result":
      return (
        <p
          className={
            "w-full text-xs " +
            (event.decision === "approved" ? "text-green-600" : "text-yellow-600")
          }
        >
          {toolNameLabel(event.tool)} {approvalDecisionLabel(event.decision)}.
        </p>
      );
    case "status":
      return (
        <p className="w-full pl-1 text-[11px] text-gray-400">
          {friendlyStatusMessage(event.message)}
          {event.reason ? ` (${statusReasonLabel(event.reason)})` : ""}
        </p>
      );
    case "error":
      return <p className="w-full rounded-xl bg-red-50 px-4 py-2.5 text-xs text-red-600">{event.message}</p>;
    default:
      return null;
  }
}
