import { useEffect, useState } from "react";
import { Check, MapPin, Users, X } from "lucide-react";
import { useNavigate, useParams } from "react-router-dom";
import { Button, Card, Spinner } from "../components/ui";
import {
  apiPreviewTripInvite,
  apiRespondTripInvite,
  type TripInvitePreview,
} from "../lib/api";

export function JoinTripPage() {
  const { code = "" } = useParams();
  const navigate = useNavigate();
  const [invite, setInvite] = useState<TripInvitePreview | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    apiPreviewTripInvite(code.trim())
      .then(setInvite)
      .catch((err) => setError(err instanceof Error ? err.message : "Mã mời không hợp lệ."))
      .finally(() => setLoading(false));
  }, [code]);

  const respond = async (accept: boolean) => {
    setBusy(true);
    setError(null);
    try {
      const result = await apiRespondTripInvite(code, accept);
      if (accept) navigate(`/trips/${result.trip_id}`, { replace: true });
      else setInvite((current) => current ? { ...current, response_status: "declined" } : current);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không xử lý được lời mời.");
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <Spinner label="Đang kiểm tra lời mời..." />;

  return (
    <div className="flex h-full flex-col items-center justify-center bg-blue-50/40 px-5">
      <Card className="w-full max-w-md">
        {invite ? (
          <div className="text-center">
            <span className="mx-auto flex size-12 items-center justify-center rounded-full bg-blue-50 text-primary">
              <Users className="size-6" />
            </span>
            <h1 className="mt-3 text-lg font-bold text-gray-900">Lời mời tham gia chuyến đi</h1>
            <p className="mt-2 text-base font-semibold text-primary-dark">{invite.title}</p>
            <p className="mt-1 flex items-center justify-center gap-1 text-sm text-gray-500">
              <MapPin className="size-4" /> {invite.destination || "Chưa chọn điểm đến"}
            </p>
            <p className="mt-2 text-xs text-gray-400">Trưởng nhóm: {invite.owner_email}</p>
            {invite.response_status === "declined" ? (
              <>
                <p className="mt-4 rounded-xl bg-gray-100 px-3 py-2 text-sm text-gray-600">Bạn đã từ chối lời mời này.</p>
                <Button className="mt-3" variant="secondary" onClick={() => navigate("/trips")}>Về danh sách chuyến đi</Button>
              </>
            ) : (
              <div className="mt-5 grid grid-cols-2 gap-2">
                <Button variant="ghost" icon={<X className="size-4" />} disabled={busy} onClick={() => void respond(false)}>
                  Từ chối
                </Button>
                <Button icon={<Check className="size-4" />} loading={busy} onClick={() => void respond(true)}>
                  Chấp nhận
                </Button>
              </div>
            )}
          </div>
        ) : (
          <div className="text-center">
            <h1 className="text-lg font-bold text-gray-900">Không mở được lời mời</h1>
            <p className="mt-2 text-sm text-gray-500">{error || "Mã mời không hợp lệ hoặc đã hết hạn."}</p>
            <Button className="mt-4" onClick={() => navigate("/trips")}>Về danh sách chuyến đi</Button>
          </div>
        )}
        {invite && error && <p role="alert" className="mt-3 text-center text-xs font-medium text-red-600">{error}</p>}
      </Card>
    </div>
  );
}
