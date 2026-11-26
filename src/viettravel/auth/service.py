"""Local account management for the SQLite backend.

Email + password accounts live in the `users` table; passwords are hashed
with pbkdf2_hmac (stdlib only). Login issues an opaque bearer token stored
in `auth_tokens` - the same token shape the web app already sent, so the
frontend contract stays `Authorization: Bearer <token>`.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import uuid
from dataclasses import dataclass
from contextlib import closing

from viettravel.storage.sqlite_repo import connect

TOKEN_TTL_SECONDS = 30 * 24 * 3600.0
_PBKDF2_ITERATIONS = 200_000
_MIN_PASSWORD_LEN = 6


class AuthError(Exception):
    """Raised on invalid credentials or bad input; maps to an HTTP status."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass
class LocalUser:
    id: str
    email: str
    is_admin: bool = False


def _hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt_hex, digest_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def _issue_token(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    with closing(connect()) as conn, conn:
        conn.execute(
            "insert into auth_tokens (token, user_id, created_at, expires_at) values (?, ?, ?, ?)",
            (token, user_id, now, now + TOKEN_TTL_SECONDS),
        )
    return token


def _validate_credentials(email: str, password: str) -> None:
    email = email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise AuthError("Please enter a valid email address.")
    if len(password) < _MIN_PASSWORD_LEN:
        raise AuthError(f"Password must be at least {_MIN_PASSWORD_LEN} characters.")


def register(email: str, password: str) -> tuple[LocalUser, str]:
    """Create the account and log the user in; returns (user, token)."""
    _validate_credentials(email, password)
    email = email.strip().lower()
    user_id = uuid.uuid4().hex
    # Public registration never grants administrative access. Provisioning is
    # an explicit server-side operation; the email field is not verified.
    is_admin = False
    try:
        with closing(connect()) as conn, conn:
            conn.execute(
                "insert into users (id, email, password_hash, is_admin, created_at) "
                "values (?, ?, ?, ?, ?)",
                (user_id, email, _hash_password(password), int(is_admin), time.time()),
            )
    except Exception as exc:  # noqa: BLE001 - sqlite3.IntegrityError unique
        if "unique" in str(exc).lower():
            raise AuthError("An account with this email already exists.", 409) from exc
        raise
    return LocalUser(id=user_id, email=email, is_admin=is_admin), _issue_token(user_id)


def login(email: str, password: str) -> tuple[LocalUser, str]:
    """Verify credentials; returns (user, token)."""
    email = email.strip().lower()
    with closing(connect()) as conn:
        row = conn.execute(
            "select id, email, password_hash, is_admin from users where email = ?", (email,)
        ).fetchone()
    if row is None or not _verify_password(password, row["password_hash"]):
        raise AuthError("Incorrect email or password.", 401)
    return (
        LocalUser(id=row["id"], email=row["email"], is_admin=bool(row["is_admin"])),
        _issue_token(row["id"]),
    )


def user_for_token(token: str) -> LocalUser | None:
    """Resolve a bearer token to its user; expired/unknown tokens -> None."""
    if not token:
        return None
    with closing(connect()) as conn:
        row = conn.execute(
            """
            select u.id, u.email, u.is_admin from auth_tokens t
            join users u on u.id = t.user_id
            where t.token = ? and t.expires_at > ?
            """,
            (token, time.time()),
        ).fetchone()
    if row is None:
        return None
    return LocalUser(id=row["id"], email=row["email"], is_admin=bool(row["is_admin"]))


def set_admin(email: str, enabled: bool) -> LocalUser:
    """Provision an existing account from the server console, never via HTTP."""
    email = email.strip().lower()
    with closing(connect()) as conn, conn:
        row = conn.execute(
            "select id, email, is_admin from users where email = ?", (email,)
        ).fetchone()
        if row is None:
            raise AuthError("Account not found. Register it before assigning a role.", 404)
        if not enabled and row["is_admin"]:
            admin_count = conn.execute(
                "select count(*) from users where is_admin = 1"
            ).fetchone()[0]
            if admin_count <= 1:
                raise AuthError("Cannot remove the last administrator.", 409)
        conn.execute(
            "update users set is_admin = ? where id = ?",
            (int(enabled), row["id"]),
        )
    return LocalUser(id=row["id"], email=row["email"], is_admin=enabled)


def revoke_token(token: str) -> None:
    with closing(connect()) as conn, conn:
        conn.execute("delete from auth_tokens where token = ?", (token,))
