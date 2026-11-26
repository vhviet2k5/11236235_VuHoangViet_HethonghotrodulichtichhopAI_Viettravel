import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, Check, CheckCircle2, Copy, Download, Map, MapPin, MessageCircle, Plus, Share2, Star, Trash2, Users, Vote } from "lucide-react";
import { useNavigate, useParams } from "react-router-dom";
import { TripMap } from "../components/map/TripMap";
import { ExpensesTab } from "../components/trips/ExpensesTab";
import { ExpenseModal, type ExpenseFormValues } from "../components/trips/ExpenseModal";
import { formatVnd } from "../components/trips/TripCard";
import { Button, Card, Modal, Spinner } from "../components/ui";
import {
  ApiError,
  OfflineQueuedError,
  apiAddExpense,
  apiClosePoll,
  apiCreatePoll,
  apiCreateTripInvite,
  apiDeleteExpense,
  apiFinalizeTripPlan,
  apiRemoveTripMember,
  apiVotePoll,
  apiToggleFollow,
  apiUpdateExpense,
  fetchRoutePlan,
  fetchTripDetail,
} from "../lib/api";
import { statusLabel } from "../lib/labels";
import { OUTBOX_CHANGED, cachedDetail, cachedRoutePlan, projectedExpenses } from "../lib/offline";
import { readOfflineTrip, saveTripOffline, type OfflineTrip } from "../lib/offlineTrip";
import type { ExpenseRow, LatLon, RoutePlan, TripDetail, TripInvite } from "../lib/types";

type Tab = "overview" | "itinerary" | "costs";
type LoadState = "loading" | "ready" | "missing" | "error";

