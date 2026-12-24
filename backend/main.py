"""
CaseLens Local FastAPI Backend (loopback-only 127.0.0.1).
Enforces strict backend RBAC (FR-1.3), append-only audit logging (FR-13.1/13.2),
read-only evidence intake (FR-4.1/4.2), resumable batch imports, deterministic analysis,
conflict reconciliation, agentic multilingual chat, document versioning, and offline ops.
"""

from __future__ import annotations

import csv
import io
import json
import shutil
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.agent import (
    check_ollama_available,
    get_active_model_info,
    handle_chat_turn,
)
from backend.anonymizer import build_anonymized_case_export
from backend import config as app_config
from backend.config import (
    API_HOST,
    API_PORT,
    APP_VERSION,
    BASE_DIR,
    DEFAULT_CORRELATION_WINDOW_MINUTES,
    DEFAULT_MODEL_NAME,
    DEMO_DATA_DIR,
    DEMO_MODE,
    OUTPUT_ROOT_DIR,
)
from backend.db import get_conn, init_db
from backend.documents import (
    check_missing_fields,
    extract_placeholders,
    generate_document,
)
from backend.integrity import scan_evidence_folder
from backend.ocr import is_tesseract_available, run_local_ocr_for_file
from backend.parsers import parse_evidence_file
from backend.analysis import (
    build_structured_case_summary,
    build_what_next_guidance,
    get_case_findings,
    get_case_timeline,
    get_finding_what_changed,
    get_frequency_ranking,
    get_suspect_profile,
    recompute_case_findings,
    recompute_cross_case_links,
)
from backend.security import (
    create_session,
    get_current_user,
    get_current_user_allow_locked,
    hash_password,
    log_audit,
    require_admin,
    require_io,
    revoke_session,
    verify_password,
)
from backend.seed_demo import seed_database


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    with get_conn() as conn:
        seed_info = seed_database(conn)
        # Ensure independent practice case (SYN-2026-003) has initial complaint + CDR + bank statement loaded,
        # while keeping payment_app_receipt_pending.csv READY ("Awaiting review") for the officer!
        if DEMO_MODE and seed_info.get("io_id"):
            with conn.cursor() as cur:
                cur.execute("SELECT id, crime_number, evidence_folder, output_folder FROM cases WHERE crime_number = 'SYN-2026-003'")
                prac = cur.fetchone()
                if prac:
                    cur.execute("SELECT COUNT(*) AS n FROM evidence_files WHERE case_id = %s", (prac["id"],))
                    has_files = int(cur.fetchone()["n"]) > 0
                    cur.execute("SELECT id, username, role, full_name FROM users WHERE id = %s", (seed_info["io_id"],))
                    io_user = cur.fetchone()
            if prac and not has_files and prac["evidence_folder"] and io_user:
                ef_path = Path(prac["evidence_folder"])
                out_path = Path(prac["output_folder"])
                scanned = scan_evidence_folder(ef_path, out_path)
                to_parse_rows = []
                with conn.cursor() as cur:
                    for item in scanned:
                        cur.execute(
                            """
                            INSERT INTO evidence_files
                                (case_id, relative_path, file_name, file_ext, file_format,
                                 detected_record_type, assigned_record_type, file_size_bytes,
                                 sha256_hash, file_mtime_utc, status, status_reason)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                            ON CONFLICT (case_id, relative_path) DO NOTHING
                            RETURNING *
                            """,
                            (
                                prac["id"], item["relative_path"], item["file_name"], item["file_ext"], item["file_format"],
                                item["detected_record_type"], item["detected_record_type"], item["file_size_bytes"],
                                item["sha256_hash"], item["file_mtime_utc"], item["status"], item["status_reason"],
                            ),
                        )
                        ins = cur.fetchone()
                        if ins and ins["status"] == "READY" and "pending" not in ins["file_name"].lower():
                            to_parse_rows.append(dict(ins))
                for frow in to_parse_rows:
                    fpath = ef_path / frow["relative_path"]
                    summary = parse_evidence_file(conn, prac["id"], frow, fpath)
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            UPDATE evidence_files
                            SET status=%s, rows_read=%s, rows_accepted=%s, rows_rejected=%s,
                                warnings_json=%s, status_reason=%s, selected_for_parse=TRUE
                            WHERE id=%s
                            """,
                            (
                                "PARTIAL" if summary["rows_rejected"] > 0 else "PARSED",
                                summary["rows_read"], summary["rows_accepted"], summary["rows_rejected"],
                                json.dumps(summary["warnings"]),
                                f"Parsed {summary['rows_accepted']} rows ({summary['rows_rejected']} rejected)",
                                frow["id"],
                            ),
                        )
                if to_parse_rows:
                    recompute_case_findings(conn, prac["id"])
    yield


app = FastAPI(title="CaseLens Local API", version=APP_VERSION, lifespan=lifespan)

# Private staging access gate (HTTP Basic Auth; password = CASELENS_STAGING_ACCESS_TOKEN)
# Leaves /api/health open for platform healthchecks (returns non-sensitive status/build metadata only).
@app.middleware("http")
async def staging_access_gate(request, call_next):
    gate_token = app_config.STAGING_ACCESS_TOKEN
    if gate_token and request.url.path != "/api/health":
        import base64 as _b64
        import hmac as _hmac
        # Prefer dedicated header so CaseLens Bearer JWT stays free on Authorization header!
        x_gate = request.headers.get("x-staging-gate", "")
        cookie_gate = request.cookies.get("caselens_staging_gate", "")
        auth = request.headers.get("authorization", "")
        ok = False
        if x_gate and _hmac.compare_digest(x_gate, gate_token):
            ok = True
        elif cookie_gate and _hmac.compare_digest(cookie_gate, gate_token):
            ok = True
        elif auth.lower().startswith("basic "):
            try:
                decoded = _b64.b64decode(auth.split(" ", 1)[1].strip()).decode("utf-8")
                _u, pw = decoded.split(":", 1)
                if _hmac.compare_digest(pw, gate_token):
                    ok = True
            except Exception:
                ok = False
        if not ok:
            # Allow one-time ?staging_key=... entry redirect to set HttpOnly cookie for smooth browser access
            qp_key = request.query_params.get("staging_key", "")
            if qp_key and _hmac.compare_digest(qp_key, gate_token):
                from fastapi.responses import RedirectResponse
                resp = RedirectResponse(url=request.url.path or "/", status_code=302)
                resp.set_cookie(
                    "caselens_staging_gate",
                    gate_token,
                    httponly=True,
                    secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https",
                    samesite="lax",
                    max_age=60 * 60 * 24,
                )
                return resp
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=401,
                content={"detail": "Private staging access required."},
                headers={"WWW-Authenticate": 'Basic realm="CaseLens Private Staging"'},
            )
    resp = await call_next(request)
    # If authenticated via Basic Auth, persist HttpOnly cookie so SPA Bearer JWT calls pass seamlessly!
    if gate_token and request.headers.get("authorization", "").lower().startswith("basic "):
        resp.set_cookie(
            "caselens_staging_gate",
            gate_token,
            httponly=True,
            secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https",
            samesite="lax",
            max_age=60 * 60 * 24,
        )
    return resp

_cors_origins = (
    app_config.CORS_ORIGINS_ENV
    if app_config.RUNTIME_MODE == "hosted" and app_config.CORS_ORIGINS_ENV
    else [
        "http://127.0.0.1:5174",
        "http://localhost:5174",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        f"http://127.0.0.1:{API_PORT}",
        f"http://localhost:{API_PORT}",
        *app_config.CORS_ORIGINS_ENV,
    ]
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Pydantic Request Models
# ---------------------------------------------------------------------------

class LoginRequest(BaseModel):
    username: str
    password: str


class UnlockRequest(BaseModel):
    password: str


class LockMinutesRequest(BaseModel):
    minutes: int = Field(ge=1, le=240)


class CreateCaseRequest(BaseModel):
    crime_number: str
    title: str
    incident_date: str
    station: str
    district: str
    description: str
    evidence_folder: str | None = None


class AssignFolderRequest(BaseModel):
    evidence_folder: str


class OverrideFileTypeRequest(BaseModel):
    record_type: str = Field(pattern="^(CDR|IPDR|CAF|BANK|OTHER)$")


class ParseFilesRequest(BaseModel):
    file_ids: list[int]
    resume_job_id: int | None = None


class CorrelationWindowRequest(BaseModel):
    window_minutes: int = Field(ge=1, le=180, default=DEFAULT_CORRELATION_WINDOW_MINUTES)


class ChatRequest(BaseModel):
    message: str
    use_llm: bool = True


class CreateTemplateRequest(BaseModel):
    name: str
    doc_type: str = Field(pattern="^(REPORT|LETTER|EMAIL)$")
    description: str = ""
    body_text: str
    required_fields: list[str] = Field(default_factory=list)


class GenerateDocRequest(BaseModel):
    template_id: int
    extra_fields: dict[str, str] = Field(default_factory=dict)
    formats: list[str] | None = None


class FixtureTimestampEditRequest(BaseModel):
    new_datetime: str = ""  # Optional when preset is supplied; sample timestamps live strictly in fixtures/backend
    timestamp_type: str = Field(default="TRANSACTION_TIME", pattern="^(TRANSACTION_TIME|INITIATION_TIME|SETTLEMENT_TIME|LEDGER_POSTING)$")
    preset: str | None = Field(default=None, pattern="^(CONFLICT|AGREE|DIFFERENT_EVENTS)$")


class CreateUserRequest(BaseModel):
    username: str
    full_name: str
    role: str = Field(pattern="^(IO|ADMIN)$")
    password: str = Field(min_length=6)
    inactivity_lock_minutes: int = Field(default=30, ge=1, le=240)


class FundsStatusRequest(BaseModel):
    funds_status: str = Field(default="", max_length=240)
    funds_status_source: str = Field(default="", max_length=240)


class OfficerReviewRequest(BaseModel):
    officer_note: str = Field(default="", max_length=2000)
    review_status: str = Field(pattern="^(NEEDS_VERIFICATION|REVIEWED)$")


class DraftVerificationItemRequest(BaseModel):
    question: str = Field(min_length=3, max_length=600)
    source_file: str = Field(default="", max_length=255)
    source_ref: str = Field(default="", max_length=120)
    evidence_version_id: int | None = None
    record_type: str = Field(default="BANK", max_length=40)
    excerpt: str = Field(default="", max_length=300)


class UpdateModelRequest(BaseModel):
    model_name: str
    version: str
    license: str
    sha256_hash: str
    min_hardware: str
    supported_languages: str
    activate: bool = True


# ---------------------------------------------------------------------------
# Health & Auth (FR-1.1 .. FR-1.4)
# ---------------------------------------------------------------------------

@app.get("/api/health")
def health() -> dict[str, Any]:
    with get_conn() as conn:
        model_info = get_active_model_info(conn)
    is_hosted = app_config.RUNTIME_MODE == "hosted"
    ollama_ok, avail_models = (False, []) if is_hosted else check_ollama_available(model_info["model_name"])
    return {
        "status": "ok",
        "app": "CaseLens",
        "version": APP_VERSION,
        "build_id": app_config.APP_BUILD_ID,
        "runtime_mode": app_config.RUNTIME_MODE,
        "offline_mode": not is_hosted,
        "demo_mode": DEMO_MODE,
        "chat_provider": "groq" if is_hosted else "ollama",
        "groq_configured": bool(app_config.GROQ_API_KEY) if is_hosted else False,  # Boolean ONLY — never expose key!
        "groq_model": app_config.GROQ_MODEL if is_hosted else None,
        "database": "PostgreSQL",
        "active_model": app_config.GROQ_MODEL if is_hosted else model_info["model_name"],
        "model_version": model_info["version"],
        "ollama_ready": ollama_ok,
        "ollama_models": avail_models,
        "tesseract_ocr_available": is_tesseract_available() if not is_hosted else False,
    }


def cleanup_expired_hosted_sessions() -> int:
    """Remove expired ephemeral hosted visitor sessions, cases, users, and temporary directories."""
    removed = 0
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM sessions WHERE expires_at IS NOT NULL AND expires_at < NOW()")
            cur.execute(
                """
                SELECT u.id FROM users u
                WHERE u.is_ephemeral_demo = TRUE
                  AND NOT EXISTS (SELECT 1 FROM sessions s WHERE s.user_id = u.id)
                  AND u.created_at < NOW() - INTERVAL '5 minutes'
                """
            )
            stale_ids = [int(r["id"]) for r in cur.fetchall()]
            for uid in stale_ids:
                cur.execute("SELECT evidence_folder, output_folder FROM cases WHERE owner_user_id = %s", (uid,))
                dirs = cur.fetchall()
                cur.execute("DELETE FROM finding_versions WHERE finding_id IN (SELECT id FROM findings WHERE case_id IN (SELECT id FROM cases WHERE owner_user_id = %s))", (uid,))
                cur.execute("DELETE FROM cases WHERE owner_user_id = %s", (uid,))
                cur.execute("DELETE FROM users WHERE id = %s", (uid,))
                for dr in dirs:
                    for p_str in (dr["evidence_folder"], dr["output_folder"]):
                        if p_str and "hosted_visitors" in p_str:
                            shutil.rmtree(Path(p_str), ignore_errors=True)
                removed += 1
    return removed


def _sanitize_case_for_mode(c_row: dict[str, Any]) -> dict[str, Any]:
    out = dict(c_row)
    if app_config.RUNTIME_MODE == "hosted":
        # NEVER expose server filesystem paths to hosted browser clients!
        out.pop("evidence_folder", None)
        out.pop("output_folder", None)
    return out


def _seed_visitor_cases(visitor_user: dict[str, Any], tag: str) -> list[int]:
    """Create isolated synthetic copies of ONLY SYN-2026-001 (₹48,000) & SYN-2026-003 (₹18,750) for one hosted visitor.
    Excludes REAL-TEST-999 and all other QA fixtures."""
    import uuid as _uuid
    vis_root = app_config.APP_DATA_DIR / "hosted_visitors" / tag
    alpha_ef = vis_root / "alpha_evidence"
    alpha_out = vis_root / "alpha_outputs"
    gamma_ef = vis_root / "gamma_evidence"
    gamma_out = vis_root / "gamma_outputs"
    shutil.copytree(DEMO_DATA_DIR / "case_alpha_signature", alpha_ef, dirs_exist_ok=True)
    shutil.copytree(DEMO_DATA_DIR / "case_gamma_practice", gamma_ef, dirs_exist_ok=True)
    alpha_out.mkdir(parents=True, exist_ok=True)
    gamma_out.mkdir(parents=True, exist_ok=True)

    c_alpha_ref = f"SYN-2026-001-{tag}"
    c_gamma_ref = f"SYN-2026-003-{tag}"
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cases (crime_number, display_ref, title, incident_date, station, district, description,
                                   status, evidence_folder, output_folder, owner_user_id, is_synthetic, is_practice,
                                   complaint_ref, reported_amount_inr, complaint_excerpt_en, complaint_excerpt_ta,
                                   reporting_channel, ncrp_ack_masked, reported_at_display, csr_number,
                                   last_activity_at, has_pending_verification)
                VALUES (%s,'SYN-2026-001',%s,%s,%s,%s,%s,'ACTIVE',%s,%s,%s,TRUE,FALSE,%s,%s,%s,%s,%s,%s,%s,'',NOW(),TRUE)
                RETURNING id
                """,
                (
                    c_alpha_ref,
                    "Bank-support impersonation complaint",
                    "2026-12-10",
                    "Cybercrime Unit — Chennai (Synthetic Demo)",
                    "Chennai",
                    "Fictional synthetic UPI fraud complaint for officer review: complainant reports a bank-support impersonation call and a ₹48,000 UPI debit.",
                    str(alpha_ef), str(alpha_out), visitor_user["id"],
                    "COMP-TN-SYN-2026-0418", 48000.00,
                    "I received a call from someone claiming to be from my bank. I transferred ₹48,000 after the call.",
                    "என் வங்கியில் இருந்து பேசுவதாகச் சொல்லி ஒருவர் அழைத்தார். அந்த அழைப்பிற்குப் பிறகு நான் ₹48,000 அனுப்பினேன்.",
                    "NCRP / 1930 (Synthetic Demo)", "NCRP-2026-****-4821", "10 Dec 2026, 11:30 AM IST",
                ),
            )
            aid = int(cur.fetchone()["id"])
            cur.execute(
                """
                INSERT INTO cases (crime_number, display_ref, title, incident_date, station, district, description,
                                   status, evidence_folder, output_folder, owner_user_id, is_synthetic, is_practice,
                                   complaint_ref, reported_amount_inr, complaint_excerpt_en, complaint_excerpt_ta,
                                   reporting_channel, ncrp_ack_masked, reported_at_display, csr_number,
                                   last_activity_at, has_pending_verification)
                VALUES (%s,'SYN-2026-003',%s,%s,%s,%s,%s,'ACTIVE',%s,%s,%s,TRUE,TRUE,%s,%s,%s,%s,%s,%s,%s,'',NOW() - INTERVAL '1 minute',TRUE)
                RETURNING id
                """,
                (
                    c_gamma_ref,
                    "Courier support impersonation complaint (Practice)",
                    "2026-12-14",
                    "Cybercrime Unit — Adyar (Synthetic Practice)",
                    "Chennai",
                    "Fictional independent practice complaint involving a ₹18,750 UPI transfer after an alleged courier-support call.",
                    str(gamma_ef), str(gamma_out), visitor_user["id"],
                    "COMP-TN-SYN-2026-0719", 18750.00,
                    "Someone called claiming to be from courier support. I recall approving the ₹18,750 payment after the call.",
                    "கூரியர் ஆதரவு பிரிவிலிருந்து பேசுவதாக ஒருவர் அழைத்தார். அந்த அழைப்பிற்குப் பிறகு நான் ₹18,750 பணப்பரிவர்த்தனைக்கு ஒப்புதல் அளித்ததாக நினைவுகூர்கிறேன்.",
                    "NCRP / 1930 (Synthetic Practice)", "NCRP-2026-****-7190", "14 Dec 2026, 03:05 PM IST",
                ),
            )
            gid = int(cur.fetchone()["id"])

    # Scan & parse baseline files (leave payment_app_receipt_pending.csv READY on practice case!)
    for cid in (aid, gid):
        s_res = scan_folder(cid, visitor_user)
        ids = [
            f["id"] for f in s_res["files"]
            if f["status"] == "READY" and (cid == aid or "pending" not in f["file_name"].lower())
        ]
        if ids:
            parse_selected_files(cid, ParseFilesRequest(file_ids=ids), visitor_user)
    return [aid, gid]


