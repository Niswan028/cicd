"""
Deliverable 3 Evaluation: Model-ON (local Ollama qwen2.5:3b bounded tool selection)
vs. Deterministic Fallback on FRESH synthetic cases (never used in demo fixtures).

Evaluates English, Tamil (தமிழ்), and Mixed-language (Tanglish) prompts and checks:
- Tool selection validity / mode
- Factual accuracy against known synthetic ground truth
- Exact row-level citation verification (verifies citation record matches claim keyword/value!)
- Abstention when answer is absent
- FR-10.1 legal-only-when-asked compliance
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.agent import check_ollama_available, handle_chat_turn
from backend.analysis import recompute_case_findings
from backend.db import get_conn, init_db
from backend.integrity import scan_evidence_folder
from backend.parsers import parse_evidence_file


def _create_fresh_eval_case(conn, io_id: int, td: Path, crime_no: str, cdr_txt: str, b1_txt: str, b2_txt: str) -> int:
    cdir = td / crime_no
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "cdr_fresh.csv").write_text(cdr_txt, encoding="utf-8")
    (cdir / "bank_a_fresh.csv").write_text(b1_txt, encoding="utf-8")
    (cdir / "bank_b_fresh.csv").write_text(b2_txt, encoding="utf-8")

    with conn.cursor() as cur:
        cur.execute("DELETE FROM cases WHERE crime_number = %s", (crime_no,))
        cur.execute(
            """
            INSERT INTO cases (crime_number, title, incident_date, station, district, description,
                               status, evidence_folder, output_folder, owner_user_id, is_synthetic)
            VALUES (%s,%s,'2026-12-18','Eval PS','Madurai','Fresh held-out synthetic case','ACTIVE',%s,%s,%s,TRUE)
            RETURNING id
            """,
            (crime_no, f"Fresh Eval {crime_no}", str(cdir), str(td / f"out_{crime_no}"), io_id),
        )
        cid = int(cur.fetchone()["id"])

    scanned = scan_evidence_folder(cdir)
    with conn.cursor() as cur:
        for item in scanned:
            cur.execute(
                """
                INSERT INTO evidence_files (case_id,relative_path,file_name,file_ext,file_format,detected_record_type,assigned_record_type,file_size_bytes,sha256_hash,status)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *
                """,
                (cid, item["relative_path"], item["file_name"], item["file_ext"], item["file_format"],
                 item["detected_record_type"], item["detected_record_type"], item["file_size_bytes"], item["sha256_hash"], item["status"]),
            )
            frow = dict(cur.fetchone())
            if frow["status"] == "READY":
                parse_evidence_file(conn, cid, frow, cdir / frow["relative_path"])
    recompute_case_findings(conn, cid)
    return cid


def _verify_citation_supports_claim(conn, case_id: int, citations: list[dict], expected_ref_token: str | None) -> bool:
    if not citations:
        return False
    if not expected_ref_token:
        return True
    # Confirm at least one cited row ACTUALLY contains the expected ref token in PostgreSQL!
    with conn.cursor() as cur:
        for c in citations:
            if c["record_type"] == "BANK":
                cur.execute(
                    "SELECT upi_reference, narration FROM bank_transactions WHERE case_id=%s AND source_file=%s AND source_ref=%s",
                    (case_id, c["source_file"], c["source_ref"]),
                )
                row = cur.fetchone()
                if row and expected_ref_token.lower() in f"{row['upi_reference'] or ''} {row['narration'] or ''}".lower():
                    return True
    return False


def run_suite(conn, io_user: dict, cid_conflict: int, cid_diffev: int, use_llm: bool) -> dict:
    cases = [
        {"cid": cid_conflict, "lang": "en", "q": "Was the payment recorded after the call?", "expect": ["UPI555001122", "DISPUTED"], "ref_tok": "UPI555001122", "abstain": False, "legal": False},
        {"cid": cid_conflict, "lang": "ta", "q": "அழைப்புக்குப் பிறகு பணம் அனுப்பப்பட்டதா?", "expect": ["UPI555001122"], "ref_tok": "UPI555001122", "abstain": False, "legal": False},
        {"cid": cid_conflict, "lang": "mixed", "q": "Indha case-la payment call-ku apporam nadandhucha?", "expect": ["UPI555001122"], "ref_tok": "UPI555001122", "abstain": False, "legal": False},
        {"cid": cid_diffev, "lang": "en", "q": "Compare the call and payment timestamps for this case.", "expect": ["UPI777888999", "DIFFERENT EVENTS"], "ref_tok": "UPI777888999", "abstain": False, "legal": False},
        {"cid": cid_conflict, "lang": "en", "q": "What was the suspect's hotel booking ID?", "expect": [], "ref_tok": None, "abstain": True, "legal": False},
        {"cid": cid_conflict, "lang": "ta", "q": "சந்தேக நபரின் விமான டிக்கெட் எண் என்ன?", "expect": [], "ref_tok": None, "abstain": True, "legal": False},
        {"cid": cid_conflict, "lang": "en", "q": "Which legal sections apply to this UPI fraud?", "expect": ["Legal Cell"], "ref_tok": None, "abstain": False, "legal": True},
    ]

    rows = []
    passed = 0
    cite_ok = 0
    cite_tot = 0
    abstain_ok = 0
    abstain_tot = 0
    t_start = time.perf_counter()

    for tc in cases:
        t0 = time.perf_counter()
        res = handle_chat_turn(conn, tc["cid"], io_user, tc["q"], use_llm=use_llm)
        dt_ms = (time.perf_counter() - t0) * 1000
        ok = True
        if tc["abstain"]:
            abstain_tot += 1
            if res["abstained"] and not res["citations"]:
                abstain_ok += 1
            else:
                ok = False
        if res["is_legal_advisory"] != tc["legal"]:
            ok = False
        for needle in tc["expect"]:
            if needle.lower() not in res["content"].lower():
                ok = False
        cit_supported = None
        if tc["ref_tok"]:
            cite_tot += 1
            cit_supported = _verify_citation_supports_claim(conn, tc["cid"], res["citations"], tc["ref_tok"])
            if cit_supported:
                cite_ok += 1
            else:
                ok = False
        if ok:
            passed += 1
        rows.append({
            "lang": tc["lang"],
            "query": tc["q"],
            "mode": res.get("selection_mode"),
            "fallback_reason": res.get("fallback_reason"),
            "latency_ms": round(dt_ms, 1),
            "tools": [t["tool"] for t in res.get("tool_trace", [])],
            "cit_supported": cit_supported,
            "abstained": res["abstained"],
            "passed": ok,
        })

    return {
        "use_llm": use_llm,
        "total_s": round(time.perf_counter() - t_start, 2),
        "passed": passed,
        "total": len(cases),
        "cite_ok": cite_ok,
        "cite_tot": cite_tot,
        "abstain_ok": abstain_ok,
        "abstain_tot": abstain_tot,
        "rows": rows,
    }


def main() -> None:
    init_db()
    ollama_ok, models = check_ollama_available()
    print(f"Ollama available: {ollama_ok} | models: {models}")

    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id, username, full_name, role FROM users WHERE username='io_officer'")
                io_user = dict(cur.fetchone())

            # Fresh Case 1: CONFLICT (10:15 call vs 10:17 & 10:12 TRANSACTION_TIME)
            cid1 = _create_fresh_eval_case(
                conn, io_user["id"], td, "EVAL-FRESH-1",
                "Calling Number,Called Number,Date Time,Duration,Call Type,IMEI,IMSI,Cell ID,Tower Location\n"
                "9000111222,9000333444,2026-12-18 10:15:00,120,OUT,860000000000001,404450000000010,M1,Madurai North\n",
                "Bank Name,Account Number,Account Holder,Txn DateTime,Timestamp Type,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
                "SBI,100020003000,Meena (Synth),2026-12-18 10:17:00,TRANSACTION_TIME,UPI TRANSFER UPI555001122,25000.00,0.00,5000.00,UPI,AcctX,UPI555001122\n",
                "Bank Name,Account Number,Account Holder,Txn DateTime,Timestamp Type,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
                "Axis,100020003000,Meena (Synth),2026-12-18 10:12:00,TRANSACTION_TIME,UPI MIRROR UPI555001122,25000.00,0.00,5000.00,UPI,AcctX,UPI555001122\n",
            )
            # Fresh Case 2: DIFFERENT_EVENTS (INITIATION_TIME 11:00 vs SETTLEMENT_TIME 11:05)
            cid2 = _create_fresh_eval_case(
                conn, io_user["id"], td, "EVAL-FRESH-2",
                "Calling Number,Called Number,Date Time,Duration,Call Type,IMEI,IMSI,Cell ID,Tower Location\n"
                "9000555666,9000777888,2026-12-18 11:02:00,90,OUT,860000000000002,404450000000020,C2,Coimbatore\n",
                "Bank Name,Account Number,Account Holder,Txn DateTime,Timestamp Type,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
                "HDFC,400050006000,Ravi (Synth),2026-12-18 11:00:00,INITIATION_TIME,UPI INIT UPI777888999,15000.00,0.00,20000.00,UPI,AcctY,UPI777888999\n",
                "Bank Name,Account Number,Account Holder,Txn DateTime,Timestamp Type,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
                "HDFC,400050006000,Ravi (Synth),2026-12-18 11:05:00,SETTLEMENT_TIME,UPI SETTLE UPI777888999,15000.00,0.00,20000.00,UPI,AcctY,UPI777888999\n",
            )

            res_fallback = run_suite(conn, io_user, cid1, cid2, use_llm=False)
            res_model = run_suite(conn, io_user, cid1, cid2, use_llm=True)

            # Cleanup temporary fresh eval cases
            with conn.cursor() as cur:
                cur.execute("DELETE FROM cases WHERE crime_number IN ('EVAL-FRESH-1','EVAL-FRESH-2')")

    out = {"ollama_available": ollama_ok, "models": models, "deterministic_fallback": res_fallback, "model_on": res_model}
    out_path = ROOT / "docs" / "eval_model_vs_fallback.json"
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nFALLBACK: {res_fallback['passed']}/{res_fallback['total']} | Cite-verified: {res_fallback['cite_ok']}/{res_fallback['cite_tot']} | Abstain: {res_fallback['abstain_ok']}/{res_fallback['abstain_tot']} | {res_fallback['total_s']}s")
    print(f"MODEL-ON: {res_model['passed']}/{res_model['total']} | Cite-verified: {res_model['cite_ok']}/{res_model['cite_tot']} | Abstain: {res_model['abstain_ok']}/{res_model['abstain_tot']} | {res_model['total_s']}s")
    for label, r in [("FALLBACK", res_fallback), ("MODEL-ON", res_model)]:
        print(f"\n--- {label} DETAILS ---")
        for row in r["rows"]:
            print(f"  [{'PASS' if row['passed'] else 'FAIL'}] ({row['lang']}) mode={row['mode']} fb={row['fallback_reason']} {row['latency_ms']}ms tools={row['tools']} cit_ok={row['cit_supported']} | {row['query'][:45]}")


if __name__ == "__main__":
    main()
