import { ShieldX } from "lucide-react";
import { Link, Outlet } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";

/** UI boundary; the API independently checks the role on every admin route. */
export function AdminGuard() {
  const { user } = useAuth();
  if (user?.is_admin) return <Outlet />;
  return (
    <main className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
      <ShieldX className="size-10 text-gray-400" />
      <h1 className="text-lg font-semibold text-gray-900">Khu vực dành cho quản trị viên</h1>
      <p className="max-w-sm text-sm text-gray-500">Tài khoản này không có quyền thêm địa điểm, tải ảnh hoặc thay đổi dữ liệu chung.</p>
      <Link to="/" className="rounded-xl bg-primary px-4 py-2 text-sm font-medium text-white">Về ứng dụng</Link>
    </main>
  );
}