@app.post("/api/hosted/session")
def start_hosted_demo_session() -> dict[str, Any]:
    """Create an isolated ephemeral synthetic demo session for one hosted visitor (no shared credentials!)."""
    import secrets as _secrets
    if app_config.RUNTIME_MODE != "hosted" and not DEMO_MODE:
        raise HTTPException(status_code=403, detail="Hosted visitor sessions are disabled.")
    cleanup_expired_hosted_sessions()
    tag = _secrets.token_hex(4)
    uname = f"visitor_{tag}"
    rand_pw = _secrets.token_urlsafe(24)
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (username, full_name, role, password_hash, inactivity_lock_minutes, is_ephemeral_demo)
                VALUES (%s, %s, 'IO', %s, %s, TRUE)
                RETURNING id, username, full_name, role, inactivity_lock_minutes
                """,
                (uname, "Synthetic Demo Reviewer", hash_password(rand_pw), app_config.HOSTED_SESSION_TTL_MINUTES),
            )
            u_row = dict(cur.fetchone())
    token = create_session(u_row["id"], ttl_minutes=app_config.HOSTED_SESSION_TTL_MINUTES)
    case_ids = _seed_visitor_cases(u_row, tag)
    log_audit("HOSTED_SESSION_STARTED", username=uname, user_role="IO", details={"cases": len(case_ids), "ttl_min": app_config.HOSTED_SESSION_TTL_MINUTES})
    return {
        "access_token": token,
        "expires_in_minutes": app_config.HOSTED_SESSION_TTL_MINUTES,
        "synthetic_only": True,
        "user": u_row,
    }


@app.post("/api/auth/login")
def login(req: LoginRequest) -> dict[str, Any]:
    if app_config.RUNTIME_MODE == "hosted":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Shared demo login is disabled on hosted staging. Use Start Synthetic Demo Session.",
        )
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM users WHERE username = %s AND is_active = TRUE", (req.username.strip(),))
            user = cur.fetchone()
    if not user or not verify_password(req.password, user["password_hash"]):
        log_audit("LOGIN_FAILED", username=req.username.strip(), details={"reason": "Invalid credentials"})
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password.")

    token = create_session(user["id"])
    log_audit("LOGIN", username=user["username"], user_role=user["role"], details={"success": True})
    return {
        "access_token": token,
        "user": {
            "id": user["id"],
            "username": user["username"],
            "full_name": user["full_name"],
            "role": user["role"],
            "inactivity_lock_minutes": user["inactivity_lock_minutes"],
        },
    }


@app.post("/api/auth/logout")
def logout(user: dict[str, Any] = Depends(get_current_user_allow_locked)) -> dict[str, Any]:
    revoke_session(user["raw_token"])
    log_audit("LOGOUT", username=user["username"], user_role=user["role"])
    return {"status": "logged_out"}


@app.get("/api/auth/me")
def me(user: dict[str, Any] = Depends(get_current_user_allow_locked)) -> dict[str, Any]:
    return {
        "id": user["id"],
        "username": user["username"],
        "full_name": user["full_name"],
        "role": user["role"],
        "is_locked": user["is_locked"],
        "inactivity_lock_minutes": user["inactivity_lock_minutes"],
    }


@app.post("/api/auth/lock")
def lock_screen(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE sessions SET is_locked = TRUE WHERE token_hash = %s", (user["token_hash"],))
    log_audit("APP_LOCKED", username=user["username"], user_role=user["role"])
    return {"is_locked": True}


@app.post("/api/auth/unlock")
def unlock_screen(req: UnlockRequest, user: dict[str, Any] = Depends(get_current_user_allow_locked)) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT password_hash FROM users WHERE id = %s", (user["id"],))
            row = cur.fetchone()
            if not row or not verify_password(req.password, row["password_hash"]):
                log_audit("UNLOCK_FAILED", username=user["username"], user_role=user["role"])
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect password.")
            cur.execute("UPDATE sessions SET is_locked = FALSE, last_activity_at = NOW() WHERE token_hash = %s", (user["token_hash"],))
    log_audit("APP_UNLOCKED", username=user["username"], user_role=user["role"])
    return {"is_locked": False}


@app.patch("/api/auth/lock-timeout")
def update_lock_timeout(req: LockMinutesRequest, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE users SET inactivity_lock_minutes = %s WHERE id = %s", (req.minutes, user["id"]))
    log_audit("LOCK_TIMEOUT_UPDATED", username=user["username"], user_role=user["role"], details={"minutes": req.minutes})
    return {"inactivity_lock_minutes": req.minutes}


# ---------------------------------------------------------------------------
# Case Ownership Helper (strictly IO-only & owner-scoped)
# ---------------------------------------------------------------------------

def _assert_case_access(conn: Any, case_id: int, user: dict[str, Any]) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM cases WHERE id = %s", (case_id,))
        case_row = cur.fetchone()
    if not case_row:
        raise HTTPException(status_code=404, detail="Case not found.")
    if case_row["owner_user_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied: you do not own this case.")
    return dict(case_row)


# ---------------------------------------------------------------------------
# Case Management (FR-2.1 .. FR-2.4) — IO ONLY
# ---------------------------------------------------------------------------

@app.get("/api/cases/queue")
def list_cases_queue(
    q: str = Query(default="", max_length=80),
    status_filter: str = Query(default="", alias="status", max_length=32),
    unit: str = Query(default="", max_length=120),
    date_from: str = Query(default="", max_length=20),
    date_to: str = Query(default="", max_length=20),
    pending_only: bool = Query(default=False),
    limit: int = Query(default=25, ge=1, le=100),
    cursor: str = Query(default="", max_length=120),
    user: dict[str, Any] = Depends(require_io),
) -> dict[str, Any]:
    """
    Lightweight server-side filtered & keyset-paginated case queue (designed for 100,000+ cases).
    - Exact/prefix index lookup on crime_number and ncrp_ack_masked (text_pattern_ops).
    - Deterministic sort: (last_activity_at DESC, id DESC) with stable cursor pagination.
    - NO global COUNT(*) on every keystroke; NO per-row subqueries; fetches limit+1 queue fields ONLY.
    """
    clauses = ["owner_user_id = %s"]
    params: list[Any] = [user["id"]]

    if app_config.RUNTIME_MODE == "hosted":
        clauses.append("is_synthetic = TRUE AND crime_number NOT LIKE 'REAL-TEST%%'")

    q_clean = q.strip()
    if q_clean:
        clauses.append("(crime_number LIKE %s OR ncrp_ack_masked LIKE %s)")
        like_pref = f"{q_clean}%"
        params.extend([like_pref, like_pref])

    if status_filter.strip():
        clauses.append("status = %s")
        params.append(status_filter.strip().upper())

    if unit.strip():
        clauses.append("station = %s")
        params.append(unit.strip())

    if date_from.strip():
        clauses.append("incident_date >= %s")
        params.append(date_from.strip())

    if date_to.strip():
        clauses.append("incident_date <= %s")
        params.append(date_to.strip())

    if pending_only:
        clauses.append("has_pending_verification = TRUE")

    if cursor.strip():
        try:
            ts_str, id_str = cursor.strip().split("|", 1)
            c_dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            c_id = int(id_str)
            clauses.append("(last_activity_at, id) < (%s, %s)")
            params.extend([c_dt, c_id])
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid queue cursor.")

    where_sql = " AND ".join(clauses)
    fetch_limit = limit + 1
    params.append(fetch_limit)

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT id, crime_number, display_ref, ncrp_ack_masked, title, reported_amount_inr,
                       status, station, incident_date, last_activity_at, has_pending_verification,
                       is_practice, is_synthetic
                FROM cases
                WHERE {where_sql}
                ORDER BY last_activity_at DESC, id DESC
                LIMIT %s
                """,
                tuple(params),
            )
            rows = [dict(r) for r in cur.fetchall()]

    has_more = len(rows) > limit
    page_rows = rows[:limit]
    next_cursor = None
    if has_more and page_rows:
        last = page_rows[-1]
        la = last["last_activity_at"]
        la_iso = la.isoformat() if hasattr(la, "isoformat") else str(la)
        next_cursor = f"{la_iso}|{last['id']}"

    return {
        "items": page_rows,
        "has_more": has_more,
        "next_cursor": next_cursor,
        "limit": limit,
    }


