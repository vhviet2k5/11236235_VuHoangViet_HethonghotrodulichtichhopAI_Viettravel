import { useEffect, useState } from "react";
import { CloudOff, RefreshCcw } from "lucide-react";
import { flushOutbox, loadOutbox } from "../../lib/offline";

/** Fixed banner: shows offline state / pending offline mutations. */
export function SyncIndicator({ onChanged }: { onChanged?: () => void }) {
  const [online, setOnline] = useState(navigator.onLine);
  const [pending, setPending] = useState(loadOutbox().length);
  const [failed, setFailed] = useState(
    loadOutbox().filter((e) => (e.attempts ?? 0) > 0).length
  );

  const recount = () => {
    const box = loadOutbox();
    setPending(box.length);
    setFailed(box.filter((e) => (e.attempts ?? 0) > 0).length);
  };

  useEffect(() => {
    const goOnline = () => {
      setOnline(true);
      void flushOutbox().then((left) => {
        recount();
        if (left < pending) onChanged?.();
      });
    };
    const goOffline = () => setOnline(false);
    window.addEventListener("online", goOnline);
    window.addEventListener("offline", goOffline);
    const timer = window.setInterval(recount, 2000);
    const retryTimer = window.setInterval(() => {
      if (navigator.onLine && loadOutbox().length) void flushOutbox().then(recount);
    }, 30000);
    return () => {
      window.removeEventListener("online", goOnline);
      window.removeEventListener("offline", goOffline);
      window.clearInterval(timer);
      window.clearInterval(retryTimer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const retry = async () => {
    const left = await flushOutbox();
    recount();
    if (left < pending) onChanged?.();
  };

  if (online && !pending) return null;
  return (
    <div
      className={`flex items-center justify-center gap-2 px-3 py-1 text-xs font-medium ${
        online ? "bg-amber-50 text-amber-700" : "bg-blue-50 text-primary"
      }`}
    >
      {online ? (
        <>
          {pending} thay đổi đang chờ đồng bộ{failed > 0 ? ` (${failed} gặp lỗi)` : ""}
          <button aria-label="Thử đồng bộ ngay" onClick={() => void retry()} className="rounded-full p-0.5 hover:bg-amber-100">
            <RefreshCcw className="size-3" />
          </button>
        </>
      ) : (
        <>
          <CloudOff className="size-3" /> Chế độ ngoại tuyến{pending ? ` - ${pending} thay đổi đang chờ` : ""}
        </>
      )}
    </div>
  );
}
