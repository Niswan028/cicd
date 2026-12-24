"""Isolated 100,000-case PostgreSQL case-queue benchmark with EXPLAIN (ANALYZE, BUFFERS)
and multi-session concurrency (4 concurrent clients).

Runs inside a SEPARATE temporary database (`caselens_bench_100k`) on the local PostgreSQL
instance so the judge-facing CaseLens demo database stays small and spotless!
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import platform
import statistics
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from backend.db import get_database_url

BENCH_DB = "caselens_bench_100k"
TOTAL_CASES = 100_000
CONCURRENCY = 4
ITERS_PER_CLIENT = 25  # 4 * 25 = 100 measured queries per operation


def _pct(vals: list[float], p: float) -> float:
    s = sorted(vals)
    if not s:
        return 0.0
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 2)


def _get_hw_info() -> dict[str, Any]:
    cpu = platform.processor() or "unknown"
    ram_gb = None
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command",
             "[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB, 1)"],
            text=True,
        ).strip()
        ram_gb = float(out)
    except Exception:
        pass
    try:
        cpu_name = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Processor).Name"],
            text=True,
        ).strip()
        if cpu_name:
            cpu = cpu_name
    except Exception:
        pass
    return {"os": platform.platform(), "cpu": cpu, "cores_logical": os.cpu_count(), "ram_gb": ram_gb}


def _swap_db(dsn: str, new_db: str) -> str:
    base, _old = dsn.rsplit("/", 1)
    return f"{base}/{new_db}"


def seed_bench_db(bench_dsn: str) -> tuple[int, str, str]:
    schema_sql = """
        DROP TABLE IF EXISTS cases;
        CREATE TABLE cases (
            id SERIAL PRIMARY KEY,
            crime_number TEXT NOT NULL UNIQUE,
            display_ref TEXT DEFAULT '',
            ncrp_ack_masked TEXT DEFAULT '',
            title TEXT NOT NULL,
            reported_amount_inr NUMERIC(14,2) DEFAULT 0,
            incident_date TEXT NOT NULL,
            station TEXT NOT NULL,
            district TEXT NOT NULL,
            description TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            owner_user_id INTEGER NOT NULL,
            is_synthetic BOOLEAN NOT NULL DEFAULT TRUE,
            is_practice BOOLEAN NOT NULL DEFAULT FALSE,
            has_pending_verification BOOLEAN NOT NULL DEFAULT TRUE,
            last_activity_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX idx_cases_owner_activity ON cases (owner_user_id, last_activity_at DESC, id DESC);
        CREATE INDEX idx_cases_owner_status_activity ON cases (owner_user_id, status, last_activity_at DESC, id DESC);
        CREATE INDEX idx_cases_owner_pending_activity ON cases (owner_user_id, has_pending_verification, last_activity_at DESC, id DESC);
        CREATE INDEX idx_cases_owner_station_activity ON cases (owner_user_id, station, last_activity_at DESC, id DESC);
        CREATE INDEX idx_cases_owner_incident_date ON cases (owner_user_id, incident_date, last_activity_at DESC, id DESC);
        CREATE INDEX idx_cases_owner_crime_prefix ON cases (owner_user_id, crime_number text_pattern_ops);
        CREATE INDEX idx_cases_owner_ncrp_prefix ON cases (owner_user_id, ncrp_ack_masked text_pattern_ops);
    """
    t0 = time.monotonic()
    with psycopg.connect(bench_dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(schema_sql)
            # Bulk COPY 100,000 realistic synthetic Tamil Nadu cybercrime case summaries!
            units = (
                "Cybercrime Unit — Chennai",
                "Cybercrime Unit — Adyar",
                "Cybercrime Unit — Tambaram",
                "Cybercrime Unit — Coimbatore",
                "Cybercrime Unit — Madurai",
            )
            statuses = ("ACTIVE", "UNDER_REVIEW", "CLOSED")
            base_dt = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
            with cur.copy(
                "COPY cases (crime_number, display_ref, ncrp_ack_masked, title, reported_amount_inr, "
                "incident_date, station, district, description, status, owner_user_id, is_synthetic, "
                "is_practice, has_pending_verification, last_activity_at) FROM STDIN"
            ) as copy:
                for i in range(1, TOTAL_CASES + 1):
                    cn = f"TN-CYB-2026-{i:06d}"
                    ack = f"NCRP-2026-****-{i:06d}"
                    unit = units[i % len(units)]
                    st = statuses[i % 3]
                    pending = (i % 4 != 0)
                    amt = float(2500 + (i % 97) * 500)
                    dt_str = (base_dt - timedelta(days=i % 365)).strftime("%Y-%m-%d")
                    act_ts = (base_dt - timedelta(minutes=i * 3)).isoformat()
                    copy.write_row((
                        cn, cn, ack, f"Synthetic UPI complaint #{i}", amt,
                        dt_str, unit, "Chennai", "Synthetic benchmark record", st,
                        1, True, False, pending, act_ts,
                    ))
            cur.execute("ANALYZE cases;")
    elapsed = round(time.monotonic() - t0, 2)
    print(f"Seeded {TOTAL_CASES:,} cases + built 7 indexes + ANALYZE in {elapsed}s")
    return 1, "TN-CYB-2026-064321", "NCRP-2026-****-0643"


def main() -> None:
    base_dsn = get_database_url()
    admin_dsn = _swap_db(base_dsn, "postgres")
    bench_dsn = _swap_db(base_dsn, BENCH_DB)

    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS {BENCH_DB}")
            cur.execute(f"CREATE DATABASE {BENCH_DB}")

    owner_id, exact_ref, prefix_ack = seed_bench_db(bench_dsn)
    hw = _get_hw_info()

    queries = {
        "first_page_load": (
            "SELECT id, crime_number, display_ref, ncrp_ack_masked, title, reported_amount_inr, "
            "status, station, incident_date, last_activity_at, has_pending_verification "
            "FROM cases WHERE owner_user_id = %s ORDER BY last_activity_at DESC, id DESC LIMIT 26",
            (owner_id,),
        ),
        "exact_ref_lookup": (
            "SELECT id, crime_number, display_ref, ncrp_ack_masked, title, reported_amount_inr, "
            "status, station, incident_date, last_activity_at, has_pending_verification "
            "FROM cases WHERE owner_user_id = %s AND crime_number = %s LIMIT 26",
            (owner_id, exact_ref),
        ),
        "prefix_ack_lookup": (
            "SELECT id, crime_number, display_ref, ncrp_ack_masked, title, reported_amount_inr, "
            "status, station, incident_date, last_activity_at, has_pending_verification "
            "FROM cases WHERE owner_user_id = %s AND ncrp_ack_masked LIKE %s "
            "ORDER BY last_activity_at DESC, id DESC LIMIT 26",
            (owner_id, f"{prefix_ack}%"),
        ),
        "filtered_cursor_page": (
            "SELECT id, crime_number, display_ref, ncrp_ack_masked, title, reported_amount_inr, "
            "status, station, incident_date, last_activity_at, has_pending_verification "
            "FROM cases WHERE owner_user_id = %s AND status = 'ACTIVE' AND has_pending_verification = TRUE "
            "AND station = 'Cybercrime Unit — Chennai' "
            "AND (last_activity_at, id) < (%s, %s) "
            "ORDER BY last_activity_at DESC, id DESC LIMIT 26",
            (owner_id, datetime(2026, 10, 1, tzinfo=timezone.utc), 40000),
        ),
        "open_single_case": (
            "SELECT * FROM cases WHERE id = %s AND owner_user_id = %s",
            (64321, owner_id),
        ),
    }

    explain_plans: dict[str, list[str]] = {}
    with psycopg.connect(bench_dsn, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            for name, (sql, params) in queries.items():
                cur.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql, params)
                explain_plans[name] = [list(r.values())[0] for r in cur.fetchall()]

    timings: dict[str, dict[str, Any]] = {}
    for name, (sql, params) in queries.items():
        def _worker(_w: int) -> list[float]:
            ms_list = []
            with psycopg.connect(bench_dsn) as wconn:
                with wconn.cursor() as wcur:
                    for _ in range(ITERS_PER_CLIENT):
                        t0 = time.perf_counter()
                        wcur.execute(sql, params)
                        wcur.fetchall()
                        ms_list.append((time.perf_counter() - t0) * 1000.0)
            return ms_list

        all_ms: list[float] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=CONCURRENCY) as ex:
            for part in ex.map(_worker, range(CONCURRENCY)):
                all_ms.extend(part)
        timings[name] = {
            "samples": len(all_ms),
            "concurrency": CONCURRENCY,
            "p50_ms": _pct(all_ms, 50),
            "p95_ms": _pct(all_ms, 95),
            "max_ms": round(max(all_ms), 2),
            "mean_ms": round(statistics.mean(all_ms), 2),
            "under_1s_target": _pct(all_ms, 95) < 1000.0,
        }

    # Drop isolated benchmark database so demo instance stays clean & lean
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS {BENCH_DB}")

    report = {
        "dataset_size": TOTAL_CASES,
        "concurrency": CONCURRENCY,
        "samples_per_operation": CONCURRENCY * ITERS_PER_CLIENT,
        "hardware": hw,
        "timings_ms": timings,
        "explain_plans": explain_plans,
    }
    out_json = Path(__file__).resolve().parent.parent / "docs" / "bench_100k_results.json"
    out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