export function TripDetailPage() {
  const { tripId = "" } = useParams();
  const navigate = useNavigate();
  const [tab, setTab] = useState<Tab>("overview");
  const [detail, setDetail] = useState<TripDetail | null>(() => cachedDetail(tripId));
  // "missing" = the server confirmed the trip does not exist; "error" = we
  // could not load it AND have no cache to show instead.
  const [state, setState] = useState<LoadState>(() => (cachedDetail(tripId) ? "ready" : "loading"));
  const [, setQueueRevision] = useState(0);
  const [online, setOnline] = useState(navigator.onLine);
  const [offlineTrip, setOfflineTrip] = useState<OfflineTrip | null>(null);
  const [savingOffline, setSavingOffline] = useState(false);
  const [offlineError, setOfflineError] = useState<string | null>(null);
  const requestIdRef = useRef(0);

  const refresh = useCallback(async () => {
    const requestId = ++requestIdRef.current;
    try {
      const fresh = await fetchTripDetail(tripId);
      if (requestId !== requestIdRef.current) return;
      setDetail(fresh);
      setState("ready");
    } catch (exc) {
      if (requestId !== requestIdRef.current) return;
      if (exc instanceof ApiError && exc.status === 404) {
        setState("missing");
        return;
      }
      // Transient failure: keep any cached view; only show an error screen
      // when there is nothing to show at all.
      setState((prev) => (prev === "ready" ? prev : "error"));
    }
  }, [tripId]);

  useEffect(() => {
    let cancelled = false;
    const snapshot = cachedDetail(tripId);
    setDetail(snapshot);
    setState(snapshot ? "ready" : "loading");
    setOfflineTrip(null);
    void readOfflineTrip(tripId).then((saved) => {
      if (!saved || cancelled) return;
      setOfflineTrip(saved);
      if (!navigator.onLine) setDetail(saved.detail);
      else setDetail((current) => current ?? saved.detail);
      setState((current) => navigator.onLine && current === "missing" ? current : "ready");
    }).catch(() => {});
    void refresh();
    return () => { cancelled = true; };
  }, [tripId, refresh]);

  useEffect(() => {
    if (!online || !detail?.trip.final_plan_id ||
        offlineTrip?.finalizedPlanId === detail.trip.final_plan_id) return;
    let cancelled = false;
    void saveTripOffline(tripId).then((saved) => {
      if (!cancelled) setOfflineTrip(saved);
    }).catch(() => {});
    return () => { cancelled = true; };
  }, [online, detail?.trip.final_plan_id, offlineTrip?.finalizedPlanId, tripId]);

  const saveForOffline = async () => {
    setSavingOffline(true);
    setOfflineError(null);
    try {
      setOfflineTrip(await saveTripOffline(tripId));
    } catch (error) {
      setOfflineError(error instanceof Error ? error.message : "Không lưu được chuyến đi offline.");
    } finally {
      setSavingOffline(false);
    }
  };

  useEffect(() => {
    const changed = () => {
      setQueueRevision((value) => value + 1);
      if (navigator.onLine) void refresh();
    };
    const reconnected = () => {
      setOnline(true);
      void refresh();
    };
    const disconnected = () => setOnline(false);
    window.addEventListener(OUTBOX_CHANGED, changed);
    window.addEventListener("online", reconnected);
    window.addEventListener("offline", disconnected);
    return () => {
      window.removeEventListener(OUTBOX_CHANGED, changed);
      window.removeEventListener("online", reconnected);
      window.removeEventListener("offline", disconnected);
    };
  }, [refresh]);

  if (state === "missing") {
    return (
      <FullMessage
        title="Không tìm thấy chuyến đi"
        text="Chuyến đi có thể đã bị xóa, hoặc liên kết không đúng."
        action={<Button onClick={() => navigate("/trips")}>Xem danh sách chuyến đi</Button>}
      />
    );
  }
  if (state === "error") {
    return (
      <FullMessage
        title="Không thể tải chuyến đi"
        text="Không kết nối được máy chủ. Hãy kiểm tra mạng rồi thử lại."
        action={<Button onClick={() => void refresh()}>Thử lại</Button>}
      />
    );
  }
  if (!detail) return <Spinner label="Đang tải chuyến đi..." />;

  const { trip } = detail;
  // Older offline-cache entries predate group trips. Normalize them before
  // the first render so opening a trip cannot crash while fresh data loads.
  const normalizedDetail: TripDetail = {
    ...detail,
    current_user_id: detail.current_user_id ?? "",
    role: detail.role ?? trip.role ?? "owner",
    members: detail.members ?? [],
    plan_suggestions: detail.plan_suggestions ?? [],
    polls: detail.polls ?? [],
    invite: detail.invite ?? null,
    invite_responses: detail.invite_responses ?? [],
    expense_balances: detail.expense_balances ?? [],
    settlements: detail.settlements ?? [],
  };

  const handleFollow = async () => {
    try {
      await apiToggleFollow(trip);
      await refresh();
    } catch (exc) {
      if (exc instanceof OfflineQueuedError) await refresh();
    }
  };

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center gap-2 border-b border-blue-100 bg-white px-3 py-2.5">
        <button onClick={() => navigate("/trips")} aria-label="Quay lại danh sách chuyến đi" className="rounded-full p-2 text-gray-500 hover:bg-blue-50 hover:text-primary">
          <ArrowLeft className="size-5" />
        </button>
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-sm font-semibold text-primary-dark">{trip.title}</h1>
          <p className="flex items-center gap-1 text-xs text-gray-500">
            <MapPin className="size-3" /> {trip.destination ?? "Chưa rõ điểm đến"} · {statusLabel(trip.status)}
          </p>
        </div>
        {normalizedDetail.role === "owner" && (
          <button
            onClick={() => void handleFollow()}
            aria-label={trip.followed ? "Bỏ theo dõi chuyến đi" : "Theo dõi chuyến đi"}
            className="rounded-full p-2 hover:bg-blue-50"
          >
            <Star className={`size-5 ${trip.followed ? "fill-amber-400 text-amber-400" : "text-gray-300"}`} />
          </button>
        )}
        <Button size="sm" variant="secondary" icon={<MessageCircle className="size-3.5" />} onClick={() => navigate(`/chat/${trip.id}`)}>
          Hỏi trợ lý
        </Button>
      </header>

      <TabBar tab={tab} onChange={setTab} expenseCount={normalizedDetail.expenses.length} />
      {!online && <p className="bg-blue-50 px-4 py-1.5 text-xs text-primary-dark">Đang xem bản đã lưu trên thiết bị. Ghi chú chi phí sẽ đồng bộ khi có mạng.</p>}

      <main className="flex-1 overflow-y-auto px-4 py-4">
        {tab === "overview" && <OverviewTab detail={normalizedDetail} onRefresh={refresh} />}
        {tab === "itinerary" && (
          <>
            <Card>
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-sm font-semibold text-gray-900">Lịch trình offline</p>
                  <p className="mt-1 text-xs text-gray-500">
                    {offlineTrip
                      ? `Đã lưu trên thiết bị lúc ${new Date(offlineTrip.savedAt).toLocaleString("vi-VN")}.`
                      : "Lưu lịch trình đã chốt và cung đường trước khi khởi hành."}
                  </p>
                </div>
                {online && <Button size="sm" loading={savingOffline} icon={<Download className="size-3.5" />} onClick={() => void saveForOffline()}>Lưu offline</Button>}
              </div>
              {!online && <p className="mt-2 text-xs text-amber-700">Bản đồ offline hiển thị tuyến và các điểm đã lưu; nền bản đồ cần internet.</p>}
              {offlineError && <p role="alert" className="mt-2 text-xs text-red-600">{offlineError}</p>}
            </Card>
            <ItineraryTab detail={normalizedDetail} onRefresh={refresh} offlineTrip={offlineTrip} online={online} />
          </>
        )}
        {tab === "costs" && <CostsTabWrapper detail={normalizedDetail} onRefresh={refresh} />}
      </main>
    </div>
  );
}

