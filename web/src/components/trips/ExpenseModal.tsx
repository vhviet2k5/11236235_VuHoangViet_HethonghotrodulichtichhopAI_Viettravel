import { useEffect, useState, type FormEvent } from "react";
import { Button, Input, Modal } from "../ui";
import { categoryLabel } from "../../lib/labels";
import type { ExpenseRow, TripMember } from "../../lib/types";

export const EXPENSE_CATEGORIES = ["food", "transport", "ticket", "hotel", "shopping", "other"] as const;

interface Props {
  open: boolean;
  tripId: string;
  expense?: ExpenseRow | null;
  knownLocations?: string[];
  members: TripMember[];
  defaultPayerUserId: string;
  onClose: () => void;
  onSubmit: (values: ExpenseFormValues) => Promise<void>;
}

export interface ExpenseFormValues {
  location: string;
  description: string;
  amount: string;
  category: string;
  spent_at: string;
  payer_user_id: string;
  participant_user_ids: string[];
}

export function ExpenseModal({ open, tripId, expense, knownLocations = [], members, defaultPayerUserId, onClose, onSubmit }: Props) {
  const [values, setValues] = useState<ExpenseFormValues>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setError(null);
    setValues(
      expense
        ? {
            location: expense.location,
            description: expense.description,
            amount: String(expense.amount),
            category: expense.category,
            spent_at: expense.spent_at ?? today(),
            payer_user_id: expense.payer_user_id || expense.user_id || defaultPayerUserId || members[0]?.user_id || "",
            participant_user_ids: expense.participant_user_ids?.length
              ? expense.participant_user_ids
              : members.map((member) => member.user_id),
          }
        : {
            ...EMPTY_FORM,
            spent_at: today(),
            payer_user_id: defaultPayerUserId || members[0]?.user_id || "",
            participant_user_ids: members.map((member) => member.user_id),
          }
    );
  }, [open, expense, members, defaultPayerUserId]);

  const set = (key: keyof ExpenseFormValues) => (e: { target: { value: string } }) =>
    setValues((v) => ({ ...v, [key]: e.target.value }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const amount = Number(values.amount);
    if (!Number.isFinite(amount) || amount <= 0) {
      setError("Số tiền phải lớn hơn 0.");
      return;
    }
    if (!values.payer_user_id || values.participant_user_ids.length === 0) {
      setError("Hãy chọn người đã trả và ít nhất một người sử dụng khoản chi.");
      return;
    }
    setSaving(true);
    try {
      await onSubmit(values);
      onClose();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Không lưu được ghi chú chi phí.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title={expense ? "Sửa ghi chú chi phí" : "Thêm chi phí"}>
      <form onSubmit={submit} className="space-y-3">
        <Input
          label="Số tiền (VNĐ)"
          name="amount"
          inputMode="numeric"
          required
          placeholder="150000"
          value={values.amount}
          onChange={set("amount")}
        />
        <div className="grid grid-cols-2 gap-3">
          <Input
            label="Địa điểm"
            name="location"
            list={`locations-${tripId}`}
            placeholder="Chợ Bến Thành"
            value={values.location}
            onChange={set("location")}
          />
          <datalist id={`locations-${tripId}`}>
            {knownLocations
              .filter((loc) => loc !== "unassigned")
              .map((loc) => (
                <option key={loc} value={loc} />
              ))}
          </datalist>
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-gray-600">Loại chi phí</span>
            <select
              name="category"
              value={values.category}
              onChange={set("category")}
              className="w-full rounded-lg border border-blue-200 bg-white px-3 py-2 text-base focus:border-primary focus:outline-none"
            >
              {EXPENSE_CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {categoryLabel(c)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <Input label="Mô tả" name="description" placeholder="Ăn hải sản" value={values.description} onChange={set("description")} />
        <Input label="Ngày chi" name="spent_at" type="date" value={values.spent_at} onChange={set("spent_at")} />
        <label className="block">
          <span className="mb-1 block text-xs font-medium text-gray-600">Người đã trả</span>
          <select
            value={values.payer_user_id}
            onChange={set("payer_user_id")}
            className="w-full rounded-lg border border-blue-200 bg-white px-3 py-2 text-sm focus:border-primary focus:outline-none"
          >
            {members.map((member) => <option key={member.user_id} value={member.user_id}>{member.email}</option>)}
          </select>
        </label>
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-gray-600">Những người sử dụng khoản chi</legend>
          <div className="max-h-36 space-y-1 overflow-y-auto rounded-xl border border-blue-100 p-2">
            {members.map((member) => {
              const checked = values.participant_user_ids.includes(member.user_id);
              return (
                <label key={member.user_id} className="flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-blue-50">
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => setValues((current) => ({
                      ...current,
                      participant_user_ids: checked
                        ? current.participant_user_ids.filter((id) => id !== member.user_id)
                        : [...current.participant_user_ids, member.user_id],
                    }))}
                    className="size-4 accent-primary"
                  />
                  <span className="min-w-0 truncate text-sm text-gray-700">{member.email}</span>
                </label>
              );
            })}
          </div>
          {values.participant_user_ids.length > 0 && Number(values.amount) > 0 && (
            <p className="mt-1 text-[11px] text-gray-500">
              Tạm chia đều: {Math.round(Number(values.amount) / values.participant_user_ids.length).toLocaleString("vi-VN")} ₫/người
            </p>
          )}
        </fieldset>
        {error && (
          <p role="alert" className="text-xs font-medium text-red-600">
            {error}
          </p>
        )}
        <Button type="submit" fullWidth loading={saving}>
          Lưu ghi chú
        </Button>
      </form>
    </Modal>
  );
}

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

const EMPTY_FORM: ExpenseFormValues = {
  location: "", description: "", amount: "", category: "food", spent_at: "",
  payer_user_id: "", participant_user_ids: [],
};