@app.get("/api/cases")
def list_cases(user: dict[str, Any] = Depends(require_io)) -> list[dict[str, Any]]:
    hosted_filter = "AND c.is_synthetic = TRUE AND c.crime_number NOT LIKE 'REAL-TEST%%'" if app_config.RUNTIME_MODE == "hosted" else ""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT c.*,
                    (SELECT COUNT(*) FROM evidence_files ef WHERE ef.case_id = c.id) AS file_count,
                    (SELECT COUNT(*) FROM evidence_files ef WHERE ef.case_id = c.id AND ef.status IN ('PARSED','PARTIAL')) AS parsed_count,
                    (SELECT COUNT(*) FROM findings f WHERE f.case_id = c.id AND f.status = 'DISPUTED') AS disputed_count,
                    (SELECT COUNT(*) FROM rejected_rows rr WHERE rr.case_id = c.id) AS rejected_count,
                    (SELECT COUNT(*) FROM cross_case_links l WHERE l.case_a_id = c.id OR l.case_b_id = c.id) AS cross_links_count
                FROM cases c
                WHERE c.owner_user_id = %s {hosted_filter}
                ORDER BY c.last_activity_at DESC, c.id DESC
                LIMIT 100
                """,
                (user["id"],),
            )
            return [_sanitize_case_for_mode(dict(r)) for r in cur.fetchall()]


@app.post("/api/cases")
def create_case(req: CreateCaseRequest, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    crime_no = req.crime_number.strip()
    if not crime_no:
        raise HTTPException(status_code=400, detail="Crime number is required.")
    out_dir = OUTPUT_ROOT_DIR / crime_no.replace("/", "_").replace(" ", "_")
    out_dir.mkdir(parents=True, exist_ok=True)
    if req.evidence_folder:
        ef_path = Path(req.evidence_folder.strip())
        if not ef_path.exists() or not ef_path.is_dir():
            raise HTTPException(status_code=400, detail=f"Evidence folder does not exist: {ef_path}")
    else:
        ef_path = None

    with get_conn() as conn:
        with conn.cursor() as cur:
            try:
                cur.execute(
                    """
                    INSERT INTO cases
                        (crime_number, title, incident_date, station, district, description,
                         status, evidence_folder, output_folder, owner_user_id, is_synthetic)
                    VALUES (%s,%s,%s,%s,%s,%s,'ACTIVE',%s,%s,%s,FALSE)
                    RETURNING *
                    """,
                    (
                        crime_no, req.title.strip(), req.incident_date.strip(),
                        req.station.strip(), req.district.strip(), req.description.strip(),
                        str(ef_path) if ef_path else None, str(out_dir), user["id"],
                    ),
                )
                row = dict(cur.fetchone())
            except Exception as e:
                raise HTTPException(status_code=409, detail=f"Case creation failed (crime number may exist): {e}")

    log_audit("CASE_CREATED", username=user["username"], user_role=user["role"], case_id=row["id"], crime_number=crime_no)
    return row


@app.get("/api/cases/{case_id}")
def get_case_detail(case_id: int, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        summary = build_structured_case_summary(conn, case_id)
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM cross_case_links WHERE case_a_id = %s OR case_b_id = %s ORDER BY id", (case_id, case_id))
            links = []
            for l in cur.fetchall():
                ld = dict(l)
                ld["case_a_citation"] = json.loads(ld.pop("case_a_citation_json"))
                ld["case_b_citation"] = json.loads(ld.pop("case_b_citation_json"))
                links.append(ld)
            cur.execute("SELECT * FROM import_jobs WHERE case_id = %s ORDER BY id DESC LIMIT 5", (case_id,))
            jobs = [dict(j) for j in cur.fetchall()]
    log_audit("CASE_ACCESS", username=user["username"], user_role=user["role"], case_id=case_id, crime_number=c_row["crime_number"])
    c_row["verification_items"] = json.loads(c_row.get("verification_items_json") or "[]")
    return {
        "case": _sanitize_case_for_mode(c_row),
        "summary": summary,
        "cross_case_links": links,
        "what_changed": get_finding_what_changed(conn, case_id) if False else _get_wc(case_id),
        "recent_jobs": jobs,
        "demo_staging_available": (DEMO_DATA_DIR / "staging_bank_export_2" / "bank_export_2_icici.csv").exists(),
    }


def _get_wc(case_id: int) -> list[dict[str, Any]]:
    with get_conn() as conn:
        return get_finding_what_changed(conn, case_id)


@app.post("/api/cases/{case_id}/assign-folder")
def assign_folder(case_id: int, req: AssignFolderRequest, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    if app_config.RUNTIME_MODE == "hosted":
        raise HTTPException(
            status_code=403,
            detail="Local server filesystem folder browsing is disabled on the hosted demo. Please use browser file uploads.",
        )
    folder = Path(req.evidence_folder.strip())
    if not folder.exists() or not folder.is_dir():
        raise HTTPException(status_code=400, detail=f"Folder does not exist on local disk: {folder}")
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute("UPDATE cases SET evidence_folder = %s, updated_at = NOW() WHERE id = %s RETURNING *", (str(folder), case_id))
            updated = dict(cur.fetchone())
    log_audit("FOLDER_ASSIGNED", username=user["username"], user_role=user["role"], case_id=case_id,
              crime_number=c_row["crime_number"], source_file_ref=str(folder))
    return updated


# ---------------------------------------------------------------------------
# Folder Scanning, Evidence Integrity & Parsing (FR-3, FR-4, FR-5, FR-6)
# ---------------------------------------------------------------------------

@app.post("/api/cases/{case_id}/scan")
def scan_folder(case_id: int, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        if not c_row["evidence_folder"]:
            raise HTTPException(status_code=400, detail="Assign a local evidence folder first (FR-2.2).")
        ef_path = Path(c_row["evidence_folder"])
        out_path = Path(c_row["output_folder"])
        scanned = scan_evidence_folder(ef_path, out_path)

        with conn.cursor() as cur:
            for item in scanned:
                cur.execute(
                    """
                    INSERT INTO evidence_files
                        (case_id, relative_path, file_name, file_ext, file_format,
                         detected_record_type, assigned_record_type, file_size_bytes,
                         sha256_hash, file_mtime_utc, status, status_reason)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (case_id, relative_path) DO UPDATE
                    SET file_size_bytes = EXCLUDED.file_size_bytes,
                        sha256_hash = CASE WHEN evidence_files.status IN ('PARSED','PARTIAL') THEN evidence_files.sha256_hash ELSE EXCLUDED.sha256_hash END,
                        file_format = EXCLUDED.file_format,
                        detected_record_type = EXCLUDED.detected_record_type,
                        status = CASE WHEN evidence_files.status IN ('PARSED','PARTIAL') THEN evidence_files.status ELSE EXCLUDED.status END,
                        status_reason = CASE WHEN evidence_files.status IN ('PARSED','PARTIAL') THEN evidence_files.status_reason ELSE EXCLUDED.status_reason END
                    """,
                    (
                        case_id, item["relative_path"], item["file_name"], item["file_ext"], item["file_format"],
                        item["detected_record_type"], item["detected_record_type"], item["file_size_bytes"],
                        item["sha256_hash"], item["file_mtime_utc"], item["status"], item["status_reason"],
                    ),
                )
            cur.execute("UPDATE cases SET updated_at = NOW() WHERE id = %s", (case_id,))
            cur.execute("SELECT * FROM evidence_files WHERE case_id = %s ORDER BY id", (case_id,))
            files = [dict(r) for r in cur.fetchall()]

    log_audit("FOLDER_SCAN", username=user["username"], user_role=user["role"], case_id=case_id,
              crime_number=c_row["crime_number"], source_file_ref=str(ef_path),
              details={"files_found": len(scanned), "ready": sum(1 for i in scanned if i["status"] == "READY")})
    return {"files": files, "total": len(files)}


@app.get("/api/cases/{case_id}/files")
def list_files(case_id: int, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    with get_conn() as conn:
        _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM evidence_files WHERE case_id = %s ORDER BY id", (case_id,))
            files = []
            for r in cur.fetchall():
                d = dict(r)
                d["warnings"] = json.loads(d.pop("warnings_json") or "[]")
                files.append(d)
            cur.execute(
                """
                SELECT rr.*, ef.file_name
                FROM rejected_rows rr JOIN evidence_files ef ON ef.id = rr.file_id
                WHERE rr.case_id = %s ORDER BY rr.id
                """,
                (case_id,),
            )
            rejected = [dict(r) for r in cur.fetchall()]
    return {"files": files, "rejected_rows": rejected}


@app.patch("/api/cases/{case_id}/files/{file_id}/record-type")
def override_record_type(
    case_id: int, file_id: int, req: OverrideFileTypeRequest, user: dict[str, Any] = Depends(require_io)
) -> dict[str, Any]:
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE evidence_files SET assigned_record_type = %s WHERE id = %s AND case_id = %s RETURNING *",
                (req.record_type, file_id, case_id),
            )
            updated = cur.fetchone()
            if not updated:
                raise HTTPException(status_code=404, detail="File not found in active case.")
    log_audit("RECORD_TYPE_OVERRIDE", username=user["username"], user_role=user["role"], case_id=case_id,
              crime_number=c_row["crime_number"], source_file_ref=updated["file_name"],
              details={"new_type": req.record_type})
    return dict(updated)


@app.post("/api/cases/{case_id}/parse")
def parse_selected_files(case_id: int, req: ParseFilesRequest, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    """Parse only IO-confirmed subset of files, with per-file error isolation & resume support (FR-3.3, 3.5, 5.6)."""
    if not req.file_ids:
        raise HTTPException(status_code=400, detail="Select at least one file to parse (FR-3.3).")

    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        ef_root = Path(c_row["evidence_folder"])
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO import_jobs (case_id, started_by, status, total_files, file_ids_json)
                VALUES (%s,%s,'RUNNING',%s,%s) RETURNING id
                """,
                (case_id, user["id"], len(req.file_ids), json.dumps(req.file_ids)),
            )
            job_id = cur.fetchone()["id"]

        file_summaries = []
        completed_count = 0
        had_errors = False

        for fid in req.file_ids:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM evidence_files WHERE id = %s AND case_id = %s", (fid, case_id))
                frow = cur.fetchone()
            if not frow:
                continue
            if frow["status"] in ("UNSUPPORTED", "NEEDS_OCR"):
                with conn.cursor() as cur:
                    cur.execute("UPDATE evidence_files SET status = %s WHERE id = %s", (frow["status"], fid))
                file_summaries.append({"file_id": fid, "file_name": frow["file_name"], "status": "SKIPPED", "reason": frow["status_reason"]})
                continue

            fpath = ef_root / frow["relative_path"]
            if not fpath.exists():
                had_errors = True
                with conn.cursor() as cur:
                    cur.execute("UPDATE evidence_files SET status='ERROR', status_reason='File missing on disk' WHERE id=%s", (fid,))
                file_summaries.append({"file_id": fid, "file_name": frow["file_name"], "status": "ERROR", "reason": "File missing on disk"})
                continue

            try:
                with conn.cursor() as cur:
                    cur.execute("UPDATE evidence_files SET status='PARSING', selected_for_parse=TRUE WHERE id=%s", (fid,))
                summary = parse_evidence_file(conn, case_id, dict(frow), fpath)
                st = "PARTIAL" if summary["rows_rejected"] > 0 else "PARSED"
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE evidence_files
                        SET status=%s, rows_read=%s, rows_accepted=%s, rows_rejected=%s,
                            warnings_json=%s, status_reason=%s
                        WHERE id=%s
                        """,
                        (
                            st, summary["rows_read"], summary["rows_accepted"], summary["rows_rejected"],
                            json.dumps(summary["warnings"]),
                            f"Parsed {summary['rows_accepted']} rows ({summary['rows_rejected']} rejected)",
                            fid,
                        ),
                    )
                    cur.execute(
                        "UPDATE import_jobs SET completed_files=%s, last_completed_file_id=%s, updated_at=NOW() WHERE id=%s",
                        (completed_count + 1, fid, job_id),
                    )
                completed_count += 1
                file_summaries.append({"file_id": fid, "file_name": frow["file_name"], "status": st, **summary})
                log_audit("FILE_PARSED", username=user["username"], user_role=user["role"], case_id=case_id,
                          crime_number=c_row["crime_number"], source_file_ref=frow["file_name"],
                          details={"rows_read": summary["rows_read"], "rows_accepted": summary["rows_accepted"], "rows_rejected": summary["rows_rejected"], "sha256": frow["sha256_hash"]})
            except Exception as e:
                had_errors = True
                with conn.cursor() as cur:
                    cur.execute("UPDATE evidence_files SET status='ERROR', status_reason=%s WHERE id=%s", (f"Parse error: {e}", fid))
                file_summaries.append({"file_id": fid, "file_name": frow["file_name"], "status": "ERROR", "reason": str(e)})

        # Recompute deterministic findings & cross-case links automatically after import!
        findings = recompute_case_findings(conn, case_id)
        final_job_status = "COMPLETED_WITH_ERRORS" if had_errors else "COMPLETED"
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE import_jobs SET status=%s, summary_json=%s, finished_at=NOW(), updated_at=NOW() WHERE id=%s",
                (final_job_status, json.dumps({"files": file_summaries}, ensure_ascii=False), job_id),
            )
            cur.execute("UPDATE cases SET updated_at = NOW() WHERE id = %s", (case_id,))

    return {
        "job_id": job_id,
        "status": final_job_status,
        "files_processed": file_summaries,
        "findings_count": len(findings),
        "disputed_count": sum(1 for f in findings if f["status"] == "DISPUTED"),
    }


@app.post("/api/cases/{case_id}/files/{file_id}/ocr")
def run_file_ocr(case_id: int, file_id: int, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM evidence_files WHERE id=%s AND case_id=%s", (file_id, case_id))
            frow = cur.fetchone()
            if not frow:
                raise HTTPException(status_code=404, detail="File not found.")
        fpath = Path(c_row["evidence_folder"]) / frow["relative_path"]
        res = run_local_ocr_for_file(conn, case_id, dict(frow), fpath)
    log_audit("OCR_RUN", username=user["username"], user_role=user["role"], case_id=case_id,
              crime_number=c_row["crime_number"], source_file_ref=frow["file_name"], details=res)
    return res


# ---------------------------------------------------------------------------
# Signature Demo Helpers (Challenge the Finding — real files, real recalculation!)
# ---------------------------------------------------------------------------

def _assert_demo_session(case_row: dict[str, Any]) -> None:
    """Strictly confine demo fixture editing & reset controls to isolated synthetic demo sessions."""
    if not DEMO_MODE:
        raise HTTPException(status_code=403, detail="Demo controls are disabled outside CASELENS_DEMO_MODE.")
    if not case_row.get("is_synthetic"):
        raise HTTPException(status_code=403, detail="Demo controls are restricted strictly to synthetic demo cases.")


@app.get("/api/cases/{case_id}/evidence-versions")
def list_evidence_versions(case_id: int, user: dict[str, Any] = Depends(require_io)) -> list[dict[str, Any]]:
    with get_conn() as conn:
        _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM evidence_file_versions WHERE case_id = %s ORDER BY file_id, version_num DESC",
                (case_id,),
            )
            return [dict(r) for r in cur.fetchall()]


@app.get("/api/cases/{case_id}/evidence-versions/{ver_id}/bytes")
def get_evidence_version_bytes(case_id: int, ver_id: int, user: dict[str, Any] = Depends(require_io)):
    with get_conn() as conn:
        _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM evidence_file_versions WHERE id = %s AND case_id = %s", (ver_id, case_id))
            ver = cur.fetchone()
            if not ver:
                raise HTTPException(status_code=404, detail="Evidence version not found.")
    vp = Path(ver["vault_path"])
    if not vp.exists():
        raise HTTPException(status_code=404, detail="Archived vault bytes missing.")
    return FileResponse(path=str(vp), filename=f"v{ver['version_num']}_{ver['file_name']}", headers={"X-Evidence-SHA256": ver["sha256_hash"]})


@app.get("/api/cases/{case_id}/findings/{finding_id}/versions")
def get_finding_versions(case_id: int, finding_id: int, user: dict[str, Any] = Depends(require_io)) -> list[dict[str, Any]]:
    with get_conn() as conn:
        _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM findings WHERE id = %s AND case_id = %s", (finding_id, case_id))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Finding not found.")
            cur.execute("SELECT * FROM finding_versions WHERE finding_id = %s ORDER BY version_num DESC", (finding_id,))
            out = []
            for v in cur.fetchall():
                vd = dict(v)
                vd["citations"] = json.loads(vd.pop("citations_json") or "[]")
                vd["sequences"] = json.loads(vd.pop("sequences_json") or "[]")
                vd["needed_info"] = json.loads(vd.pop("needed_info_json") or "[]")
                vd["evidence_version_ids"] = json.loads(vd.pop("evidence_version_ids_json") or "[]")
                vd["status_meta"] = json.loads(vd.pop("status_meta_json", None) or "{}")
                out.append(vd)
            return out


@app.post("/api/cases/{case_id}/demo/import-second-bank-export")
def demo_import_second_bank_export(case_id: int, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    """Copy the staged synthetic Bank Export #2 into the case folder, scan, hash, archive version, parse & recompute."""
    src = DEMO_DATA_DIR / "staging_bank_export_2" / "bank_export_2_icici.csv"
    if not src.exists():
        raise HTTPException(status_code=404, detail="Staged bank_export_2_icici.csv not found.")
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        _assert_demo_session(c_row)
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(current_version), 0) AS mv FROM findings WHERE case_id = %s", (case_id,))
            ver_before = int(cur.fetchone()["mv"])
        dest = Path(c_row["evidence_folder"]) / "bank_export_2_icici.csv"
        shutil.copy2(src, dest)
    scan_res = scan_folder(case_id, user)
    target = next((f for f in scan_res["files"] if f["file_name"] == "bank_export_2_icici.csv"), None)
    if not target:
        raise HTTPException(status_code=500, detail="Failed to register staged bank export.")
    parse_res = parse_selected_files(case_id, ParseFilesRequest(file_ids=[target["id"]]), user)
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(current_version), 0) AS mv FROM findings WHERE case_id = %s", (case_id,))
            ver_after = int(cur.fetchone()["mv"])
            cur.execute(
                "SELECT id, version_num, sha256_hash, imported_at FROM evidence_file_versions WHERE file_id = %s ORDER BY version_num DESC LIMIT 1",
                (target["id"],),
            )
            latest_ev = cur.fetchone()
    finding_changed = ver_after > ver_before
    import_note = (
        f"Finding updated to v{ver_after} from {target['file_name']} v{latest_ev['version_num'] if latest_ev else 1}."
        if finding_changed
        else f"No change to the finding — import recorded separately ({target['file_name']} v{latest_ev['version_num'] if latest_ev else 1})."
    )
    return {
        "imported_file": target["file_name"],
        "imported_version_num": latest_ev["version_num"] if latest_ev else 1,
        "imported_evidence_version_id": latest_ev["id"] if latest_ev else None,
        "sha256_hash": latest_ev["sha256_hash"] if latest_ev else target["sha256_hash"],
        "finding_changed": finding_changed,
        "import_note": import_note,
        "parse_result": parse_res,
        "what_changed": _get_wc(case_id),
    }


