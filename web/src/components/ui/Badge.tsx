import type { ReactNode } from "react";

type Tone = "blue" | "green" | "amber" | "red" | "gray";

interface BadgeProps {
  tone?: Tone;
  children: ReactNode;
}

const TONES: Record<Tone, string> = {
  blue: "bg-primary-light/10 text-primary",
  green: "bg-green-100 text-green-700",
  amber: "bg-amber-100 text-amber-700",
  red: "bg-red-100 text-red-700",
  gray: "bg-gray-100 text-gray-600",
};

export function Badge({ tone = "blue", children }: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${TONES[tone]}`}
    >
      {children}
    </span>
  );
}