function FullMessage({ title, text, action }: { title: string; text: string; action: React.ReactNode }) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
      <h1 className="text-lg font-bold text-primary-dark">{title}</h1>
      <p className="max-w-xs text-sm text-gray-500">{text}</p>
      {action}
    </div>
  );
}

function TabBar({ tab, onChange, expenseCount }: { tab: Tab; onChange: (t: Tab) => void; expenseCount: number }) {
  const tabs: { id: Tab; label: string }[] = [
    { id: "overview", label: "Tổng quan" },
    { id: "itinerary", label: "Lịch trình" },
    { id: "costs", label: `Chi phí${expenseCount ? ` (${expenseCount})` : ""}` },
  ];
  return (
    <nav className="flex border-b border-blue-100 bg-white">
      {tabs.map((t) => (
        <button
          key={t.id}
          onClick={() => onChange(t.id)}
          aria-current={tab === t.id ? "page" : undefined}
          className={`flex-1 py-2.5 text-xs font-medium ${
            tab === t.id ? "border-b-2 border-primary text-primary" : "text-gray-500 hover:text-gray-700"
          }`}
        >
          {t.label}
        </button>
      ))}
    </nav>
  );
}

function OverviewTab({ detail, onRefresh }: { detail: TripDetail; onRefresh: () => Promise<void> }) {
  const { trip } = detail;
  return (
    <div className="space-y-3">
      <Card title="Thông tin chuyến đi">
        <dl className="space-y-2 text-sm">
          <Row label="Điểm đến" value={trip.destination ?? "Chưa rõ"} />
          <Row label="Thời gian" value={trip.start_date ? `${trip.start_date} → ${trip.end_date ?? "?"}` : "Chưa chọn"} />
          <Row label="Ngân sách" value={trip.budget != null ? formatVnd(trip.budget) : "Chưa đặt"} />
          <Row label="Đã chi" value={formatVnd(detail.total_spent)} />
          <Row label="Vai trò" value={detail.role === "owner" ? "Trưởng nhóm" : "Thành viên"} />
          <Row label="Trạng thái" value={statusLabel(trip.status)} />
          <Row label="Ghi chú" value={trip.notes || "-"} />
        </dl>
        <Button size="sm" variant="secondary" className="mt-4" onClick={() => void onRefresh()}>
          Làm mới từ máy chủ
        </Button>
      </Card>
      <TripGroupCard detail={detail} onRefresh={onRefresh} />
    </div>
  );
}

