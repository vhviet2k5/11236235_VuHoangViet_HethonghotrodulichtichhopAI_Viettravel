import { useCallback, useEffect, useState } from "react";
import { KeyRound, Plus, RefreshCcw } from "lucide-react";
import { AppBar } from "../components/layout/AppBar";
import { BottomNav } from "../components/layout/BottomNav";
import { TripCard } from "../components/trips/TripCard";
import { TripFormModal, type TripFormValues } from "../components/trips/TripFormModal";
import { Button, Card, Modal, Spinner } from "../components/ui";
import {
  OfflineQueuedError,
  apiCreateTrip,
  apiDeleteTrip,
  apiToggleFollow,
  apiUpdateTrip,
  fetchTrips,
} from "../lib/api";
import { cachedTrips } from "../lib/offline";
import type { TripRow } from "../lib/types";

export function TripsPage() {
  const [trips, setTrips] = useState<TripRow[]>(() => cachedTrips());
  const [loading, setLoading] = useState(true);
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<TripRow | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<TripRow | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [inviteCode, setInviteCode] = useState("");

  const refresh = useCallback(async () => {
    try {
      setTrips(await fetchTrips());
    } catch {
      /* offline: keep cache */
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const withBusy = async (id: string, run: () => Promise<unknown>) => {
    setBusyId(id);
    try {
      await run();
      await refresh();
      return true;
    } catch (exc) {
      if (exc instanceof OfflineQueuedError) {
        patchLocal(id);
        return true;
      }
      return false;
    } finally {
      setBusyId(null);
    }
  };

  const patchLocal = (id: string) =>
    setTrips((ts) => ts.map((t) => (t.id === id ? { ...t, followed: !t.followed } : t)));

  const handleFollow = (trip: TripRow) => void withBusy(trip.id, () => apiToggleFollow(trip));

  const confirmDelete = async () => {
    if (!pendingDelete) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await apiDeleteTrip(pendingDelete.id);
      await refresh();
      setPendingDelete(null);
    } catch (exc) {
      if (exc instanceof OfflineQueuedError) {
        await refresh();
        setPendingDelete(null);
      } else {
        setDeleteError(exc instanceof Error ? exc.message : "Không xóa được chuyến đi.");
      }
    } finally {
      setDeleting(false);
    }
  };

  const handleSubmit = async (values: TripFormValues) => {
    if (editing) {
      await apiUpdateTrip(editing.id, toPatch(values));
    } else {
      await apiCreateTrip({ ...toPatch(values), title: values.title });
    }
  };

  return (
    <div className="flex h-full flex-col">
      <AppBar title="Chuyến đi của tôi" />
      <main className="flex-1 overflow-y-auto px-4 pb-20 pt-4">
        <div className="mb-3 flex items-center justify-between">
          <Button
            size="sm"
            icon={<Plus className="size-3.5" />}
            onClick={() => {
              setEditing(null);
              setFormOpen(true);
            }}
          >
            Chuyến đi mới
          </Button>
          <Button size="sm" variant="ghost" icon={<RefreshCcw className="size-3.5" />} onClick={() => void refresh()}>
            Làm mới
          </Button>
        </div>
        <form
          className="mb-3 flex gap-2 rounded-xl border border-blue-100 bg-blue-50/50 p-2"
          onSubmit={(event) => {
            event.preventDefault();
            const code = inviteCode.trim().toUpperCase();
            if (code) window.location.assign(`/join/${encodeURIComponent(code)}`);
          }}
        >
          <input
            value={inviteCode}
            onChange={(event) => setInviteCode(event.target.value)}
            placeholder="Nhập mã mời chuyến đi"
            aria-label="Mã mời chuyến đi"
            className="min-w-0 flex-1 rounded-lg border border-blue-200 bg-white px-3 py-2 text-sm uppercase outline-none focus:border-primary"
          />
          <Button type="submit" size="sm" variant="secondary" icon={<KeyRound className="size-3.5" />}>
            Tham gia
          </Button>
        </form>
        {loading && trips.length === 0 ? (
          <Spinner label="Đang tải chuyến đi..." />
        ) : trips.length === 0 ? (
          <Card>
            <p className="text-sm font-medium text-gray-700">Chưa có chuyến đi nào</p>
            <p className="mt-1 text-xs text-gray-500">
              Tạo thủ công hoặc kể với trợ lý trong khung chat - trợ lý sẽ lo phần còn lại.
            </p>
          </Card>
        ) : (
          <div className="space-y-2.5">
            {trips.map((trip) => (
              <TripCard
                key={trip.id}
                trip={trip}
                busy={busyId === trip.id}
                onToggleFollow={handleFollow}
                onEdit={(t) => {
                  setEditing(t);
                  setFormOpen(true);
                }}
                onDelete={setPendingDelete}
              />
            ))}
          </div>
        )}
      </main>
      <TripFormModal
        open={formOpen}
        trip={editing}
        onClose={() => setFormOpen(false)}
        onSubmit={handleSubmit}
      />
      <Modal
        open={pendingDelete !== null}
        title="Xóa chuyến đi?"
        onClose={() => {
          if (!deleting) setPendingDelete(null);
        }}
      >
        {pendingDelete && (
          <p className="text-sm text-gray-600">
            Xóa vĩnh viễn “{pendingDelete.title}” cùng lịch trình và ghi chú chi phí của chuyến đi này. Hành động
            này không thể hoàn tác.
          </p>
        )}
        {deleteError && (
          <p role="alert" className="mt-2 text-xs font-medium text-red-600">
            {deleteError}
          </p>
        )}
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setPendingDelete(null)} disabled={deleting}>
            Để nguyên
          </Button>
          <Button variant="danger" loading={deleting} onClick={() => void confirmDelete()}>
            Xóa chuyến đi
          </Button>
        </div>
      </Modal>
      <BottomNav />
    </div>
  );
}

function toPatch(values: TripFormValues): Partial<TripRow> & { title?: string } {
  return {
    ...(values.title.trim() ? { title: values.title.trim() } : {}),
    destination: values.destination.trim() || null,
    status: values.status,
    start_date: values.start_date || null,
    end_date: values.end_date || null,
    budget: values.budget ? Number(values.budget) : null,
    notes: values.notes.trim() || null,
  };
}
