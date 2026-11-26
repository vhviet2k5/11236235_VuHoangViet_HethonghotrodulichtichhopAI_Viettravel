import { useEffect, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { CalendarDays, MapPin, MessageCircle, Plus, Star } from "lucide-react";
import { AppBar } from "../components/layout/AppBar";
import { BottomNav } from "../components/layout/BottomNav";
import { Button, Card, Spinner } from "../components/ui";
import { fetchTrips } from "../lib/api";
import { statusLabel } from "../lib/labels";
import { cachedTrips } from "../lib/offline";
import type { TripRow } from "../lib/types";

export function HomePage() {
  const navigate = useNavigate();
  const [trips, setTrips] = useState<TripRow[]>(() => cachedTrips());
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    // GET /api/trips also backfills legacy plan-only itineraries into trips.
    fetchTrips()
      .then(setTrips)
      .catch(() => null)
      .finally(() => setLoading(false));
  }, []);

  const followed = trips.filter((t) => t.followed);
  const others = trips.filter((t) => !t.followed);

  return (
    <div className="flex h-full flex-col">
      <AppBar />
      <main className="flex-1 overflow-y-auto px-4 pb-20 pt-4">
        {loading && trips.length === 0 ? (
          <Spinner label="Đang tải chuyến đi..." />
        ) : (
          <>
            {!trips.length && <EmptyState onCreate={() => navigate("/create")} />}
            {followed.length > 0 && (
              <section className="mb-6">
                <SectionHeader
                  title="Đang theo dõi"
                  icon={<Star className="size-3 fill-amber-400 text-amber-400" />}
                  count={followed.length}
                />
                <div className="space-y-2.5">
                  {followed.map((trip) => (
                    <TripCard key={trip.id} trip={trip} onChat={() => navigate(`/chat/${trip.id}`)} />
                  ))}
                </div>
              </section>
            )}
            {others.length > 0 && (
              <section>
                <SectionHeader title="Tất cả chuyến đi" count={others.length} />
                <div className="space-y-2.5">
                  {others.map((trip) => (
                    <TripCard key={trip.id} trip={trip} onChat={() => navigate(`/chat/${trip.id}`)} />
                  ))}
                </div>
              </section>
            )}
          </>
        )}
      </main>
      <BottomNav />
    </div>
  );
}

function SectionHeader({ title, count, icon }: { title: string; count: number; icon?: ReactNode }) {
  if (!count) return null;
  return (
    <h2 className="mb-2 flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-gray-500">
      {icon}
      {title}
    </h2>
  );
}

function EmptyState({ onCreate }: { onCreate: () => void }) {
  return (
    <Card className="mt-8 text-center">
      <p className="text-sm font-medium text-gray-700">Chưa có chuyến đi nào</p>
      <p className="mx-auto mt-1 max-w-xs text-xs text-gray-500">
        Tạo chuyến đi thủ công hoặc cứ kể với trợ lý - trợ lý có thể lập kế hoạch, theo dõi chi phí và lo mọi thứ cho bạn.
      </p>
      <Button className="mt-4" icon={<Plus className="size-4" />} onClick={onCreate}>
        Tạo chuyến đi
      </Button>
    </Card>
  );
}

function TripCard({ trip, onChat }: { trip: TripRow; onChat: () => void }) {
  const navigate = useNavigate();
  return (
    <Card>
      <div className="flex items-start justify-between gap-3">
        <button onClick={() => navigate(`/trips/${trip.id}`)} className="min-w-0 text-left">
          <h3 className="truncate text-sm font-semibold text-gray-900">
            {trip.followed && <Star className="mr-1 inline size-3 fill-amber-400 text-amber-400" />}
            {trip.title}
          </h3>
          <p className="mt-0.5 flex items-center gap-1 text-xs text-gray-500">
            <MapPin className="size-3 shrink-0" /> {trip.destination ?? "Chưa rõ điểm đến"}
          </p>
          <div className="mt-0.5 flex items-center gap-3 text-xs text-gray-500">
            {trip.start_date && (
              <span className="flex items-center gap-1">
                <CalendarDays className="size-3" /> {trip.start_date} → {trip.end_date ?? "?"}
              </span>
            )}
            <span>{statusLabel(trip.status)}</span>
          </div>
        </button>
        <Button size="sm" variant="secondary" icon={<MessageCircle className="size-3.5" />} onClick={onChat}>
          Hỏi trợ lý
        </Button>
      </div>
    </Card>
  );
}