function TripGroupCard({ detail, onRefresh }: { detail: TripDetail; onRefresh: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [invite, setInvite] = useState<TripInvite | null>(detail.invite);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => setInvite(detail.invite), [detail.invite]);

  const createInvite = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const created = await apiCreateTripInvite(detail.trip.id);
      setInvite(created);
      await onRefresh();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Không tạo được mã mời.");
    } finally {
      setBusy(false);
    }
  };

  const copyInvite = async () => {
    if (!invite) return;
    const link = `${window.location.origin}/join/${invite.code}`;
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setError(`Không sao chép tự động được. Link: ${link}`);
    }
  };

  const removeMember = async (userId: string) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await apiRemoveTripMember(detail.trip.id, userId);
      await onRefresh();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Không xóa được thành viên.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title="Nhóm chuyến đi">
      <div className="mb-3 flex items-center gap-2 text-xs text-gray-500">
        <Users className="size-4 text-primary" />
        <span>{detail.members.length} người · Mọi thành viên có thể gợi ý lịch trình và ghi chi phí.</span>
      </div>
      <ul className="divide-y divide-blue-50">
        {detail.members.map((member) => (
          <li key={member.user_id} className="flex items-center gap-2 py-2">
            <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-blue-50 text-xs font-semibold uppercase text-primary">
              {member.email.slice(0, 1)}
            </span>
            <span className="min-w-0 flex-1 truncate text-sm text-gray-800">{member.email}</span>
            <span className="rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-primary-dark">
              {member.role === "owner" ? "Trưởng nhóm" : "Thành viên"}
            </span>
            {detail.role === "owner" && member.role !== "owner" && (
              <button
                type="button"
                disabled={busy}
                aria-label={`Xóa ${member.email} khỏi chuyến đi`}
                onClick={() => void removeMember(member.user_id)}
                className="rounded-full p-1.5 text-gray-400 hover:bg-red-50 hover:text-red-600 disabled:opacity-50"
              >
                <Trash2 className="size-4" />
              </button>
            )}
          </li>
        ))}
      </ul>
      {detail.role === "owner" && (
        <div className="mt-3 rounded-xl bg-blue-50 p-3">
          {invite ? (
            <div className="flex items-center gap-2">
              <div className="min-w-0 flex-1">
                <p className="text-[11px] text-gray-500">Mã mời</p>
                <p className="font-mono text-lg font-bold tracking-widest text-primary-dark">{invite.code}</p>
              </div>
              <Button size="sm" variant="secondary" icon={copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />} onClick={() => void copyInvite()}>
                {copied ? "Đã sao chép" : "Sao chép link"}
              </Button>
            </div>
          ) : (
            <Button size="sm" loading={busy} icon={<Share2 className="size-3.5" />} onClick={() => void createInvite()}>
              Tạo link và mã mời
            </Button>
          )}
          <p className="mt-2 text-[11px] text-gray-500">Thành viên mở link hoặc nhập mã, sau đó tự chấp nhận hoặc từ chối.</p>
        </div>
      )}
      {detail.role === "owner" && detail.invite_responses.length > 0 && (
        <ul className="mt-2 space-y-1 text-xs">
          {detail.invite_responses.map((response) => (
            <li key={`${response.email}-${response.responded_at}`} className="flex justify-between gap-2 text-gray-600">
              <span className="truncate">{response.email}</span>
              <span className={response.status === "accepted" ? "text-emerald-600" : "text-red-500"}>
                {response.status === "accepted" ? "Đã chấp nhận" : "Đã từ chối"}
              </span>
            </li>
          ))}
        </ul>
      )}
      {error && <p role="alert" className="mt-2 text-xs font-medium text-red-600">{error}</p>}
    </Card>
  );
}

