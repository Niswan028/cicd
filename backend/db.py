"""Local PostgreSQL connection & embedded pgserver lifecycle manager (FR-14.1)."""

from __future__ import annotations

import atexit
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row

from backend import config as app_config
from backend.config import DATABASE_URL, PG_DATA_DIR

_pg_server = None
_active_dsn: str | None = None


def get_database_url() -> str:
    """Return local PostgreSQL DSN. Uses embedded pgserver if DATABASE_URL is unset."""
    global _pg_server, _active_dsn
    if _active_dsn:
        return _active_dsn

    if DATABASE_URL:
        if app_config.RUNTIME_MODE == "offline" and not any(h in DATABASE_URL for h in ("127.0.0.1", "localhost", "[::1]", "socket")):
            raise ValueError("DATABASE_URL must point to local PostgreSQL in offline mode (FR-14.1).")
        _active_dsn = DATABASE_URL
        return _active_dsn

    import pgserver  # Embedded local PostgreSQL — zero separate server required

    PG_DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        _pg_server = pgserver.PostgresServer(PG_DATA_DIR)
    except Exception:
        # Windows recovery: pg_ctl writes -l <pgdata>/log which can self-lock during crash recovery.
        # Run one fast clean start/stop with log outside pgdata, then hand back to pgserver.
        import subprocess
        pgctl = Path(pgserver.__file__).parent / "pginstall" / "bin" / "pg_ctl.exe"
        if pgctl.exists():
            subprocess.run([str(pgctl), "-D", str(PG_DATA_DIR), "-m", "immediate", "stop"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                (PG_DATA_DIR / "postmaster.pid").unlink(missing_ok=True)
            except OSError:
                pass
            try:
                (PG_DATA_DIR / "log").unlink(missing_ok=True)
            except OSError:
                pass
            ext_log = PG_DATA_DIR.parent / "pg_recovery.log"
            subprocess.run([str(pgctl), "-D", str(PG_DATA_DIR), "-w", "-o", "-h 127.0.0.1 -p 55432", "-l", str(ext_log), "start"], check=False)
            subprocess.run([str(pgctl), "-D", str(PG_DATA_DIR), "-m", "fast", "stop"], check=False)
        _pg_server = pgserver.PostgresServer(PG_DATA_DIR)
    uri = _pg_server.get_uri()
    _active_dsn = uri

    def _cleanup() -> None:
        global _pg_server
        try:
            if _pg_server is not None:
                _pg_server.cleanup()
        except Exception:
            pass

    atexit.register(_cleanup)
    return _active_dsn


@contextmanager
def get_conn() -> Iterator[psycopg.Connection[Any]]:
    dsn = get_database_url()
    conn = psycopg.connect(dsn, row_factory=dict_row, autocommit=False)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    schema_path = Path(__file__).resolve().parent / "schema.sql"
    sql = schema_path.read_text(encoding="utf-8")
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            # Idempotent migrations for evidence versioning columns on existing PostgreSQL databases
            migrations = [
                "ALTER TABLE evidence_files ADD COLUMN IF NOT EXISTS current_version_num INTEGER NOT NULL DEFAULT 0",
                "ALTER TABLE rejected_rows ADD COLUMN IF NOT EXISTS evidence_version_id INTEGER REFERENCES evidence_file_versions(id) ON DELETE SET NULL",
                "ALTER TABLE cdr_records ADD COLUMN IF NOT EXISTS evidence_version_id INTEGER REFERENCES evidence_file_versions(id) ON DELETE SET NULL",
                "ALTER TABLE cdr_records ADD COLUMN IF NOT EXISTS timestamp_type TEXT DEFAULT 'CALL_START'",
                "ALTER TABLE ipdr_records ADD COLUMN IF NOT EXISTS evidence_version_id INTEGER REFERENCES evidence_file_versions(id) ON DELETE SET NULL",
                "ALTER TABLE ipdr_records ADD COLUMN IF NOT EXISTS timestamp_type TEXT DEFAULT 'SESSION_START'",
                "ALTER TABLE caf_records ADD COLUMN IF NOT EXISTS evidence_version_id INTEGER REFERENCES evidence_file_versions(id) ON DELETE SET NULL",
                "ALTER TABLE bank_transactions ADD COLUMN IF NOT EXISTS evidence_version_id INTEGER REFERENCES evidence_file_versions(id) ON DELETE SET NULL",
                "ALTER TABLE bank_transactions ADD COLUMN IF NOT EXISTS timestamp_type TEXT DEFAULT 'TRANSACTION_TIME'",
                "ALTER TABLE generic_documents ADD COLUMN IF NOT EXISTS evidence_version_id INTEGER REFERENCES evidence_file_versions(id) ON DELETE SET NULL",
                "ALTER TABLE findings ADD COLUMN IF NOT EXISTS relationship_type TEXT DEFAULT 'INDICATOR'",
                "ALTER TABLE findings ADD COLUMN IF NOT EXISTS officer_note TEXT DEFAULT ''",
                "ALTER TABLE findings ADD COLUMN IF NOT EXISTS review_status TEXT DEFAULT 'NEEDS_VERIFICATION'",
                "ALTER TABLE findings ADD COLUMN IF NOT EXISTS reviewed_by TEXT",
                "ALTER TABLE findings ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ",
                "ALTER TABLE findings ADD COLUMN IF NOT EXISTS status_meta_json TEXT DEFAULT '{}'",
                "ALTER TABLE finding_versions ADD COLUMN IF NOT EXISTS relationship_type TEXT DEFAULT 'INDICATOR'",
                "ALTER TABLE finding_versions ADD COLUMN IF NOT EXISTS evidence_version_ids_json TEXT DEFAULT '[]'",
                "ALTER TABLE finding_versions ADD COLUMN IF NOT EXISTS status_meta_json TEXT DEFAULT '{}'",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS complaint_ref TEXT DEFAULT ''",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS reported_amount_inr NUMERIC(14,2) DEFAULT 0",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS complaint_excerpt_en TEXT DEFAULT ''",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS complaint_excerpt_ta TEXT DEFAULT ''",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS reporting_channel TEXT DEFAULT 'NCRP / 1930 (Synthetic Demo)'",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS ncrp_ack_masked TEXT DEFAULT ''",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS reported_at_display TEXT DEFAULT ''",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS csr_number TEXT DEFAULT ''",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS funds_status TEXT DEFAULT ''",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS funds_status_source TEXT DEFAULT ''",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS funds_status_updated_at TIMESTAMPTZ",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS is_practice BOOLEAN DEFAULT FALSE",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS verification_items_json TEXT DEFAULT '[]'",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS last_activity_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS has_pending_verification BOOLEAN NOT NULL DEFAULT TRUE",
                "ALTER TABLE cases ADD COLUMN IF NOT EXISTS display_ref TEXT DEFAULT ''",
                "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ",
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_ephemeral_demo BOOLEAN NOT NULL DEFAULT FALSE",
                # Real composite & prefix B-tree indexes for 100,000+ case queue search, filter, and keyset sort!
                "CREATE INDEX IF NOT EXISTS idx_cases_owner_activity ON cases (owner_user_id, last_activity_at DESC, id DESC)",
                "CREATE INDEX IF NOT EXISTS idx_cases_owner_status_activity ON cases (owner_user_id, status, last_activity_at DESC, id DESC)",
                "CREATE INDEX IF NOT EXISTS idx_cases_owner_pending_activity ON cases (owner_user_id, has_pending_verification, last_activity_at DESC, id DESC)",
                "CREATE INDEX IF NOT EXISTS idx_cases_owner_station_activity ON cases (owner_user_id, station, last_activity_at DESC, id DESC)",
                "CREATE INDEX IF NOT EXISTS idx_cases_owner_incident_date ON cases (owner_user_id, incident_date, last_activity_at DESC, id DESC)",
                "CREATE INDEX IF NOT EXISTS idx_cases_owner_crime_prefix ON cases (owner_user_id, crime_number text_pattern_ops)",
                "CREATE INDEX IF NOT EXISTS idx_cases_owner_ncrp_prefix ON cases (owner_user_id, ncrp_ack_masked text_pattern_ops)",
                "CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions (expires_at)",
            ]
            for stmt in migrations:
                cur.execute(stmt)
            # Protect evidence_file_versions from accidental deletion/modification via trigger
            cur.execute("""
                CREATE OR REPLACE FUNCTION prevent_evidence_version_mutation()
                RETURNS TRIGGER AS $$
                BEGIN
                    IF TG_OP = 'UPDATE' AND (OLD.sha256_hash IS DISTINCT FROM NEW.sha256_hash OR OLD.vault_path IS DISTINCT FROM NEW.vault_path) THEN
                        RAISE EXCEPTION 'Archived evidence version bytes and hash are immutable.';
                    END IF;
                    RETURN NEW;
                END;
                $$ LANGUAGE plpgsql;
                DROP TRIGGER IF EXISTS trg_efv_immutable ON evidence_file_versions;
                CREATE TRIGGER trg_efv_immutable
                BEFORE UPDATE ON evidence_file_versions
                FOR EACH ROW EXECUTE FUNCTION prevent_evidence_version_mutation();
            """)
