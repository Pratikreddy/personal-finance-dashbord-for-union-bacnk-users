from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.auth.jwt import create_access_token
from backend.db.sqlite import fetch_one, execute
from backend.db.schemas import TokenResponse, UserCreate, UserLogin

router = APIRouter(prefix="/auth", tags=["auth"])
security = HTTPBearer(auto_error=False)


def _get_or_create_local_user(email_hint: str | None = None):
    user = fetch_one(
        """
        SELECT u.*
        FROM users u
        LEFT JOIN statements s ON s.user_id = u.user_id
        LEFT JOIN transactions t ON t.user_id = u.user_id
        GROUP BY u.user_id, u.email, u.password_hash, u.created_at
        ORDER BY COUNT(DISTINCT s.statement_id) DESC, COUNT(DISTINCT t.txn_id) DESC, u.created_at ASC
        LIMIT 1
        """
    )
    if user:
        return user

    now = datetime.now(timezone.utc)
    user_id = str(uuid4())
    email = (email_hint or "local@localhost").strip() or "local@localhost"
    execute(
        "INSERT INTO users (user_id, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
        (user_id, email, "local-mode-disabled", now.isoformat()),
    )
    return fetch_one("SELECT * FROM users WHERE user_id = ?", (user_id,))


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(security),
):
    return _get_or_create_local_user()


@router.post("/register", response_model=TokenResponse)
def register(payload: UserCreate):
    user = _get_or_create_local_user(payload.email)
    token = create_access_token(user.get("user_id", ""))
    return TokenResponse(access_token=token)


@router.post("/login", response_model=TokenResponse)
def login(payload: UserLogin):
    user = _get_or_create_local_user(payload.email)
    token = create_access_token(user.get("user_id", ""))
    return TokenResponse(access_token=token)


@router.get("/me")
def me(user=Depends(get_current_user)):
    return {"user_id": user.get("user_id"), "email": user.get("email")}
