import { useState } from "react";
import { LogOut, MessageCircle, Plane, Shield } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { Button, Modal, Tooltip } from "../ui";
import { useAuth } from "../../context/AuthContext";

export function AppBar({ title }: { title?: string }) {
  const { user, signOut } = useAuth();
  const navigate = useNavigate();
  const [confirming, setConfirming] = useState(false);
  const [signingOut, setSigningOut] = useState(false);

  const email = user?.email ?? "";

  const handleSignOut = async () => {
    setSigningOut(true);
    try {
      await signOut();
      navigate("/login");
    } finally {
      setSigningOut(false);
      setConfirming(false);
    }
  };

  return (
    <header className="flex items-center justify-between border-b border-blue-100 bg-white px-4 py-3">
      <div className="flex items-center gap-2">
        <span className="flex size-8 items-center justify-center rounded-xl bg-primary text-white">
          <Plane className="size-4" />
        </span>
        <h1 className="text-base font-bold text-primary-dark">{title ?? "VietTravel"}</h1>
      </div>
      <div className="flex items-center gap-1">
        {user?.is_admin && (
          <Tooltip label="Quản trị địa điểm">
            <button
              onClick={() => navigate("/admin")}
              aria-label="Quản trị địa điểm"
              className="rounded-full p-2 text-gray-400 hover:bg-blue-50 hover:text-primary"
            >
              <Shield className="size-5" />
            </button>
          </Tooltip>
        )}
        <Tooltip label="Trò chuyện với trợ lý">
          <button
            onClick={() => navigate("/chat")}
            aria-label="Trò chuyện với trợ lý"
            className="rounded-full p-2 text-gray-400 hover:bg-blue-50 hover:text-primary"
          >
            <MessageCircle className="size-5" />
          </button>
        </Tooltip>
        {email && (
          <Tooltip label={`Đăng xuất (${email})`}>
            <button
              onClick={() => setConfirming(true)}
              aria-label="Đăng xuất"
              className="rounded-full p-2 text-gray-400 hover:bg-blue-50 hover:text-primary"
            >
              <LogOut className="size-5" />
            </button>
          </Tooltip>
        )}
      </div>
      <Modal open={confirming} title="Đăng xuất?" onClose={() => setConfirming(false)}>
        <p className="text-sm text-gray-600">Kế hoạch đã lưu vẫn còn trên máy chủ. Đăng xuất lại bất cứ lúc nào cũng được.</p>
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setConfirming(false)}>
            Ở lại
          </Button>
          <Button variant="danger" loading={signingOut} onClick={() => void handleSignOut()}>
            Đăng xuất
          </Button>
        </div>
      </Modal>
    </header>
  );
}
