import { CalendarDays, ChevronDown, Lightbulb, MapPin, SquareArrowOutUpRight } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Card } from "../../ui";
import type { PlanCardEvent } from "../../../lib/types";

export function PlanCardView({ event }: { event: PlanCardEvent }) {
  const navigate = useNavigate();
  return (
    <div className="w-full rounded-2xl border border-blue-200 bg-white p-4">
      <div className="mb-1 flex items-center gap-2">
        <CalendarDays className="size-4 text-primary" />
        <h3 className="text-base font-semibold text-gray-900">{event.title}</h3>
      </div>
      <p className="mb-3 flex items-center gap-1 text-xs text-gray-500">
        <MapPin className="size-3" /> {event.destination}
      </p>
      <div className="space-y-2">
        {event.days.map((day, i) => (
          <PlanDayRow key={`${day.date}-${i}`} day={day} index={i} />
        ))}
      </div>
      {event.tips.length > 0 && (
        <div className="mt-3 rounded-xl bg-surface p-3">
          <p className="mb-1 flex items-center gap-1 text-xs font-semibold text-primary-dark">
            <Lightbulb className="size-3.5" /> Mẹo
          </p>
          <ul className="list-disc space-y-0.5 pl-4 text-xs text-gray-600">
            {event.tips.map((tip, i) => (
              <li key={i}>{tip}</li>
            ))}
          </ul>
        </div>
      )}
      {event.trip_id && (
        <button
          onClick={() => navigate(`/trips/${event.trip_id}`)}
          className="mt-3 flex w-full items-center justify-center gap-1.5 rounded-xl border
            border-blue-200 bg-blue-50/50 px-3 py-2 text-xs font-semibold text-blue-800
            transition-colors hover:bg-primary hover:text-white"
        >
          <SquareArrowOutUpRight className="size-3.5" /> Xem chuyến đi
        </button>
      )}
    </div>
  );
}

function PlanDayRow({ day, index }: { day: PlanCardEvent["days"][number]; index: number }) {
  const [open, setOpen] = useState(index === 0);
  return (
    <div className="overflow-hidden rounded-xl border border-blue-200">
      <button
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex w-full items-center justify-between bg-surface px-3 py-2.5 text-left"
      >
        <span className="text-sm font-medium text-primary-dark">
          Ngày {index + 1}
          <span className="ml-2 font-normal text-gray-500">{day.date}</span>
          {day.title && <span className="block text-xs text-gray-500">{day.title}</span>}
        </span>
        <ChevronDown className={`size-4 text-gray-400 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <ol className="divide-y divide-blue-100 px-3">
          {day.stops.map((stop, i) => (
            <li key={i} className="py-2.5">
              <p className="text-sm font-medium text-gray-900">
                {i + 1}. {stop.name}
              </p>
              {stop.description && <p className="mt-0.5 text-xs text-gray-600">{stop.description}</p>}
              <p className="mt-0.5 text-xs text-gray-400">~{stop.suggested_duration_hours}h đề xuất</p>
            </li>
          ))}
          {day.stops.length === 0 && <li className="py-2.5 text-xs text-gray-400">Chưa có điểm dừng.</li>}
          {day.notes && <li className="pb-2.5 text-xs italic text-gray-500">{day.notes}</li>}
        </ol>
      )}
    </div>
  );
}

// Re-export so EventRenderer can lazy-import a single module.
export { Card };
