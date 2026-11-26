import { CloudRain, Sun, Thermometer } from "lucide-react";
import { Badge } from "../../ui";
import type { WeatherCardEvent, Verdict } from "../../../lib/types";

const VERDICT_TONE: Record<Verdict, "green" | "amber" | "red"> = {
  good: "green",
  caution: "amber",
  bad: "red",
};

const VERDICT_LABEL: Record<Verdict, string> = {
  good: "Nên đi",
  caution: "Cân nhắc",
  bad: "Không nên đi",
};

export function WeatherCardView({ event }: { event: WeatherCardEvent }) {
  return (
    <div className="w-full rounded-2xl border border-blue-200 bg-white p-4">
      <div className="mb-1 flex items-start justify-between gap-2">
        <div>
          <h3 className="flex items-center gap-1.5 text-sm font-semibold text-gray-900">
            <Sun className="size-4 text-amber-500" /> {event.location}
          </h3>
          <p className="mt-0.5 text-xs text-gray-400">{event.date_range}</p>
        </div>
        <Badge tone={VERDICT_TONE[event.verdict]}>{VERDICT_LABEL[event.verdict]}</Badge>
      </div>
      {event.summary && <p className="mb-3 text-xs text-gray-600">{event.summary}</p>}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-4">
        {event.days.slice(0, 8).map((day) => (
          <div key={day.date} className="rounded-xl bg-surface p-2.5 text-center">
            <p className="text-xs font-medium text-gray-500">{formatDate(day.date)}</p>
            <Thermometer className="mx-auto mt-1 size-4 text-primary-light" />
            <p className="mt-0.5 text-sm font-semibold text-gray-900">
              {day.temp_min}°–{day.temp_max}°
            </p>
            <p className="flex items-center justify-center gap-0.5 text-xs text-blue-700">
              <CloudRain className="size-3" /> {day.rain_chance}%
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}

function formatDate(iso: string): string {
  const [, m, d] = iso.split("-");
  return `${d}/${m}`;
}
