import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { Plane } from "lucide-react";
import { Button, Input } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { apiLogin, setToken } from "../lib/auth";

export function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { signIn } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    let landing = "/";
    try {
      const { access_token, user } = await apiLogin(email, password);
      setToken(access_token);
      signIn(user);
      landing = user.is_admin ? "/admin" : "/";
    } catch (err) {
      setError(err instanceof Error ? err.message : "Đăng nhập thất bại. Vui lòng thử lại.");
      setLoading(false);
      return;
    }
    setLoading(false);
    // Return to the page the user was bounced from (AuthGuard passes it), never to /login itself.
    const from = (location.state as { from?: string } | null)?.from;
    navigate(from && from !== "/login" && from !== "/register" ? from : landing, { replace: true });
  };

  return (
    <div className="flex h-full flex-col justify-center px-6">
      <div className="mx-auto w-full max-w-sm">
        <div className="mb-8 text-center">
          <span className="mx-auto mb-3 flex size-14 items-center justify-center rounded-2xl bg-primary text-white">
            <Plane className="size-7" />
          </span>
          <h1 className="text-xl font-bold text-primary-dark">Chào mừng đến với VietTravel</h1>
          <p className="mt-1 text-sm text-gray-500">Đăng nhập để lên kế hoạch chuyến đi Việt Nam của bạn</p>
        </div>
        <form onSubmit={submit} className="space-y-4">
          <Input
            label="Email"
            type="email"
            name="email"
            autoComplete="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@example.com"
          />
          <Input
            label="Mật khẩu"
            type="password"
            name="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="••••••••"
          />
          {error && (
            <p role="alert" aria-live="assertive" className="text-xs font-medium text-red-600">
              {error}
            </p>
          )}
          <Button type="submit" fullWidth size="lg" loading={loading}>
            Đăng nhập
          </Button>
        </form>
        <p className="mt-6 text-center text-sm text-gray-500">
          Chưa có tài khoản?{" "}
          <Link to="/register" className="font-medium text-primary hover:underline">
            Đăng ký ngay
          </Link>
        </p>
      </div>
    </div>
  );
}
