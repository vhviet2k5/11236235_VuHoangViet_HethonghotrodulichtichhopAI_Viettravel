import { CalendarDays, MapPin, Pencil, Star, Trash2, Wallet } from "lucide-react";
import { useNavigate } from "react-router-dom";
import type { ReactNode } from "react";
import { statusLabel } from "../../lib/labels";
import type { TripRow } from "../../lib/types";

const STATUS_TONE: Record<string, string> = {
  draft: "bg-gray-100 text-gray-600",
  planning: "bg-blue-50 text-primary",
  ongoing: "bg-green-50 text-green-700",
  completed: "bg-amber-50 text-amber-700",
  cancelled: "bg-red-50 text-red-600",
};

interface Props {
  trip: TripRow;
  busy?: boolean;
  onToggleFollow: (trip: TripRow) => void;
  onEdit: (trip: TripRow) => void;
  onDelete: (trip: TripRow) => void;
}

export function TripCard({ trip, busy, onToggleFollow, onEdit, onDelete }: Props) {
  const navigate = useNavigate();

  return (
    <div className="rounded-xl border border-blue-100 bg-white p-3 shadow-sm">
      <button onClick={() => navigate(`/trips/${trip.id}`)} className="w-full text-left">
        <div className="flex items-start justify-between gap-2">
          <h3 className="truncate text-sm font-semibold text-gray-900">{trip.title}</h3>
          <span className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_TONE[trip.status] ?? STATUS_TONE.draft}`}>
            {statusLabel(trip.status)}
          </span>
        </div>
        <p className="mt-0.5 flex items-center gap-1 text-xs text-gray-500">
          <MapPin className="size-3 shrink-0" /> {trip.destination ?? "Chưa rõ điểm đến"}
        </p>
        <div className="mt-1 flex flex-wrap items-center gap-3 text-xs text-gray-400">
          {trip.start_date && (
            <span className="flex items-center gap-1">
              <CalendarDays className="size-3" /> {trip.start_date} → {trip.end_date ?? "?"}
            </span>
          )}
          {trip.budget != null && (
            <span className="flex items-center gap-1">
              <Wallet className="size-3" /> {formatVnd(trip.budget)}
            </span>
          )}
        </div>
      </button>
      <div className="mt-2 flex items-center justify-end gap-1 border-t border-blue-50 pt-2">
        <IconButton
          label={trip.followed ? "Bỏ theo dõi" : "Theo dõi chuyến đi"}
          onClick={() => onToggleFollow(trip)}
          active={trip.followed}
        >
          <Star className={`size-4 ${trip.followed ? "fill-amber-400 text-amber-400" : ""}`} />
        </IconButton>
        <IconButton label="Sửa chuyến đi" onClick={() => onEdit(trip)}>
          <Pencil className="size-4" />
        </IconButton>
        <IconButton label="Xóa chuyến đi" onClick={() => onDelete(trip)} danger>
          <Trash2 className="size-4" />
        </IconButton>
      </div>
      {busy && <span className="mt-1 block text-right text-xs text-gray-400">đang đồng bộ...</span>}
    </div>
  );
}

function IconButton({
  label,
  onClick,
  children,
  active,
  danger,
}: {
  label: string;
  onClick: () => void;
  children: ReactNode;
  active?: boolean;
  danger?: boolean;
}) {
  return (
    <button
      aria-label={label}
      title={label}
      onClick={onClick}
      className={`rounded-full p-2 transition-colors ${
        danger ? "text-gray-400 hover:bg-red-50 hover:text-red-600" : "text-gray-400 hover:bg-blue-50 hover:text-primary"
      } ${active ? "text-primary" : ""}`}
    >
      {children}
    </button>
  );
}

export function formatVnd(amount: number): string {
  return `${new Intl.NumberFormat("vi-VN").format(Math.round(amount))} ₫`;
}
