"""Authentication, bcrypt hashing, RBAC, and inactivity lock (FR-1.1 .. FR-1.4)."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
from fastapi import Depends, Header, HTTPException, status

from backend import config as app_config
from backend.config import COMPUTER_NAME
from backend.db import get_conn


def hash_password(plain_password: str) -> str:
    return bcrypt.hashpw(plain_password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(user_id: int, ttl_minutes: int | None = None) -> str:
    raw_token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes) if ttl_minutes else None
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO sessions (token_hash, user_id, is_locked, last_activity_at, computer_name, expires_at)
                VALUES (%s, %s, FALSE, NOW(), %s, %s)
                """,
                (_hash_token(raw_token), user_id, COMPUTER_NAME, expires_at),
            )
            cur.execute("UPDATE users SET last_login_at = NOW() WHERE id = %s", (user_id,))
    return raw_token


def revoke_session(raw_token: str) -> None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM sessions WHERE token_hash = %s", (_hash_token(raw_token),))


def log_audit(
    action: str,
    username: str | None = None,
    user_role: str | None = None,
    case_id: int | None = None,
    crime_number: str | None = None,
    source_file_ref: str | None = None,
    model_version: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Append-only audit trail writer (FR-13.1, FR-13.2). Never writes raw case body."""
    import json

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO audit_log
                    (username, user_role, computer_name, action, case_id, crime_number,
                     source_file_ref, model_version, details_json)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    username,
                    user_role,
                    COMPUTER_NAME,
                    action,
                    case_id,
                    crime_number,
                    source_file_ref,
                    model_version,
                    json.dumps(details or {}, ensure_ascii=False),
                ),
            )


def _extract_token(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    return authorization.split(" ", 1)[1].strip()


def get_session_user(authorization: str | None = Header(default=None), allow_locked: bool = False) -> dict[str, Any]:
    token = _extract_token(authorization)
    th = _hash_token(token)
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT s.token_hash, s.is_locked, s.last_activity_at, s.expires_at,
                       u.id, u.username, u.full_name, u.role, u.is_active, u.inactivity_lock_minutes, u.is_ephemeral_demo
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = %s
                """,
                (th,),
            )
            row = cur.fetchone()
            if not row or not row["is_active"]:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session.")

            now = datetime.now(timezone.utc)
            if row.get("expires_at") is not None and now > row["expires_at"]:
                cur.execute("DELETE FROM sessions WHERE token_hash = %s", (th,))
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Hosted demo session expired. Please start a new synthetic demo session.")
            last_act = row["last_activity_at"]
            lock_mins = max(1, int(row["inactivity_lock_minutes"] or 30))
            if not row["is_locked"] and (now - last_act) > timedelta(minutes=lock_mins):
                cur.execute("UPDATE sessions SET is_locked = TRUE WHERE token_hash = %s", (th,))
                row["is_locked"] = True

            if row["is_locked"] and not allow_locked:
                raise HTTPException(
                    status_code=status.HTTP_423_LOCKED,
                    detail="Application locked due to inactivity. Please re-enter your password.",
                )

            if not row["is_locked"]:
                cur.execute("UPDATE sessions SET last_activity_at = NOW() WHERE token_hash = %s", (th,))

    user = dict(row)
    user["raw_token"] = token
    return user


def get_current_user(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    return get_session_user(authorization, allow_locked=False)


def get_current_user_allow_locked(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    return get_session_user(authorization, allow_locked=True)


def require_io(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    """Strict backend RBAC: Admin cannot access IO-only investigation routes (FR-1.3)."""
    if user["role"] != "IO":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Investigating Officer role required. Administrators cannot chat, parse files, or generate documents (FR-1.3).",
        )
    return user


def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if app_config.RUNTIME_MODE == "hosted":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access is disabled on the hosted synthetic demo.",
        )
    if user["role"] != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator role required.",
        )
    return user
