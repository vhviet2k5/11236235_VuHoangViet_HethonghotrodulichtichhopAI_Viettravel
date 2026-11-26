import { useId, useState, type ReactNode } from "react";

interface TooltipProps {
  label: string;
  children: ReactNode;
}

/** Lightweight CSS tooltip (tap-to-toggle on touch devices). */
export function Tooltip({ label, children }: TooltipProps) {
  const [visible, setVisible] = useState(false);
  const id = useId();

  return (
    <span
      className="relative inline-flex"
      onMouseEnter={() => setVisible(true)}
      onMouseLeave={() => setVisible(false)}
      onClick={() => setVisible((v) => !v)}
      onBlur={() => setVisible(false)}
      aria-describedby={id}
    >
      {children}
      {visible && (
        <span
          id={id}
          role="tooltip"
          className="absolute bottom-full left-1/2 z-40 mb-1.5 -translate-x-1/2 whitespace-nowrap
            rounded-lg bg-gray-900 px-2 py-1 text-xs text-white shadow-lg"
        >
          {label}
        </span>
      )}
    </span>
  );
}
