const OPTIONS = [5, 15, 30, 50] as const;

interface CorridorSliderProps {
  value: number;
  onChange: (km: number) => void;
  disabled?: boolean;
}

/** How far off the road to look for places. Discrete steps rather than a
 *  continuous slider: the corridor scan re-runs on every change, and four
 *  sensible widths beat sixty meaningless ones. */
export function CorridorSlider({ value, onChange, disabled }: CorridorSliderProps) {
  return (
    <div className="flex items-center gap-2 px-4 py-2">
      <span className="shrink-0 text-xs text-gray-400">Bán kính</span>
      <div
        role="radiogroup"
        aria-label="Bán kính tìm địa điểm quanh tuyến đường"
        className="flex flex-1 gap-1"
      >
        {OPTIONS.map((km) => (
          <button
            key={km}
            type="button"
            role="radio"
            aria-checked={value === km}
            disabled={disabled}
            onClick={() => onChange(km)}
            className={`flex-1 rounded-lg py-1.5 text-xs font-medium transition-colors
              disabled:opacity-50 ${
                value === km
                  ? "bg-primary text-white"
                  : "bg-primary-light/10 text-primary hover:bg-primary-light/20"
              }`}
          >
            {km} km
          </button>
        ))}
      </div>
    </div>
  );
}