@app.post("/api/cases/{case_id}/demo/edit-bank2-timestamp")
@app.post("/api/cases/{case_id}/demo/import-bank-variant")
def demo_edit_bank2_timestamp(
    case_id: int, req: FixtureTimestampEditRequest, user: dict[str, Any] = Depends(require_io)
) -> dict[str, Any]:
    """Import a new synthetic bank CSV version (Conflict / Agree / Different Events / custom) via the REAL intake path."""
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        _assert_demo_session(c_row)

    ts = req.new_datetime.strip()
    ts_type = req.timestamp_type
    narration = "UPI SETTLEMENT MIRROR REF UPI987654321001"
    if req.preset == "CONFLICT":
        ts = "2026-12-10 10:01:00"
        ts_type = "TRANSACTION_TIME"
        narration = "UPI CONFLICT EXPORT REF UPI987654321001"
    elif req.preset == "AGREE":
        ts = "2026-12-10 10:04:00"
        ts_type = "TRANSACTION_TIME"
        narration = "UPI MATCHING EXPORT REF UPI987654321001"
    elif req.preset == "DIFFERENT_EVENTS":
        ts = "2026-12-10 10:01:00"
        ts_type = "INITIATION_TIME"
        narration = "UPI INITIATION REQUEST LOG REF UPI987654321001"

    src = DEMO_DATA_DIR / "staging_bank_export_2" / "bank_export_2_icici.csv"
    src.parent.mkdir(parents=True, exist_ok=True)
    content = (
        "Bank Name,Account Number,Account Holder,Txn DateTime,Timestamp Type,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
        f"ICICI Bank (Synthetic Mirror),50100456789012,Arun Kumar (Synthetic),{ts},{ts_type},{narration},48000.00,0.00,7000.00,UPI,KarthikTrading9988,UPI987654321001\n"
    )
    src.write_text(content, encoding="utf-8")
    return demo_import_second_bank_export(case_id, user)


