"""Configuration for CaseLens supporting explicit 'offline' (Ollama) and 'hosted' (Groq) runtime modes."""

from __future__ import annotations

import os
import platform
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
APP_DATA_DIR = Path(os.environ.get("CASELENS_DATA_DIR", str(BASE_DIR / "local_data")))
PG_DATA_DIR = APP_DATA_DIR / "postgres"
OUTPUT_ROOT_DIR = APP_DATA_DIR / "outputs"          # Strictly separate from evidence folders (FR-12.6)
OCR_EXTRACT_DIR = APP_DATA_DIR / "ocr_extracts"     # Strictly separate from originals (FR-6.3)
EVIDENCE_VAULT_DIR = APP_DATA_DIR / "evidence_vault" # Immutable raw-byte archive per SHA-256 version
MODEL_CACHE_DIR = APP_DATA_DIR / "models"
DEMO_DATA_DIR = BASE_DIR / "demo_data"

for _d in (APP_DATA_DIR, OUTPUT_ROOT_DIR, OCR_EXTRACT_DIR, EVIDENCE_VAULT_DIR, MODEL_CACHE_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# Explicit runtime mode: "offline" (desktop + local Ollama; Groq HARD-BLOCKED) or "hosted" (Groq server-side + isolated visitor sessions)
RUNTIME_MODE = os.environ.get("CASELENS_RUNTIME_MODE", "offline").strip().lower()
if RUNTIME_MODE not in ("offline", "hosted"):
    raise ValueError(f"CASELENS_RUNTIME_MODE must be 'offline' or 'hosted', got {RUNTIME_MODE!r}")

# Build identifier surfaced on /api/health and verification reports
APP_VERSION = "1.1.0"
APP_BUILD_ID = os.environ.get("CASELENS_BUILD_ID", f"caselens-{APP_VERSION}-{RUNTIME_MODE}").strip()

# Optional private staging HTTP Basic Auth gate (keeps hosted staging private from public internet!)
STAGING_ACCESS_TOKEN = os.environ.get("CASELENS_STAGING_ACCESS_TOKEN", "").strip()

# Isolated demo mode: seeded credentials & demo fixture editing/reset ONLY enabled in demo mode!
DEMO_MODE = os.environ.get("CASELENS_DEMO_MODE", "true").strip().lower() in ("1", "true", "yes")
BOOTSTRAP_ADMIN_PASSWORD = os.environ.get("CASELENS_BOOTSTRAP_ADMIN_PASSWORD", "").strip()
HOSTED_SESSION_TTL_MINUTES = int(os.environ.get("CASELENS_HOSTED_SESSION_TTL_MIN", "60"))

# Network binding: offline stays loopback-only; hosted may bind 0.0.0.0 inside container behind HTTPS proxy
API_HOST = os.environ.get("CASELENS_API_HOST", "127.0.0.1" if RUNTIME_MODE == "offline" else "0.0.0.0")
API_PORT = int(os.environ.get("CASELENS_API_PORT", os.environ.get("PORT", "8765")))
CORS_ORIGINS_ENV = [x.strip() for x in os.environ.get("CASELENS_CORS_ORIGINS", "").split(",") if x.strip()]

# PostgreSQL: if DATABASE_URL is unset, launch embedded pgserver locally (FR-14.1)
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

# OFFLINE provider: Local Ollama endpoint (loopback-only)
OLLAMA_HOST = os.environ.get("CASELENS_OLLAMA_HOST", "http://127.0.0.1:11434")
if RUNTIME_MODE == "offline" and not (
    OLLAMA_HOST.startswith("http://127.0.0.1")
    or OLLAMA_HOST.startswith("http://localhost")
    or OLLAMA_HOST.startswith("http://[::1]")
):
    raise ValueError("CASELENS_OLLAMA_HOST must point to loopback only in offline mode.")

DEFAULT_MODEL_NAME = os.environ.get("CASELENS_MODEL", "qwen2.5:3b")

# HOSTED provider: Groq server-side ONLY (HARD-BLOCKED when RUNTIME_MODE == "offline"!)
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.1-8b-instant").strip()
GROQ_API_URL = os.environ.get("GROQ_API_URL", "https://api.groq.com/openai/v1/chat/completions").strip()

DEFAULT_INACTIVITY_LOCK_MINUTES = int(os.environ.get("CASELENS_LOCK_MINUTES", "30"))
DEFAULT_CORRELATION_WINDOW_MINUTES = int(os.environ.get("CASELENS_CORR_WINDOW_MIN", "15"))
DEFAULT_OCR_CONFIDENCE_THRESHOLD = float(os.environ.get("CASELENS_OCR_THRESHOLD", "70.0"))
CHAT_SUMMARY_THRESHOLD_MESSAGES = 14
COMPUTER_NAME = platform.node() or "LOCAL-WORKSTATION"

# Supported intake extensions (FR-3.1)
TABULAR_EXTS = {".csv", ".xlsx", ".xls", ".tsv"}
PDF_EXTS = {".pdf"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}
TEXT_EXTS = {".txt", ".log", ".md", ".json"}
TEMPLATE_EXTS = {".docx", ".txt", ".md", ".html"}
SUPPORTED_EXTS = TABULAR_EXTS | PDF_EXTS | IMAGE_EXTS | TEXT_EXTS
