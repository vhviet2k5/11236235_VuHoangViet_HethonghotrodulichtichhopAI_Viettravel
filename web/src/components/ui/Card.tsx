import type { HTMLAttributes, ReactNode } from "react";

interface CardProps extends HTMLAttributes<HTMLDivElement> {
  title?: string;
  action?: ReactNode;
  children: ReactNode;
}

export function Card({ title, action, children, className = "", ...rest }: CardProps) {
  return (
    <div
      className={`rounded-2xl border border-blue-200 bg-white p-4 shadow-sm ${className}`}
      {...rest}
    >
      {(title || action) && (
        <div className="mb-3 flex items-start justify-between gap-2">
          {title && <h3 className="text-sm font-semibold text-gray-900">{title}</h3>}
          {action}
        </div>
      )}
      {children}
    </div>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 py-8 text-gray-400" role="status">
      <span className="size-6 animate-spin rounded-full border-2 border-blue-200 border-t-primary" />
      {label && <p className="text-xs">{label}</p>}
    </div>
  );
}