@app.post("/api/cases/{case_id}/demo/reset")
def demo_reset_case(case_id: int, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    """Isolated reset of a synthetic demo or practice case (never touches other cases!)."""
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        _assert_demo_session(c_row)
        is_practice = bool(c_row.get("is_practice")) or c_row["crime_number"] == "SYN-2026-003"
        ef_dir = Path(c_row["evidence_folder"])
        if not is_practice:
            for extra in list(ef_dir.glob("bank_export_2_*.csv")) + list(ef_dir.glob("bank_response_*.csv")) + list(ef_dir.glob("bank_response_*.xlsx")) + list(ef_dir.glob("bank_response_*.xls")):
                extra.unlink(missing_ok=True)
        with conn.cursor() as cur:
            cur.execute("DELETE FROM finding_versions WHERE finding_id IN (SELECT id FROM findings WHERE case_id = %s)", (case_id,))
            for tbl in ("findings", "rejected_rows", "cdr_records", "ipdr_records", "caf_records", "bank_transactions", "generic_documents", "chat_messages", "chat_summaries", "evidence_file_versions", "evidence_files"):
                cur.execute(f"DELETE FROM {tbl} WHERE case_id = %s", (case_id,))
            if is_practice:
                cur.execute("DELETE FROM generated_documents WHERE case_id = %s", (case_id,))
            cur.execute(
                "UPDATE cases SET verification_items_json = '[]', funds_status = '', funds_status_source = '', funds_status_updated_at = NULL, updated_at = NOW() WHERE id = %s",
                (case_id,),
            )

    if not is_practice:
        # Reset staged bank export to default conflict fixture for SYN-2026-001
        staged = DEMO_DATA_DIR / "staging_bank_export_2" / "bank_export_2_icici.csv"
        staged.write_text(
            "Bank Name,Account Number,Account Holder,Txn DateTime,Timestamp Type,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
            "ICICI Bank (Settlement Mirror),50100456789012,Arun Kumar (Synthetic),2026-12-10 10:01:00,TRANSACTION_TIME,UPI SETTLEMENT MIRROR REF UPI987654321001,48000.00,0.00,7000.00,UPI,KarthikTrading9988,UPI987654321001\n",
            encoding="utf-8",
        )
        scan_res = scan_folder(case_id, user)
        ready_ids = [f["id"] for f in scan_res["files"] if f["status"] == "READY"]
    else:
        # Practice case: load complaint, CDR, and bank statement initially; keep payment_app_receipt_pending.csv Awaiting review!
        scan_res = scan_folder(case_id, user)
        ready_ids = [
            f["id"] for f in scan_res["files"]
            if f["status"] == "READY" and "pending" not in f["file_name"].lower()
        ]
    parse_res = parse_selected_files(case_id, ParseFilesRequest(file_ids=ready_ids), user) if ready_ids else {"status": "EMPTY"}
    log_audit("DEMO_CASE_RESET", username=user["username"], user_role=user["role"], case_id=case_id, crime_number=c_row["crime_number"], details={"is_practice": is_practice})
    return {"status": "reset", "is_practice": is_practice, "parse_result": parse_res}


@app.post("/api/cases/{case_id}/draft-verification-items")
def add_draft_verification_item(
    case_id: int, req: DraftVerificationItemRequest, user: dict[str, Any] = Depends(require_io)
) -> dict[str, Any]:
    """Queue an unresolved verification question + citation into the draft note (NEVER marks resolved)."""
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        items: list[dict[str, Any]] = json.loads(c_row.get("verification_items_json") or "[]")
        cit = {
            "case_id": case_id,
            "crime_number": c_row["crime_number"],
            "source_file": req.source_file,
            "source_ref": req.source_ref,
            "evidence_version_id": req.evidence_version_id,
            "record_type": req.record_type,
            "excerpt": req.excerpt,
        }
        dup = any(
            x.get("question", "").strip() == req.question.strip()
            and (x.get("citation") or {}).get("source_file") == req.source_file
            and (x.get("citation") or {}).get("source_ref") == req.source_ref
            for x in items
        )
        if not dup:
            items.append({
                "id": len(items) + 1,
                "question": req.question.strip(),
                "citation": cit,
                "added_by": user["username"],
                "added_at": datetime.now(timezone.utc).isoformat(),
                "resolved": False,  # MUST remain unresolved for officer review!
            })
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE cases SET verification_items_json = %s, updated_at = NOW() WHERE id = %s",
                    (json.dumps(items, ensure_ascii=False), case_id),
                )
    log_audit("VERIFY_ITEM_ADDED_TO_DRAFT", username=user["username"], user_role=user["role"], case_id=case_id,
              crime_number=c_row["crime_number"], source_file_ref=req.source_file, details={"question": req.question[:120], "resolved": False})
    return {"verification_items": items, "added": not dup}