function ItineraryTab({ detail, onRefresh, offlineTrip, online }: {
  detail: TripDetail; onRefresh: () => Promise<void>; offlineTrip: OfflineTrip | null; online: boolean;
}) {
  const navigate = useNavigate();
  const [routePlan, setRoutePlan] = useState<RoutePlan | null | "loading">(() => offlineTrip?.routePlan ?? cachedRoutePlan(detail.trip.id) ?? "loading");
  const [finalizing, setFinalizing] = useState<string | null>(null);
  const [finalizeError, setFinalizeError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setRoutePlan(offlineTrip?.routePlan ?? cachedRoutePlan(detail.trip.id) ?? (online ? "loading" : null));
    if (!online) return;
    fetchRoutePlan(detail.trip.id)
      .then((rp) => {
        if (!cancelled) setRoutePlan(rp);
      })
      .catch(() => {
        if (!cancelled) setRoutePlan(offlineTrip?.routePlan ?? cachedRoutePlan(detail.trip.id));
      });
    return () => {
      cancelled = true;
    };
  }, [detail.trip.id, offlineTrip?.routePlan, online]);

  if (routePlan === "loading") return <Spinner label="Đang tải lịch trình..." />;

  const finalize = async (planId: string) => {
    setFinalizing(planId);
    setFinalizeError(null);
    try {
      await apiFinalizeTripPlan(detail.trip.id, planId);
      await onRefresh();
    } catch (exc) {
      setFinalizeError(exc instanceof Error ? exc.message : "Không chốt được lịch trình.");
    } finally {
      setFinalizing(null);
    }
  };

  const chatPlan = detail.latest_plan;

  return (
    <div className="space-y-3">
      <Card>
        <p className="text-xs text-gray-500">
          Mỗi thành viên có thể nhờ trợ lý tạo một phương án. Trưởng nhóm sẽ chọn phương án chính thức cho cả nhóm.
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <Button size="sm" icon={<MessageCircle className="size-3.5" />} onClick={() => navigate(`/chat/${detail.trip.id}`)}>
            Gợi ý lịch trình
          </Button>
          {detail.role === "owner" && (
            <Button size="sm" variant="secondary" icon={<Map className="size-3.5" />} onClick={() => navigate(`/planner/${detail.trip.id}`)}>
              Vẽ lộ trình
            </Button>
          )}
        </div>
      </Card>
      <PollsCard detail={detail} onRefresh={onRefresh} />
      {routePlan && <RoutePlanCard plan={routePlan} tripId={detail.trip.id} canEdit={detail.role === "owner"} online={online} />}
      {chatPlan && (
        <>
          <h3 className="flex items-center gap-1.5 pt-1 text-xs font-semibold uppercase tracking-wide text-emerald-600">
            <CheckCircle2 className="size-4" /> Lịch trình trưởng nhóm đã chốt
          </h3>
          <ChatPlanCard plan={chatPlan} tripId={detail.trip.id} dayRoutes={offlineTrip?.finalizedPlanId === detail.trip.final_plan_id ? offlineTrip.dayRoutes : {}} online={online} />
        </>
      )}
      {!chatPlan && (
        <Card>
          <p className="text-xs text-gray-500">Trưởng nhóm chưa chốt lịch trình chính thức.</p>
        </Card>
      )}
      <Card title={`Các phương án (${detail.plan_suggestions.length})`}>
        {detail.plan_suggestions.length === 0 ? (
          <p className="text-xs text-gray-500">Chưa có thành viên nào gửi phương án.</p>
        ) : (
          <ul className="space-y-2">
            {detail.plan_suggestions.map((proposal) => (
              <li key={proposal.id} className="rounded-xl border border-blue-100 p-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-semibold text-gray-900">{proposal.payload.title}</p>
                    <p className="text-xs text-gray-500">
                      {proposal.author_email || "Thành viên"} · {proposal.payload.days.length} ngày
                    </p>
                  </div>
                  {proposal.status === "finalized" ? (
                    <span className="shrink-0 rounded-full bg-emerald-50 px-2 py-1 text-[11px] font-medium text-emerald-700">Đã chốt</span>
                  ) : detail.role === "owner" ? (
                    <Button size="sm" loading={finalizing === proposal.id} disabled={finalizing !== null} onClick={() => void finalize(proposal.id)}>
                      Chốt phương án
                    </Button>
                  ) : (
                    <span className="shrink-0 rounded-full bg-amber-50 px-2 py-1 text-[11px] font-medium text-amber-700">Đề xuất</span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
        {finalizeError && <p role="alert" className="mt-2 text-xs font-medium text-red-600">{finalizeError}</p>}
      </Card>
    </div>
  );
}

function PollsCard({ detail, onRefresh }: { detail: TripDetail; onRefresh: () => Promise<void> }) {
  const [creating, setCreating] = useState(false);
  const [kind, setKind] = useState<"destination" | "itinerary">("destination");
  const [title, setTitle] = useState("");
  const [optionsText, setOptionsText] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const createPoll = async () => {
    const options = kind === "itinerary"
      ? detail.plan_suggestions.map((plan) => ({
          label: plan.payload.title,
          plan_id: plan.id,
        }))
      : optionsText.split("\n").map((value) => value.trim()).filter(Boolean).map((label) => ({ label }));
    if (!title.trim() || options.length < 2) {
      setError(kind === "itinerary" ? "Cần ít nhất 2 phương án lịch trình." : "Nhập tiêu đề và ít nhất 2 lựa chọn, mỗi lựa chọn một dòng.");
      return;
    }
    setBusy("create");
    setError(null);
    try {
      await apiCreatePoll(detail.trip.id, { title: title.trim(), kind, options });
      setCreating(false);
      setTitle("");
      setOptionsText("");
      await onRefresh();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Không tạo được bình chọn.");
    } finally {
      setBusy(null);
    }
  };

  const vote = async (pollId: string, optionId: string) => {
    setBusy(`vote:${pollId}`);
    setError(null);
    try {
      await apiVotePoll(pollId, optionId);
      await onRefresh();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Không ghi nhận được bình chọn.");
    } finally {
      setBusy(null);
    }
  };

  const close = async (pollId: string, optionId: string) => {
    setBusy(`close:${pollId}`);
    setError(null);
    try {
      await apiClosePoll(pollId, optionId);
      await onRefresh();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Không chốt được bình chọn.");
    } finally {
      setBusy(null);
    }
  };

  return (
    <Card title="Bình chọn của nhóm" action={detail.role === "owner" ? (
      <Button size="sm" variant="secondary" icon={<Vote className="size-3.5" />} onClick={() => setCreating((value) => !value)}>
        Tạo vote
      </Button>
    ) : undefined}>
      {creating && (
        <div className="mb-3 space-y-2 rounded-xl bg-blue-50 p-3">
          <div className="grid grid-cols-2 gap-2">
            <select value={kind} onChange={(event) => setKind(event.target.value as typeof kind)} className="rounded-lg border border-blue-200 bg-white px-2 py-2 text-sm">
              <option value="destination">Địa điểm</option>
              <option value="itinerary">Lịch trình</option>
            </select>
            <input value={title} onChange={(event) => setTitle(event.target.value)} placeholder="Câu hỏi bình chọn" className="rounded-lg border border-blue-200 px-3 py-2 text-sm outline-none focus:border-primary" />
          </div>
          {kind === "destination" ? (
            <textarea value={optionsText} onChange={(event) => setOptionsText(event.target.value)} rows={3} placeholder={"Tràng An\nTam Cốc\nBái Đính"} className="w-full resize-none rounded-lg border border-blue-200 px-3 py-2 text-sm outline-none focus:border-primary" />
          ) : (
            <p className="text-xs text-gray-500">Sẽ đưa {detail.plan_suggestions.length} phương án lịch trình hiện có vào bình chọn.</p>
          )}
          <div className="flex justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={() => setCreating(false)}>Hủy</Button>
            <Button size="sm" loading={busy === "create"} onClick={() => void createPoll()}>Tạo bình chọn</Button>
          </div>
        </div>
      )}
      {detail.polls.length === 0 ? (
        <p className="text-xs text-gray-500">Chưa có bình chọn nào.</p>
      ) : (
        <div className="space-y-3">
          {detail.polls.map((poll) => (
            <div key={poll.id} className="rounded-xl border border-blue-100 p-3">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <p className="text-sm font-semibold text-gray-900">{poll.title}</p>
                  <p className="text-[11px] text-gray-400">{poll.kind === "itinerary" ? "Lịch trình" : "Địa điểm"} · {poll.status === "open" ? "Đang mở" : "Đã chốt"}</p>
                </div>
                {poll.status === "closed" && <CheckCircle2 className="size-5 text-emerald-500" />}
              </div>
              <ul className="mt-2 space-y-1.5">
                {poll.options.map((option) => {
                  const selected = poll.selected_option_id === option.id;
                  const mine = poll.my_option_id === option.id;
                  return (
                    <li key={option.id} className={`flex items-center gap-2 rounded-lg border px-2.5 py-2 ${selected ? "border-emerald-300 bg-emerald-50" : mine ? "border-primary bg-blue-50" : "border-gray-100"}`}>
                      <button type="button" disabled={poll.status !== "open" || busy !== null} onClick={() => void vote(poll.id, option.id)} className="min-w-0 flex-1 text-left disabled:cursor-default">
                        <span className="block truncate text-sm font-medium text-gray-800">{option.label}</span>
                        <span className="text-[11px] text-gray-400">{option.vote_count} phiếu{mine ? " · Bạn đã chọn" : ""}</span>
                      </button>
                      {detail.role === "owner" && poll.status === "open" && (
                        <Button size="sm" variant="ghost" loading={busy === `close:${poll.id}`} onClick={() => void close(poll.id, option.id)}>
                          Chốt
                        </Button>
                      )}
                      {selected && <span className="text-[11px] font-semibold text-emerald-700">Đã chọn</span>}
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </div>
      )}
      {error && <p role="alert" className="mt-2 text-xs font-medium text-red-600">{error}</p>}
    </Card>
  );
}

/** The route the user drew on the Map planner. */
function RoutePlanCard({ plan, tripId, canEdit, online }: { plan: RoutePlan; tripId: string; canEdit: boolean; online: boolean }) {
  const navigate = useNavigate();
  const points = [plan.origin, ...plan.stops, plan.destination]
    .filter((p): p is NonNullable<typeof p> => p !== null)
    .map((p) => ({ name: p.name, lat: p.lat, lon: p.lon }));

  return (
    <Card title="Lộ trình trên bản đồ">
      <p className="text-sm text-gray-800">
        <span className="font-medium">{plan.origin?.name ?? "Chưa rõ điểm đi"}</span>
        <span className="mx-1.5 text-gray-400">→</span>
        <span className="font-medium">{plan.destination?.name ?? "Chưa rõ điểm đến"}</span>
      </p>
      {plan.total_distance_km != null && (
        <p className="mt-0.5 text-xs text-gray-500">
          {Math.round(plan.total_distance_km)} km
          {plan.total_duration_min != null
            ? ` · ~${formatDuration(plan.total_duration_min)}`
            : ""}
          {plan.geometry_source === "straight_line" ? " · ước lượng đường thẳng" : ""}
        </p>
      )}
      {plan.stops.length > 0 && (
        <ol className="mt-2 space-y-1.5">
          {plan.stops.map((stop, i) => (
            <li key={stop.id} className="flex items-start gap-2 text-sm">
              <span className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-bold text-white">
                {i + 1}
              </span>
              <span className="font-medium text-gray-900">{stop.name}</span>
            </li>
          ))}
        </ol>
      )}
      {points.length >= 2 && (
        <div className="mt-3">
          <TripMap points={points} geometry={plan.geometry} geometrySource={plan.geometry_source} offline={!online} />
        </div>
      )}
      {canEdit && (
        <Button
          size="sm"
          variant="secondary"
          className="mt-3"
          onClick={() => navigate(`/planner/${tripId}`)}
          icon={<Map className="size-3.5" />}
        >
          Mở trong trình lập kế hoạch
        </Button>
      )}
    </Card>
  );
}

function ChatPlanCard({ plan, tripId, dayRoutes, online }: {
  plan: NonNullable<TripDetail["latest_plan"]>; tripId: string;
  dayRoutes: OfflineTrip["dayRoutes"]; online: boolean;
}) {
  const navigate = useNavigate();

  return (
    <div className="space-y-3">
      {plan.days.map((day, index) => (
        <Card key={day.date} title={`${day.date}${day.title ? ` · ${day.title}` : ""}`}>
          {day.notes && <p className="mb-2 text-xs text-gray-500">{day.notes}</p>}
          <ol className="space-y-1.5">
            {day.stops.map((stop) => (
              <li key={stop.name} className="flex items-start gap-2 text-sm">
                <span className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-bold text-white">
                  {stop.order}
                </span>
                <span>
                  <span className="font-medium text-gray-900">{stop.name}</span>
                  <span className="ml-1 text-xs text-gray-500">~{stop.suggested_duration_hours} giờ</span>
                  {stop.description && <p className="text-xs text-gray-500">{stop.description}</p>}
                </span>
              </li>
            ))}
          </ol>
          {(() => {
            const points = day.stops
              .filter((stop) => stop.lat != null && stop.lon != null)
              .map((stop) => ({ name: stop.name, lat: stop.lat as number, lon: stop.lon as number }));
            if (points.length < 2) return null;
            const route = dayRoutes[String(index)];
            return (
              <div className="mt-3">
                <TripMap points={points} geometry={route?.geometry ?? points.map((point): LatLon => [point.lat, point.lon])}
                  geometrySource={route?.geometry_source ?? "straight_line"} offline={!online} />
                <p className="mt-1 text-[11px] text-gray-500">
                  {route?.geometry_source === "osrm" ? "Cung đường đã lưu trên thiết bị" : "Đường nối các điểm chỉ là ước lượng; hãy lưu lại khi có mạng để tải cung đường."}
                </p>
              </div>
            );
          })()}
        </Card>
      ))}
      {online && <Button size="sm" variant="secondary" onClick={() => navigate(`/planner/${tripId}`)} icon={<Map className="size-3.5" />}>Mở trong trình lập kế hoạch</Button>}
      {plan.tips.length > 0 && (
        <Card title="Mẹo hay">
          <ul className="list-inside list-disc space-y-1 text-xs text-gray-600">
            {plan.tips.map((tip, i) => (
              <li key={i}>{tip}</li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

function formatDuration(minutes: number): string {
  const rounded = Math.round(minutes);
  if (rounded < 60) return `${rounded} phút`;
  return `${Math.floor(rounded / 60)} giờ ${rounded % 60} phút`;
}

function CostsTabWrapper({ detail, onRefresh }: { detail: TripDetail; onRefresh: () => Promise<void> }) {
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ExpenseRow | null>(null);
  const [pendingDelete, setPendingDelete] = useState<ExpenseRow | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const { rows: expenses, pending } = projectedExpenses(detail.trip.id, detail.expenses);
  const totalsByLocation: Record<string, number> = {};
  for (const expense of expenses) {
    const location = expense.location || "unassigned";
    totalsByLocation[location] = (totalsByLocation[location] ?? 0) + expense.amount;
  }
  const totalSpent = expenses.reduce((sum, expense) => sum + expense.amount, 0);

  const submitExpense = async (values: ExpenseFormValues) => {
    const payload = {
      location: values.location.trim(),
      description: values.description.trim(),
      amount: Number(values.amount),
      category: values.category,
      spent_at: values.spent_at || null,
      payer_user_id: values.payer_user_id,
      participant_user_ids: values.participant_user_ids,
    };
    try {
      if (editing) await apiUpdateExpense(editing.id, payload);
      else await apiAddExpense(detail.trip.id, payload);
      await onRefresh();
    } catch (exc) {
      if (!(exc instanceof OfflineQueuedError)) throw exc;
      // The queued note is visible immediately; the modal may close normally.
    }
  };

  const confirmDelete = async () => {
    if (!pendingDelete) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await apiDeleteExpense(pendingDelete.id);
      await onRefresh();
      setPendingDelete(null);
    } catch (exc) {
      if (exc instanceof OfflineQueuedError) {
        setPendingDelete(null);
      } else {
        setDeleteError(exc instanceof Error ? exc.message : "Không xóa được ghi chú chi phí.");
      }
    } finally {
      setDeleting(false);
    }
  };

  return (
    <>
      <ExpensesTab
        expenses={expenses}
        totalsByLocation={totalsByLocation}
        totalSpent={totalSpent}
        balances={detail.expense_balances}
        settlements={detail.settlements}
        budget={detail.trip.budget}
        pendingOffline={pending}
        onAdd={() => {
          setEditing(null);
          setModalOpen(true);
        }}
        onEdit={(expense) => {
          setEditing(expense);
          setModalOpen(true);
        }}
        onDelete={setPendingDelete}
      />
      <button
        aria-label="Thêm ghi chú chi phí"
        onClick={() => {
          setEditing(null);
          setModalOpen(true);
        }}
        className="absolute bottom-20 right-5 z-10 rounded-full bg-primary p-4 text-white shadow-lg shadow-primary/30 active:scale-95"
      >
        <Plus className="size-6" />
      </button>
      <ExpenseModal
        open={modalOpen}
        tripId={detail.trip.id}
        expense={editing}
        knownLocations={Object.keys(detail.totals_by_location)}
        members={detail.members}
        defaultPayerUserId={detail.current_user_id}
        onClose={() => {
          setModalOpen(false);
          setEditing(null);
        }}
        onSubmit={submitExpense}
      />
      <Modal
        open={pendingDelete !== null}
        title="Xóa ghi chú chi phí?"
        onClose={() => {
          if (!deleting) setPendingDelete(null);
        }}
      >
        {pendingDelete && (
          <p className="text-sm text-gray-600">
            Ghi chú “{pendingDelete.description || pendingDelete.category}” (
            {formatVnd(pendingDelete.amount)}) sẽ bị xóa vĩnh viễn.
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
            Xóa
          </Button>
        </div>
      </Modal>
    </>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="shrink-0 text-gray-500">{label}</dt>
      <dd className="text-right font-medium text-gray-900">{value}</dd>
    </div>
  );
}
