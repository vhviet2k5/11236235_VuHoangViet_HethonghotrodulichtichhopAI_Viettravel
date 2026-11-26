import { useLocation, useParams } from "react-router-dom";
import { ArrowLeft } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { ChatWindow } from "../components/chat/ChatWindow";

export function ChatPage() {
  const { tripId } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const seedMessage = (location.state as { seedMessage?: string } | null)?.seedMessage ?? null;

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center gap-2 border-b border-blue-100 bg-white px-3 py-2.5">
        <button
          onClick={() => navigate("/")}
          aria-label="Về trang chủ"
          className="rounded-full p-2 text-gray-500 hover:bg-blue-50 hover:text-primary"
        >
          <ArrowLeft className="size-5" />
        </button>
        <div>
          <h1 className="text-sm font-semibold text-primary-dark">Trợ lý VietTravel</h1>
          <p className="text-xs text-gray-400">Thời tiết · đông đúc · lộ trình · kế hoạch</p>
        </div>
      </header>
      <ChatWindow key={tripId ?? "main"} tripId={tripId ?? null} seedMessage={seedMessage} />
    </div>
  );
}