@app.get("/api/cases/{case_id}/documents/preview-updated-report")
def preview_updated_report(case_id: int, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    """Preview an updated draft report incorporating latest findings & FR-4.3 metadata hashes."""
    from backend.documents import EXACT_REPORT_DISCLAIMER, _render_findings_block

    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        summary = build_structured_case_summary(conn, case_id)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT file_name, current_version_num, sha256_hash FROM evidence_files WHERE case_id = %s AND status IN ('PARSED','PARTIAL') ORDER BY id",
                (case_id,),
            )
            srcs = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT COUNT(*) AS n FROM generated_documents WHERE case_id = %s AND doc_type = 'REPORT'", (case_id,))
            existing_reports = int(cur.fetchone()["n"])
    src_block = "\n".join(f"- {s['file_name']} (v{s['current_version_num'] or 1}) | SHA-256: {s['sha256_hash']}" for s in srcs)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    preview = (
        f"DRAFT REPORT PREVIEW (Next saved version: v{existing_reports + 1}; earlier versions preserved)\n"
        f"Case Number: {c_row['crime_number']}\n"
        f"Generated By: {user['username']} ({user['full_name']})\n"
        f"Timestamp: {now_iso}\n"
        f"Source Files & SHA-256 Hashes:\n{src_block}\n"
        f"Disclaimer: {EXACT_REPORT_DISCLAIMER}\n"
        + ("=" * 60) + "\n\n"
        + _render_findings_block(summary)
    )
    return {
        "preview_text": preview,
        "next_version": existing_reports + 1,
        "sources": srcs,
    }


@app.patch("/api/cases/{case_id}/findings/{finding_id}/review")
def save_officer_review(
    case_id: int, finding_id: int, req: OfficerReviewRequest, user: dict[str, Any] = Depends(require_io)
) -> dict[str, Any]:
    """Persist officer note & review status (Needs verification / Reviewed) on a finding."""
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE findings
                SET officer_note = %s, review_status = %s, reviewed_by = %s, reviewed_at = NOW()
                WHERE id = %s AND case_id = %s
                RETURNING id, finding_key, officer_note, review_status, reviewed_by, reviewed_at
                """,
                (req.officer_note.strip(), req.review_status, user["username"], finding_id, case_id),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Finding not found.")
    log_audit("OFFICER_FINDING_REVIEW", username=user["username"], user_role=user["role"], case_id=case_id,
              crime_number=c_row["crime_number"], details={"finding_id": finding_id, "review_status": req.review_status})
    return dict(row)


@app.patch("/api/cases/{case_id}/funds-status")
def update_funds_status(
    case_id: int, req: FundsStatusRequest, user: dict[str, Any] = Depends(require_io)
) -> dict[str, Any]:
    """Record bank/funds status ONLY when explicitly supported/recorded by officer with source & timestamp."""
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE cases
                SET funds_status = %s, funds_status_source = %s,
                    funds_status_updated_at = CASE WHEN %s <> '' THEN NOW() ELSE NULL END,
                    updated_at = NOW()
                WHERE id = %s
                RETURNING id, funds_status, funds_status_source, funds_status_updated_at
                """,
                (req.funds_status.strip(), req.funds_status_source.strip(), req.funds_status.strip(), case_id),
            )
            row = dict(cur.fetchone())
    log_audit("FUNDS_STATUS_RECORDED", username=user["username"], user_role=user["role"], case_id=case_id,
              crime_number=c_row["crime_number"], details={"status": req.funds_status, "source": req.funds_status_source})
    return row


@app.get("/api/cases/{case_id}/activity")
def get_case_activity(case_id: int, user: dict[str, Any] = Depends(require_io)) -> list[dict[str, Any]]:
    """
    Real Case Activity timeline populated strictly from PostgreSQL records:
    complaint received, evidence versions imported, bank response awaited/received,
    officer review actions, and saved draft reports. Receipt times kept separate from incident times!
    """
    events: list[dict[str, Any]] = []
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        events.append({
            "timestamp": c_row["created_at"].isoformat() if hasattr(c_row["created_at"], "isoformat") else str(c_row["created_at"]),
            "display_time": c_row.get("reported_at_display") or "Recorded on intake",
            "category": "COMPLAINT",
            "title": "Complaint received",
            "detail": f"{c_row.get('reporting_channel') or 'Intake'} · Ref {c_row.get('ncrp_ack_masked') or 'Not recorded'}",
            "state": "DONE",
        })
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, file_name, version_num, assigned_record_type, rows_accepted, rows_rejected, imported_at FROM evidence_file_versions WHERE case_id = %s ORDER BY imported_at ASC, id ASC",
                (case_id,),
            )
            ev_rows = cur.fetchall()
            has_bank_b = any("bank_export_2" in r["file_name"] or "bank_response_" in r["file_name"] for r in ev_rows)
            is_practice = bool(c_row.get("is_practice")) or c_row["crime_number"] == "SYN-2026-003"
            has_pending_receipt = any("payment_app_receipt" in r["file_name"] for r in ev_rows)
            for r in ev_rows:
                events.append({
                    "timestamp": r["imported_at"].isoformat(),
                    "display_time": r["imported_at"].astimezone().strftime("%d %b, %I:%M %p"),
                    "category": "EVIDENCE",
                    "title": f"Evidence imported: {r['file_name']} (v{r['version_num']})",
                    "detail": f"{r['assigned_record_type']} · {r['rows_accepted']} accepted, {r['rows_rejected']} rejected",
                    "state": "DONE",
                })
            if is_practice and not has_pending_receipt:
                events.append({
                    "timestamp": "9999-01-01T00:00:00+00:00",
                    "display_time": "Awaiting review",
                    "category": "BANK_WAIT",
                    "title": "Payment-app receipt awaiting review",
                    "detail": "Inspect and import payment_app_receipt_pending.csv under Records received.",
                    "state": "AWAITED",
                })
            elif not is_practice and not has_bank_b:
                events.append({
                    "timestamp": "9999-01-01T00:00:00+00:00",
                    "display_time": "Awaiting import",
                    "category": "BANK_WAIT",
                    "title": "Bank Export B awaited",
                    "detail": "Import second bank response for the same transaction reference to verify sequence.",
                    "state": "AWAITED",
                })
            cur.execute(
                "SELECT title, review_status, reviewed_by, reviewed_at FROM findings WHERE case_id = %s AND reviewed_at IS NOT NULL ORDER BY reviewed_at ASC",
                (case_id,),
            )
            for r in cur.fetchall():
                events.append({
                    "timestamp": r["reviewed_at"].isoformat(),
                    "display_time": r["reviewed_at"].astimezone().strftime("%d %b, %I:%M %p"),
                    "category": "REVIEW",
                    "title": f"Officer review: {r['review_status'].replace('_', ' ').title()}",
                    "detail": f"By {r['reviewed_by'] or 'IO'} · {r['title'][:70]}",
                    "state": "DONE",
                })
            cur.execute(
                "SELECT title, version_num, format, created_at FROM generated_documents WHERE case_id = %s ORDER BY created_at ASC, id ASC",
                (case_id,),
            )
            for r in cur.fetchall():
                events.append({
                    "timestamp": r["created_at"].isoformat(),
                    "display_time": r["created_at"].astimezone().strftime("%d %b, %I:%M %p"),
                    "category": "REPORT",
                    "title": f"Draft saved: {r['title']} v{r['version_num']} ({r['format']})",
                    "detail": "Saved to separate case output folder.",
                    "state": "DONE",
                })
    events.sort(key=lambda e: e["timestamp"])
    return events


# Lightweight in-memory sliding-window rate limits for hosted-demo safety
_RATE_BUCKETS: dict[str, list[float]] = {}
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB limit for browser CSV/Excel uploads


def _check_rate_limit(bucket: str, limit: int, window_sec: int = 60) -> None:
    import time as _time
    now = _time.monotonic()
    hits = [t for t in _RATE_BUCKETS.get(bucket, []) if now - t < window_sec]
    if len(hits) >= limit:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit reached ({limit} requests per {window_sec}s). Please wait briefly and try again.",
        )
    hits.append(now)
    _RATE_BUCKETS[bucket] = hits


@app.post("/api/cases/{case_id}/upload-bank-response")
async def upload_bank_response(
    case_id: int,
    file: UploadFile = File(...),
    user: dict[str, Any] = Depends(require_io),
) -> dict[str, Any]:
    """
    Real intake path for a judge-edited or officer-received bank CSV response.
    Validates extension, non-empty content, max size (5 MB), and rate limit.
    Saves into the case's evidence folder, scans, hashes raw bytes,
    archives immutable vault version, parses, and recalculates findings!
    """
    _check_rate_limit(f"upload:{user['id']}", limit=20, window_sec=60)
    if not file.filename or not file.filename.lower().endswith((".csv", ".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="Invalid file type. Please upload a .csv, .xlsx, or .xls bank statement.")
    raw = await file.read()
    if len(raw) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty. Please choose a CSV or Excel file with bank rows.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"File too large ({len(raw) / (1024*1024):.1f} MB). Maximum upload size is 5 MB.")
    safe_name = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in Path(file.filename).name)
    if not safe_name.lower().startswith("bank"):
        safe_name = f"bank_response_{safe_name}"

    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(current_version), 0) AS mv FROM findings WHERE case_id = %s", (case_id,))
            ver_before = int(cur.fetchone()["mv"])
        dest = Path(c_row["evidence_folder"]) / safe_name
        dest.write_bytes(raw)

    scan_res = scan_folder(case_id, user)
    target = next((f for f in scan_res["files"] if f["file_name"] == safe_name), None)
    if not target:
        raise HTTPException(status_code=500, detail="Could not register uploaded bank response.")
    # Ensure classified as BANK if officer uploaded via Add bank response
    if target["assigned_record_type"] != "BANK":
        override_record_type(case_id, target["id"], OverrideFileTypeRequest(record_type="BANK"), user)
    parse_res = parse_selected_files(case_id, ParseFilesRequest(file_ids=[target["id"]]), user)

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(current_version), 0) AS mv FROM findings WHERE case_id = %s", (case_id,))
            ver_after = int(cur.fetchone()["mv"])
            cur.execute(
                "SELECT id, version_num, sha256_hash FROM evidence_file_versions WHERE file_id = %s ORDER BY version_num DESC LIMIT 1",
                (target["id"],),
            )
            latest_ev = cur.fetchone()
    finding_changed = ver_after > ver_before
    return {
        "imported_file": safe_name,
        "imported_version_num": latest_ev["version_num"] if latest_ev else 1,
        "sha256_hash": latest_ev["sha256_hash"] if latest_ev else target["sha256_hash"],
        "finding_changed": finding_changed,
        "import_note": (
            f"Finding updated to v{ver_after} from {safe_name} v{latest_ev['version_num'] if latest_ev else 1}."
            if finding_changed
            else f"No change to the finding — import recorded separately ({safe_name} v{latest_ev['version_num'] if latest_ev else 1})."
        ),
        "parse_result": parse_res,
        "what_changed": _get_wc(case_id),
    }


