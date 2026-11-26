/** Auth against the FastAPI backend (SQLite-backed accounts).
 *  The opaque bearer token lives in localStorage and is sent as
 *  `Authorization: Bearer <token>` on every request. */

import { API_URL } from "./config";

const TOKEN_KEY = "vt_token";
const OFFLINE_USER_KEY = "vt_offline_user";

export interface AuthUser {
  id: string;
  email: string;
  /** Present from /api/auth/me onward; gates the /admin page. */
  is_admin?: boolean;
}

interface TokenResponse {
  access_token: string;
  user: AuthUser;
}

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) ?? "";
}

export function setToken(token: string): void {
  if (getToken() !== token) localStorage.removeItem(OFFLINE_USER_KEY);
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(OFFLINE_USER_KEY);
}

/** Only the last verified account may unlock its local trip snapshot. */
export function cachedUser(): AuthUser | null {
  if (!getToken()) return null;
  try {
    const user = JSON.parse(localStorage.getItem(OFFLINE_USER_KEY) ?? "null") as AuthUser | null;
    return user && typeof user.id === "string" && typeof user.email === "string" ? user : null;
  } catch {
    return null;
  }
}

export function rememberUser(user: AuthUser): void {
  try {
    localStorage.setItem(OFFLINE_USER_KEY, JSON.stringify(user));
  } catch {
    /* Offline reads remain unavailable if storage is disabled. */
  }
}

export function offlineUserId(): string | null {
  return cachedUser()?.id ?? null;
}

/** The server sends these English `detail` strings; translate the known set. */
const SERVER_DETAIL_VI: Record<string, string> = {
  "An account with this email already exists.": "Email này đã được dùng để tạo tài khoản.",
  "Incorrect email or password.": "Email hoặc mật khẩu không đúng.",
  "Please enter a valid email address.": "Email chưa hợp lệ.",
  "Password must be at least 6 characters.": "Mật khẩu phải có ít nhất 6 ký tự.",
};

async function authRequest(path: string, body: { email: string; password: string }): Promise<TokenResponse> {
  let resp: Response;
  try {
    resp = await fetch(`${API_URL}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("Không thể kết nối tới máy chủ. Kiểm tra mạng rồi thử lại.");
  }
  if (!resp.ok) {
    let message = `Lỗi máy chủ (${resp.status}).`;
    try {
      const data = (await resp.json()) as { detail?: unknown };
      if (typeof data.detail === "string" && data.detail.trim()) {
        message = SERVER_DETAIL_VI[data.detail] ?? data.detail;
      } else {
        message = "Dữ liệu chưa hợp lệ.";
      }
    } catch {
      /* keep default message */
    }
    throw new Error(message);
  }
  return (await resp.json()) as TokenResponse;
}

/** POST /api/auth/register - creates the account and returns a session. */
export function apiRegister(email: string, password: string): Promise<TokenResponse> {
  return authRequest("/api/auth/register", { email, password });
}

/** POST /api/auth/login */
export function apiLogin(email: string, password: string): Promise<TokenResponse> {
  return authRequest("/api/auth/login", { email, password });
}

/** POST /api/auth/logout - revokes the token server-side. */
export async function apiLogout(): Promise<void> {
  try {
    await fetch(`${API_URL}/api/auth/logout`, {
      method: "POST",
      headers: { Authorization: `Bearer ${getToken()}` },
    });
  } catch {
    /* token is dropped locally regardless */
  }
  clearToken();
}

/** GET /api/auth/me - the session user, or null when the token is missing,
 *  expired, or the network is unreachable after retries. A network failure
 *  never clears the token; only a 401 proves the session is dead. */
export async function fetchMe(): Promise<AuthUser | null> {
  if (!getToken()) return null;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const resp = await fetch(`${API_URL}/api/auth/me`, {
        headers: { Authorization: `Bearer ${getToken()}` },
      });
      if (resp.status === 401) {
        clearToken();
        return null;
      }
      if (!resp.ok) return resp.status >= 500 ? cachedUser() : null;
      const user = (await resp.json()) as AuthUser;
      rememberUser(user);
      return user;
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 400 * (attempt + 1)));
    }
  }
  return cachedUser();
}
