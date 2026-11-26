import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { Plane } from "lucide-react";
import { Button, Input } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { apiRegister, setToken } from "../lib/auth";

type FieldError = "email" | "password" | "confirm" | null;

export function RegisterPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { signIn } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [field, setField] = useState<FieldError>(null);
  const [loading, setLoading] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setField(null);
    if (password.length < 6) {
      setField("password");
      setError("Mật khẩu phải có ít nhất 6 ký tự.");
      return;
    }
    if (password !== confirm) {
      setField("confirm");
      setError("Mật khẩu nhập lại không khớp.");
      return;
    }
    setLoading(true);
    try {
      const { access_token, user } = await apiRegister(email, password);
      setToken(access_token);
      signIn(user);
    } catch (err) {
      setField("email");
      setError(err instanceof Error ? err.message : "Đăng ký thất bại. Vui lòng thử lại.");
      setLoading(false);
      return;
    }
    setLoading(false);
    // Return to the page the user was bounced from (AuthGuard passes it), never to an auth page.
    const from = (location.state as { from?: string } | null)?.from;
    navigate(from && from !== "/login" && from !== "/register" ? from : "/", { replace: true });
  };

  return (
    <div className="flex h-full flex-col justify-center px-6">
      <div className="mx-auto w-full max-w-sm">
        <div className="mb-8 text-center">
          <span className="mx-auto mb-3 flex size-14 items-center justify-center rounded-2xl bg-primary text-white">
            <Plane className="size-7" />
          </span>
          <h1 className="text-xl font-bold text-primary-dark">Tạo tài khoản</h1>
          <p className="mt-1 text-sm text-gray-500">Miễn phí - kế hoạch của bạn, dữ liệu của bạn</p>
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
            error={field === "email" ? (error ?? undefined) : undefined}
          />
          <Input
            label="Mật khẩu"
            type="password"
            name="new-password"
            autoComplete="new-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Ít nhất 6 ký tự"
            error={field === "password" ? (error ?? undefined) : undefined}
          />
          <Input
            label="Nhập lại mật khẩu"
            type="password"
            name="confirm-password"
            autoComplete="new-password"
            required
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            placeholder="Nhập lại mật khẩu"
            error={field === "confirm" ? (error ?? undefined) : undefined}
          />
          <Button type="submit" fullWidth size="lg" loading={loading}>
            Tạo tài khoản
          </Button>
        </form>
        <p className="mt-6 text-center text-sm text-gray-500">
          Đã có tài khoản?{" "}
          <Link to="/login" className="font-medium text-primary hover:underline">
            Đăng nhập
          </Link>
        </p>
      </div>
    </div>
  );
}
