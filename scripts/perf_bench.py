"""
Performance Benchmark for CaseLens (Section 16 Performance NFR).
Generates a 100,000-row synthetic CDR CSV, measures parse time into local PostgreSQL,
and measures structured chat query latency. Reports MEASURED results separately from targets.
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.db import get_conn, init_db
from backend.parsers import parse_evidence_file


def main() -> None:
    init_db()
    n_rows = 100_000
    with tempfile.TemporaryDirectory() as td:
        csv_path = Path(td) / "bench_100k_cdr.csv"
        t0 = time.perf_counter()
        with open(csv_path, "w", encoding="utf-8") as f:
            f.write("OPERATOR: BENCHMARK SYNTHETIC\n")
            f.write("Calling Number,Called Number,Date Time,Duration,Call Type,IMEI,IMSI,Cell ID,Tower Location\n")
            for i in range(n_rows):
                hh = (i // 3600) % 24
                mm = (i // 60) % 60
                ss = i % 60
                f.write(f"9840100000,9176{i%100000:06d},2026-12-10 {hh:02d}:{mm:02d}:{ss:02d},{30+(i%180)},OUT,356938035643809,404450123456789,C-{i%50},Tower {i%20}\n")
        gen_s = time.perf_counter() - t0

        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM users WHERE username='io_officer'")
                io_id = cur.fetchone()["id"]
                cur.execute("SELECT id FROM cases WHERE crime_number='BENCH-100K'")
                ex = cur.fetchone()
                if ex:
                    cid = ex["id"]
                else:
                    cur.execute(
                        "INSERT INTO cases (crime_number,title,incident_date,station,district,description,status,evidence_folder,output_folder,owner_user_id,is_synthetic) VALUES ('BENCH-100K','Perf Bench','2026-12-10','Bench','Bench','Temp','ACTIVE',%s,%s,%s,TRUE) RETURNING id",
                        (td, td, io_id),
                    )
                    cid = cur.fetchone()["id"]
                cur.execute("DELETE FROM evidence_files WHERE case_id=%s", (cid,))
                cur.execute(
                    "INSERT INTO evidence_files (case_id,relative_path,file_name,file_ext,file_format,detected_record_type,assigned_record_type,file_size_bytes,sha256_hash,status) VALUES (%s,'bench_100k_cdr.csv','bench_100k_cdr.csv','.csv','CSV','CDR','CDR',%s,'bench','READY') RETURNING *",
                    (cid, csv_path.stat().st_size),
                )
                frow = dict(cur.fetchone())

            t1 = time.perf_counter()
            summary = parse_evidence_file(conn, cid, frow, csv_path)
            parse_s = time.perf_counter() - t1

            t2 = time.perf_counter()
            with conn.cursor() as cur:
                cur.execute("SELECT called_number, COUNT(*) AS c FROM cdr_records WHERE case_id=%s GROUP BY called_number ORDER BY c DESC LIMIT 10", (cid,))
                _ = cur.fetchall()
            query_ms = (time.perf_counter() - t2) * 1000

            # Clean up temporary benchmark case
            with conn.cursor() as cur:
                cur.execute("DELETE FROM cases WHERE id=%s", (cid,))

    print(f"Generated {n_rows:,} CDR rows in {gen_s:.2f}s")
    print(f"Parsed & inserted {summary['rows_accepted']:,} rows (rejected {summary['rows_rejected']}) into local PostgreSQL in {parse_s:.2f}s ({n_rows/parse_s:,.0f} rows/sec)")
    print(f"Top-10 contact SQL ranking query over 100k rows: {query_ms:.1f} ms")


if __name__ == "__main__":
    main()
