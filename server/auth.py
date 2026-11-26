"""Auth endpoints for the SQLite backend: register, login, logout, me.

On success, register/login return `{"access_token": ..., "user": {...}}`;
the web app stores the token in localStorage and sends it as
`Authorization: Bearer <token>` on every request.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from viettravel.auth import service
from viettravel.auth.service import AuthError

from .deps import RequestUser, get_request_user

router = APIRouter(prefix="/api/auth")


class Credentials(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict


@router.post("/register", status_code=201, response_model=TokenResponse)
def register(body: Credentials) -> TokenResponse:
    try:
        user, token = service.register(body.email, body.password)
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message)
    return TokenResponse(
        access_token=token,
        user={"id": user.id, "email": user.email, "is_admin": user.is_admin},
    )


@router.post("/login", response_model=TokenResponse)
def login(body: Credentials) -> TokenResponse:
    try:
        user, token = service.login(body.email, body.password)
    except AuthError as exc:
        raise HTTPException(exc.status, exc.message)
    return TokenResponse(
        access_token=token,
        user={"id": user.id, "email": user.email, "is_admin": user.is_admin},
    )


@router.post("/logout")
def logout(user: RequestUser = Depends(get_request_user)) -> dict:
    service.revoke_token(user.access_token)
    return {"ok": True}


@router.get("/me")
def me(user: RequestUser = Depends(get_request_user)) -> dict:
    account = service.user_for_token(user.access_token)
    if account is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    return {"id": account.id, "email": account.email, "is_admin": account.is_admin}
