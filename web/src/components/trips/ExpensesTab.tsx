import { Pencil, Plus, Trash2, Wallet } from "lucide-react";
import { Button, Card } from "../ui";
import { formatVnd } from "./TripCard";
import { categoryLabel } from "../../lib/labels";
import type { ExpenseBalance, ExpenseRow, Settlement } from "../../lib/types";

interface Props {
  expenses: ExpenseRow[];
  totalsByLocation: Record<string, number>;
  totalSpent: number;
  budget: number | null;
  pendingOffline: number;
  balances: ExpenseBalance[];
  settlements: Settlement[];
  onAdd: () => void;
  onEdit: (expense: ExpenseRow) => void;
  onDelete: (expense: ExpenseRow) => void;
}

/** Costs tab: per-location totals + expense list. */
export function ExpensesTab({
  expenses,
  totalsByLocation,
  totalSpent,
  budget,
  pendingOffline,
  balances,
  settlements,
  onAdd,
  onEdit,
  onDelete,
}: Props) {
  return (
    <div className="space-y-3">
      <Card>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Wallet className="size-5 text-primary" />
            <div>
              <p className="text-lg font-bold text-gray-900">{formatVnd(totalSpent)}</p>
              <p className="text-xs text-gray-500">
                đã chi{budget != null ? ` trên hạn mức ${formatVnd(budget)}` : ""}
              </p>
            </div>
          </div>
          <Button size="sm" icon={<Plus className="size-3.5" />} onClick={onAdd}>
            Thêm
          </Button>
        </div>
        {budget != null && budget > 0 && (
          <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-blue-50">
            <div
              className={`h-full rounded-full ${totalSpent > budget ? "bg-red-500" : "bg-primary"}`}
              style={{ width: `${Math.min(100, (totalSpent / budget) * 100)}%` }}
            />
          </div>
        )}
        {pendingOffline > 0 && (
          <p className="mt-2 text-xs text-amber-600">{pendingOffline} thay đổi chi phí đang chờ đồng bộ. Cân đối nhóm sẽ cập nhật sau.</p>
        )}
      </Card>

      {balances.length > 0 && (
        <Card title="Cân đối chi phí nhóm">
          <ul className="space-y-1.5">
            {balances.map((item) => (
              <li key={item.user_id} className="flex items-center justify-between gap-3 text-sm">
                <span className="truncate text-gray-700">{item.email}</span>
                <span className={item.balance < 0 ? "font-semibold text-red-600" : "font-semibold text-emerald-600"}>
                  {item.balance < 0 ? `Cần trả ${formatVnd(-item.balance)}` : item.balance > 0 ? `Được nhận ${formatVnd(item.balance)}` : "Đã cân bằng"}
                </span>
              </li>
            ))}
          </ul>
          {settlements.length > 0 && (
            <div className="mt-3 border-t border-blue-50 pt-3">
              <p className="mb-1.5 text-xs font-semibold text-gray-700">Gợi ý chuyển tiền</p>
              <ul className="space-y-1 text-xs text-gray-600">
                {settlements.map((item, index) => (
                  <li key={`${item.from_user_id}-${item.to_user_id}-${index}`}>
                    <span className="font-medium">{item.from_email}</span> chuyển cho{" "}
                    <span className="font-medium">{item.to_email}</span>: {formatVnd(item.amount)}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Card>
      )}

      {Object.keys(totalsByLocation).length > 0 && (
        <Card title="Theo địa điểm">
          <ul className="space-y-1.5">
            {Object.entries(totalsByLocation).map(([loc, sum]) => (
              <li key={loc} className="flex items-center justify-between text-sm">
                <span className="truncate text-gray-700">{loc === "unassigned" ? "Chưa phân loại" : loc}</span>
                <span className="font-medium text-gray-900">{formatVnd(sum)}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {expenses.length === 0 ? (
        <Card>
          <p className="text-center text-xs text-gray-500">Chưa có ghi chú chi phí nào - hãy thêm chi phí đầu tiên.</p>
        </Card>
      ) : (
        <ul className="space-y-2">
          {expenses.map((e) => (
            <li
              key={e.id}
              className="flex items-center justify-between rounded-xl border border-blue-100 bg-white px-3 py-2"
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-medium text-gray-900">{e.description || categoryLabel(e.category)}</p>
                {e.pending_offline && <p className="text-[11px] font-medium text-amber-600">Chờ đồng bộ</p>}
                <p className="truncate text-xs text-gray-500">
                  {e.location || "không rõ địa điểm"} · {e.spent_at ?? ""} · {categoryLabel(e.category)}
                </p>
                {e.author_email && <p className="truncate text-[11px] text-gray-400">Ghi bởi {e.author_email}</p>}
                <p className="truncate text-[11px] text-gray-500">
                  Trả bởi {e.payer_email || e.author_email || "thành viên"} · Chia cho {e.participants?.length || 1} người
                  {e.participants?.length ? ` (${formatVnd(e.amount / e.participants.length)}/người)` : ""}
                </p>
              </div>
              <div className="ml-3 flex shrink-0 items-center gap-1">
                <span className="text-sm font-semibold text-gray-900">{formatVnd(e.amount)}</span>
                {e.can_edit !== false && !e.pending_offline && (
                  <>
                    <button
                      aria-label={`Sửa ghi chú "${e.description || categoryLabel(e.category)}"`}
                      onClick={() => onEdit(e)}
                      className="rounded-full p-1.5 text-gray-400 hover:bg-blue-50 hover:text-primary"
                    >
                      <Pencil className="size-4" />
                    </button>
                    <button
                      aria-label={`Xóa ghi chú "${e.description || categoryLabel(e.category)}"`}
                      onClick={() => onDelete(e)}
                      className="rounded-full p-1.5 text-gray-400 hover:bg-red-50 hover:text-red-600"
                    >
                      <Trash2 className="size-4" />
                    </button>
                  </>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
