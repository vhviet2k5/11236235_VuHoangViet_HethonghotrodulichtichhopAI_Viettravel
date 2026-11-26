import { Compass } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { Button } from "../components/ui";

export function NotFoundPage() {
  const navigate = useNavigate();
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
      <span className="flex size-14 items-center justify-center rounded-2xl bg-surface">
        <Compass className="size-7 text-primary" />
      </span>
      <h1 className="text-lg font-bold text-primary-dark">Không tìm thấy trang</h1>
      <p className="max-w-xs text-sm text-gray-500">
        Đường dẫn không tồn tại hoặc đã bị thay đổi. Hãy quay về trang chủ để tiếp tục lập kế hoạch.
      </p>
      <Button className="mt-2" onClick={() => navigate("/")}>
        Về trang chủ
      </Button>
    </div>
  );
}