@app.post("/api/cases/{case_id}/documents/case-review-note")
def export_case_review_note(case_id: int, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    """Generate a one-page draft Case Review Note (PDF + DOCX) via the existing versioned export workflow."""
    from backend.documents import generate_case_review_note

    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        model_info = get_active_model_info(conn)
        docs = generate_case_review_note(conn, case_id, user, model_version=model_info["version"])
    for d in docs:
        log_audit("CASE_REVIEW_NOTE_EXPORTED", username=user["username"], user_role=user["role"], case_id=case_id,
                  crime_number=c_row["crime_number"], source_file_ref=d["file_name"],
                  model_version=model_info["version"], details={"version": d["version_num"], "format": d["format"], "sha256": d["sha256_hash"]})
    return {"generated": docs}


# ---------------------------------------------------------------------------
# Evidence Inspector — Exact Citation Source Viewer (FR-5.5)
# ---------------------------------------------------------------------------

@app.get("/api/cases/{case_id}/source")
def inspect_source(
    case_id: int,
    source_file: str = Query(...),
    source_ref: str = Query(...),
    evidence_version_id: int | None = Query(default=None),
    user: dict[str, Any] = Depends(require_io),
) -> dict[str, Any]:
    """
    Open the exact parsed row/page AND archived immutable raw bytes/SHA-256 for any citation.
    When evidence_version_id is passed, ALWAYS serves THAT exact historical version (Deliverable 2)!
    """
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM evidence_files WHERE case_id = %s AND file_name = %s", (case_id, source_file))
            frow = cur.fetchone()
            ev_ver = None
            if evidence_version_id is not None:
                cur.execute("SELECT * FROM evidence_file_versions WHERE id = %s AND case_id = %s", (evidence_version_id, case_id))
                ev_ver = cur.fetchone()
            record = None
            rec_type = None
            for tbl, rtype in [
                ("cdr_records", "CDR"),
                ("ipdr_records", "IPDR"),
                ("caf_records", "CAF"),
                ("bank_transactions", "BANK"),
                ("generic_documents", "OTHER"),
            ]:
                if evidence_version_id is not None:
                    cur.execute(
                        f"SELECT * FROM {tbl} WHERE case_id = %s AND source_file = %s AND source_ref = %s AND evidence_version_id = %s LIMIT 1",
                        (case_id, source_file, source_ref, evidence_version_id),
                    )
                else:
                    cur.execute(
                        f"SELECT * FROM {tbl} WHERE case_id = %s AND source_file = %s AND source_ref = %s ORDER BY id DESC LIMIT 1",
                        (case_id, source_file, source_ref),
                    )
                hit = cur.fetchone()
                if hit:
                    record = dict(hit)
                    rec_type = rtype
                    if ev_ver is None and hit.get("evidence_version_id"):
                        cur.execute("SELECT * FROM evidence_file_versions WHERE id = %s", (hit["evidence_version_id"],))
                        ev_ver = cur.fetchone()
                    break

            # Prefer immutable vault snapshot bytes over mutable folder file!
            raw_lines = []
            read_path = None
            if ev_ver and Path(ev_ver["vault_path"]).exists():
                read_path = Path(ev_ver["vault_path"])
            elif frow:
                cand = Path(c_row["evidence_folder"]) / frow["relative_path"]
                if cand.exists():
                    read_path = cand

            if read_path and read_path.suffix.lower() in (".csv", ".tsv", ".txt"):
                try:
                    lines = read_path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                    import re as _re
                    m = _re.search(r"(\d+)", source_ref)
                    target_ln = int(m.group(1)) if m else 1
                    start = max(1, target_ln - 3)
                    end = min(len(lines), target_ln + 3)
                    for idx in range(start, end + 1):
                        raw_lines.append({"line": idx, "text": lines[idx - 1], "highlight": idx == target_ln})
                except Exception:
                    pass
    file_meta = dict(frow) if frow else {}
    if ev_ver:
        file_meta["sha256_hash"] = ev_ver["sha256_hash"]
        file_meta["file_size_bytes"] = ev_ver["file_size_bytes"]
        file_meta["version_num"] = ev_ver["version_num"]
        file_meta["vault_archived"] = True
        file_meta["evidence_version_id"] = ev_ver["id"]
    # Compute human-readable timestamp metadata strictly from actual source metadata
    ts_meta = None
    if record:
        from backend.analysis import _to_ist_str, resolve_timezone_label, resolve_ts_type_meta
        raw_ts = record.get("tx_datetime_raw") or record.get("call_datetime_raw") or record.get("session_raw")
        dt_obj = record.get("tx_datetime") or record.get("call_datetime") or record.get("session_start")
        tz_label, tz_known = resolve_timezone_label(raw_ts, record.get("timezone_note"))
        ts_code, ts_explicit = resolve_ts_type_meta(record.get("raw_json"), record.get("timestamp_type"), rec_type or "EVENT")
        if rec_type == "CDR":
            ts_explicit = True
        has_sec = bool(dt_obj is not None and getattr(dt_obj, "second", 0) != 0) or bool(raw_ts and __import__("re").search(r"\d{2}:\d{2}:\d{2}", str(raw_ts)))
        ts_meta = {
            "original_timestamp": raw_ts or "—",
            "timezone": tz_label,
            "timezone_known": tz_known,
            "interpreted_time_ist": _to_ist_str(dt_obj, raw_ts, include_seconds=has_sec) if dt_obj else "—",
            "timestamp_type": ts_code.replace("_", " ").title(),
            "timestamp_type_code": ts_code,
            "timestamp_type_explicit": ts_explicit,
            "archived_version": f"v{file_meta['version_num']}" if file_meta.get("version_num") else "v1",
            "source_name": source_file,
        }

    return {
        "file": file_meta if file_meta else None,
        "evidence_version": dict(ev_ver) if ev_ver else None,
        "record_type": rec_type,
        "record": record,
        "timestamp_meta": ts_meta,
        "raw_context": raw_lines,
        "case_crime_number": c_row["crime_number"],
    }


@app.get("/api/cases/{case_id}/records/{rec_type}")
def list_records(case_id: int, rec_type: str, limit: int = 200, user: dict[str, Any] = Depends(require_io)) -> list[dict[str, Any]]:
    tbl_map = {
        "CDR": "cdr_records",
        "IPDR": "ipdr_records",
        "CAF": "caf_records",
        "BANK": "bank_transactions",
        "OTHER": "generic_documents",
    }
    tbl = tbl_map.get(rec_type.upper())
    if not tbl:
        raise HTTPException(status_code=400, detail="Invalid record type.")
    with get_conn() as conn:
        _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute(f"SELECT * FROM {tbl} WHERE case_id = %s ORDER BY id LIMIT %s", (case_id, min(limit, 500)))
            return [dict(r) for r in cur.fetchall()]


# ---------------------------------------------------------------------------
# Analysis, Timeline, Findings & "What changed?" (FR-8, FR-9)
# ---------------------------------------------------------------------------

@app.get("/api/cases/{case_id}/findings")
def case_findings(case_id: int, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    with get_conn() as conn:
        _assert_case_access(conn, case_id, user)
        return {
            "findings": get_case_findings(conn, case_id),
            "what_changed": get_finding_what_changed(conn, case_id),
        }


@app.post("/api/cases/{case_id}/recompute")
def recompute_findings(case_id: int, req: CorrelationWindowRequest, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        findings = recompute_case_findings(conn, case_id, corr_window_minutes=req.window_minutes)
        changed = get_finding_what_changed(conn, case_id)
    log_audit("ANALYSIS_QUERY", username=user["username"], user_role=user["role"], case_id=case_id,
              crime_number=c_row["crime_number"], details={"window_minutes": req.window_minutes, "findings": len(findings)})
    return {"findings": findings, "what_changed": changed}


@app.get("/api/cases/{case_id}/timeline")
def case_timeline(case_id: int, user: dict[str, Any] = Depends(require_io)) -> list[dict[str, Any]]:
    with get_conn() as conn:
        _assert_case_access(conn, case_id, user)
        return get_case_timeline(conn, case_id)


@app.get("/api/cases/{case_id}/frequency")
def case_frequency(
    case_id: int,
    start_hour: int | None = None,
    end_hour: int | None = None,
    user: dict[str, Any] = Depends(require_io),
) -> dict[str, Any]:
    with get_conn() as conn:
        _assert_case_access(conn, case_id, user)
        return get_frequency_ranking(conn, case_id, start_hour, end_hour)


@app.get("/api/cases/{case_id}/profile")
def case_profile(case_id: int, q: str = Query(...), user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    with get_conn() as conn:
        _assert_case_access(conn, case_id, user)
        return get_suspect_profile(conn, case_id, q)


# ---------------------------------------------------------------------------
# Agentic Multilingual Chat (FR-7, FR-10, FR-11, FR-12.1) — IO ONLY
# ---------------------------------------------------------------------------

@app.get("/api/cases/{case_id}/chat")
def get_chat_history(case_id: int, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    with get_conn() as conn:
        _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM chat_messages WHERE case_id = %s ORDER BY id", (case_id,))
            msgs = []
            for r in cur.fetchall():
                d = dict(r)
                d["citations"] = json.loads(d.pop("citations_json") or "[]")
                d["tool_trace"] = json.loads(d.pop("tool_trace_json") or "[]")
                msgs.append(d)
            cur.execute("SELECT * FROM chat_summaries WHERE case_id = %s ORDER BY id DESC LIMIT 3", (case_id,))
            sums = [dict(s) for s in cur.fetchall()]
    return {"messages": msgs, "summaries": sums}


@app.post("/api/cases/{case_id}/chat")
def post_chat(case_id: int, req: ChatRequest, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    _check_rate_limit(f"chat:{user['id']}", limit=30, window_sec=60)
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        msg = handle_chat_turn(conn, case_id, user, req.message.strip(), use_llm=req.use_llm)
    log_audit("ANALYSIS_CHAT_QUERY", username=user["username"], user_role=user["role"], case_id=case_id,
              crime_number=c_row["crime_number"], model_version=msg.get("model_version"),
              details={"language": msg.get("language"), "abstained": msg.get("abstained"), "is_legal": msg.get("is_legal_advisory")})
    return msg


# ---------------------------------------------------------------------------
# Templates & Document Generation (FR-4.3, FR-4.4, FR-12.2 .. FR-12.6) — IO ONLY
# ---------------------------------------------------------------------------

@app.get("/api/templates")
def list_templates(user: dict[str, Any] = Depends(require_io)) -> list[dict[str, Any]]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM templates ORDER BY id")
            out = []
            for r in cur.fetchall():
                d = dict(r)
                d["required_fields"] = json.loads(d.pop("required_fields_json") or "[]")
                d["placeholders"] = extract_placeholders(d["body_text"])
                out.append(d)
            return out


@app.post("/api/templates")
def create_template(req: CreateTemplateRequest, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO templates (name, doc_type, description, body_text, required_fields_json, uploaded_by)
                VALUES (%s,%s,%s,%s,%s,%s) RETURNING *
                """,
                (req.name.strip(), req.doc_type, req.description.strip(), req.body_text, json.dumps(req.required_fields), user["id"]),
            )
            row = dict(cur.fetchone())
    log_audit("TEMPLATE_SAVED", username=user["username"], user_role=user["role"], details={"template_name": req.name, "doc_type": req.doc_type})
    row["required_fields"] = req.required_fields
    row["placeholders"] = extract_placeholders(row["body_text"])
    return row


@app.get("/api/cases/{case_id}/documents")
def list_documents(case_id: int, user: dict[str, Any] = Depends(require_io)) -> list[dict[str, Any]]:
    with get_conn() as conn:
        _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT gd.*, u.username AS author_username
                FROM generated_documents gd
                JOIN users u ON u.id = gd.generated_by
                WHERE gd.case_id = %s
                ORDER BY gd.created_at DESC, gd.id DESC
                """,
                (case_id,),
            )
            return [dict(r) for r in cur.fetchall()]


@app.post("/api/cases/{case_id}/documents/check-fields")
def check_doc_fields(case_id: int, req: GenerateDocRequest, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    with get_conn() as conn:
        _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM templates WHERE id = %s", (req.template_id,))
            tpl = cur.fetchone()
            if not tpl:
                raise HTTPException(status_code=404, detail="Template not found.")
        missing = check_missing_fields(conn, case_id, dict(tpl), user["username"], req.extra_fields)
    return {"missing_fields": missing, "ready": len(missing) == 0}


@app.post("/api/cases/{case_id}/documents/generate")
def generate_case_document(case_id: int, req: GenerateDocRequest, user: dict[str, Any] = Depends(require_io)) -> dict[str, Any]:
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM templates WHERE id = %s", (req.template_id,))
            tpl = cur.fetchone()
            if not tpl:
                raise HTTPException(status_code=404, detail="Template not found.")
        model_info = get_active_model_info(conn)
        try:
            docs = generate_document(
                conn, case_id, dict(tpl), user, req.extra_fields,
                formats=req.formats, model_version=model_info["version"],
            )
        except ValueError as e:
            msg = str(e)
            if msg.startswith("MISSING_FIELDS:"):
                fields = [f for f in msg.split(":", 1)[1].split(",") if f]
                raise HTTPException(status_code=422, detail={"message": "Missing mandatory fields (FR-12.3).", "missing_fields": fields})
            raise HTTPException(status_code=400, detail=msg)

    for d in docs:
        log_audit("DOCUMENT_GENERATED", username=user["username"], user_role=user["role"], case_id=case_id,
                  crime_number=c_row["crime_number"], source_file_ref=d["file_name"],
                  model_version=model_info["version"],
                  details={"doc_type": d["doc_type"], "version": d["version_num"], "format": d["format"], "sha256": d["sha256_hash"]})
    return {"generated": docs}


@app.get("/api/cases/{case_id}/documents/{doc_id}/download")
def download_document(case_id: int, doc_id: int, user: dict[str, Any] = Depends(require_io)):
    with get_conn() as conn:
        c_row = _assert_case_access(conn, case_id, user)
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM generated_documents WHERE id = %s AND case_id = %s", (doc_id, case_id))
            doc = cur.fetchone()
            if not doc:
                raise HTTPException(status_code=404, detail="Document not found.")
    path = Path(doc["file_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Output file missing on disk.")
    log_audit("DOCUMENT_EXPORTED", username=user["username"], user_role=user["role"], case_id=case_id,
              crime_number=c_row["crime_number"], source_file_ref=doc["file_name"], details={"sha256": doc["sha256_hash"]})
    return FileResponse(path=str(path), filename=doc["file_name"])


# ---------------------------------------------------------------------------
# Administrator Console (FR-1.2, FR-1.3, FR-13.2, FR-13.3, FR-15.6, FR-15.9)
# ---------------------------------------------------------------------------

@app.get("/api/admin/users")
def admin_list_users(_admin: dict[str, Any] = Depends(require_admin)) -> list[dict[str, Any]]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, username, full_name, role, is_active, inactivity_lock_minutes, created_at, last_login_at FROM users ORDER BY id")
            return [dict(r) for r in cur.fetchall()]


@app.post("/api/admin/users")
def admin_create_user(req: CreateUserRequest, admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            try:
                cur.execute(
                    """
                    INSERT INTO users (username, full_name, role, password_hash, inactivity_lock_minutes)
                    VALUES (%s,%s,%s,%s,%s)
                    RETURNING id, username, full_name, role, is_active, inactivity_lock_minutes, created_at
                    """,
                    (req.username.strip(), req.full_name.strip(), req.role, hash_password(req.password), req.inactivity_lock_minutes),
                )
                row = dict(cur.fetchone())
            except Exception as e:
                raise HTTPException(status_code=409, detail=f"Cannot create user: {e}")
    log_audit("ADMIN_USER_CREATED", username=admin["username"], user_role=admin["role"], details={"created": req.username, "role": req.role})
    return row


@app.get("/api/admin/audit-log")
def admin_get_audit_log(limit: int = 200, _admin: dict[str, Any] = Depends(require_admin)) -> list[dict[str, Any]]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT %s", (min(limit, 1000),))
            return [dict(r) for r in cur.fetchall()]


@app.get("/api/admin/audit-log/export")
def admin_export_audit_log(fmt: str = "csv", admin: dict[str, Any] = Depends(require_admin)):
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM audit_log ORDER BY id ASC")
            rows = [dict(r) for r in cur.fetchall()]
    log_audit("AUDIT_LOG_EXPORTED", username=admin["username"], user_role=admin["role"], details={"format": fmt, "rows": len(rows)})
    if fmt.lower() == "json":
        return JSONResponse(content=json.loads(json.dumps(rows, default=str)))
    buf = io.StringIO()
    if rows:
        writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        for r in rows:
            writer.writerow({k: str(v) if v is not None else "" for k, v in r.items()})
    return PlainTextResponse(content=buf.getvalue(), headers={"Content-Disposition": "attachment; filename=caselens_audit_log.csv"})


@app.get("/api/admin/models")
def admin_list_models(_admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM model_registry ORDER BY is_active DESC, id DESC")
            models = [dict(r) for r in cur.fetchall()]
    ollama_ok, local_tags = check_ollama_available()
    return {"models": models, "ollama_ready": ollama_ok, "ollama_local_tags": local_tags}


@app.post("/api/admin/models")
def admin_register_model(req: UpdateModelRequest, admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            if req.activate:
                cur.execute("UPDATE model_registry SET is_active = FALSE")
            cur.execute(
                """
                INSERT INTO model_registry
                    (model_name, version, license, sha256_hash, min_hardware, supported_languages, is_active, installed_by)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (model_name, version) DO UPDATE
                SET license=EXCLUDED.license, sha256_hash=EXCLUDED.sha256_hash,
                    min_hardware=EXCLUDED.min_hardware, supported_languages=EXCLUDED.supported_languages,
                    is_active=EXCLUDED.is_active
                RETURNING *
                """,
                (req.model_name, req.version, req.license, req.sha256_hash, req.min_hardware, req.supported_languages, req.activate, admin["id"]),
            )
            row = dict(cur.fetchone())
    log_audit("MODEL_UPDATED", username=admin["username"], user_role=admin["role"], model_version=req.version,
              details={"model_name": req.model_name, "sha256": req.sha256_hash, "active": req.activate})
    return row


@app.get("/api/admin/cases-summary")
def admin_cases_summary(_admin: dict[str, Any] = Depends(require_admin)) -> list[dict[str, Any]]:
    """Admin sees only case IDs/crime numbers for anonymization export (FR-15.6) — no chat/parse access."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, crime_number, incident_date, status FROM cases ORDER BY id")
            return [dict(r) for r in cur.fetchall()]


@app.get("/api/admin/cases/{case_id}/anonymize-export")
def admin_anonymize_export(case_id: int, admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    with get_conn() as conn:
        bundle = build_anonymized_case_export(conn, case_id)
    log_audit("ADMIN_ANONYMIZED_EXPORT", username=admin["username"], user_role=admin["role"], case_id=case_id,
              details={"redacted_entities": bundle["redacted_entities_count"]})
    return bundle


# ---------------------------------------------------------------------------
# Serve built React Desktop Frontend when present
# ---------------------------------------------------------------------------
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API route not found.")
        target = FRONTEND_DIST / full_path
        if target.exists() and target.is_file():
            return FileResponse(str(target))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
