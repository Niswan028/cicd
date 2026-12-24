"""
3-Run Automated 90-Second Judge Flow Rehearsal against live loopback CaseLens server.
Tests strictly over 127.0.0.1:8765 (no external API calls).
Records pass/fail, step timings, exact What Changed labels, no-change repeat check,
citation integrity on BOTH old and new versions, unscripted Tamil/Tanglish follow-up
(with Model-ON mode & any fallback logged), and saved report versioning.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8765"
OUT_JSON = Path(__file__).resolve().parent.parent / "docs" / "rehearsal_3x_results.json"

UNSCRIPTED_FOLLOWUPS = [
    ("ta", "இரண்டு வங்கி ஏற்றுமதிகளிலும் நேரம் ஏன் வேறுபடுகிறது?"),
    ("mixed", "Indha dispute-a solve panna entha bank record venum?"),
    ("ta", "அழைப்பு 10:02க்கு நடந்ததா அல்லது பணம் 10:01க்கு அனுப்பப்பட்டதா?"),
]


def main() -> None:
    results = []
    with httpx.Client(base_url=BASE, timeout=60.0) as client:
        # Sign in
        r = client.post("/api/auth/login", json={"username": "io_officer", "password": "CaseLens@IO2026"})
        r.raise_for_status()
        hdr = {"Authorization": f"Bearer {r.json()['access_token']}"}

        # Verify clean judge-facing case list (NO test cases!)
        cases = client.get("/api/cases", headers=hdr).json()
        crime_nos = sorted(c["crime_number"] for c in cases)
        print("Judge-facing cases:", crime_nos)
        alpha = next(c for c in cases if c["crime_number"] == "SYN-2026-001")
        cid = alpha["id"]

        tpls = client.get("/api/templates", headers=hdr).json()
        rep_tpl_id = next(t["id"] for t in tpls if t["doc_type"] == "REPORT")

        for trial, (lang, followup_q) in enumerate(UNSCRIPTED_FOLLOWUPS, start=1):
            t0 = time.perf_counter()
            checks: dict[str, object] = {}

            # 1. Reset Demo -> baseline finding INDICATOR
            rr = client.post(f"/api/cases/{cid}/demo/reset", headers=hdr)
            rr.raise_for_status()
            f_base = next(
                f for f in client.get(f"/api/cases/{cid}/findings", headers=hdr).json()["findings"]
                if f["finding_key"] == "CALL_BANK_UPI987654321001"
            )
            checks["baseline_is_indicator"] = f_base["status"] == "INDICATOR" and f_base["relationship_type"] == "AGREES"

            # 2. Open baseline citations (CDR + Bank 1)
            old_call_cit = next(c for c in f_base["citations"] if c["source_file"] == "cdr_airtel_alpha.csv")
            old_bank1_cit = next(c for c in f_base["citations"] if c["source_file"] == "bank_export_1_hdfc.csv")
            s_call = client.get(f"/api/cases/{cid}/source", params={"source_file": old_call_cit["source_file"], "source_ref": old_call_cit["source_ref"], "evidence_version_id": old_call_cit["evidence_version_id"]}, headers=hdr)
            s_b1 = client.get(f"/api/cases/{cid}/source", params={"source_file": old_bank1_cit["source_file"], "source_ref": old_bank1_cit["source_ref"], "evidence_version_id": old_bank1_cit["evidence_version_id"]}, headers=hdr)
            checks["baseline_citations_open"] = (s_call.status_code == 200 and s_b1.status_code == 200)

            # 3. Import conflicting Bank Export #2 (10:01 AM TRANSACTION_TIME)
            imp1 = client.post(
                f"/api/cases/{cid}/demo/import-bank-variant",
                json={"new_datetime": "2026-12-10 10:01:00", "timestamp_type": "TRANSACTION_TIME", "preset": "CONFLICT"},
                headers=hdr,
            ).json()
            wc = next((w for w in imp1["what_changed"] if w["finding_key"] == "CALL_BANK_UPI987654321001"), None)
            checks["flipped_to_disputed"] = (wc is not None and wc["previous"]["status"] == "INDICATOR" and wc["latest"]["status"] == "DISPUTED")
            checks["new_source_label_exact"] = (wc is not None and "bank_export_2_icici.csv" in (wc["latest"]["new_source_ref"] or ""))
            checks["finding_changed_true"] = imp1["finding_changed"] is True

            # 4. Both sequences present & BOTH old and new citations open archived rows!
            f_disp = next(
                f for f in client.get(f"/api/cases/{cid}/findings", headers=hdr).json()["findings"]
                if f["finding_key"] == "CALL_BANK_UPI987654321001"
            )
            checks["two_sequences_present"] = len(f_disp["sequences"]) == 2
            new_b2_cit = next(c for c in f_disp["citations"] if c["source_file"] == "bank_export_2_icici.csv")
            s_old_after = client.get(f"/api/cases/{cid}/source", params={"source_file": old_bank1_cit["source_file"], "source_ref": old_bank1_cit["source_ref"], "evidence_version_id": old_bank1_cit["evidence_version_id"]}, headers=hdr).json()
            s_new_after = client.get(f"/api/cases/{cid}/source", params={"source_file": new_b2_cit["source_file"], "source_ref": new_b2_cit["source_ref"], "evidence_version_id": new_b2_cit["evidence_version_id"]}, headers=hdr).json()
            checks["old_and_new_archived_rows_ok"] = (
                s_old_after["file"]["sha256_hash"] == old_bank1_cit["sha256_hash"]
                and s_new_after["file"]["sha256_hash"] == new_b2_cit["sha256_hash"]
                and s_old_after["record"]["tx_datetime_raw"] == "2026-12-10 10:04:00"
                and s_new_after["record"]["tx_datetime_raw"] == "2026-12-10 10:01:00"
            )

            # 5. Repeated identical import -> MUST say "No change to the finding"!
            imp2 = client.post(
                f"/api/cases/{cid}/demo/import-bank-variant",
                json={"new_datetime": "2026-12-10 10:01:00", "timestamp_type": "TRANSACTION_TIME", "preset": "CONFLICT"},
                headers=hdr,
            ).json()
            checks["repeat_import_no_change"] = (
                imp2["finding_changed"] is False and "No change to the finding" in imp2["import_note"]
            )

            # 6. Unscripted Tamil / mixed-language follow-up with Model-ON!
            tc0 = time.perf_counter()
            chat = client.post(
                f"/api/cases/{cid}/chat",
                json={"message": followup_q, "use_llm": True},
                headers=hdr,
            ).json()
            chat_ms = round((time.perf_counter() - tc0) * 1000, 1)
            checks["followup_answered_with_cits"] = len(chat.get("citations", [])) >= 2

            # 7. Save updated report version (PDF + DOCX)
            doc_res = client.post(
                f"/api/cases/{cid}/documents/generate",
                json={"template_id": rep_tpl_id, "extra_fields": {"investigating_officer_rank": "Inspector", "recipient_authority": "SP Cyber Crime"}},
                headers=hdr,
            ).json()
            checks["report_saved"] = len(doc_res["generated"]) == 2

            total_s = round(time.perf_counter() - t0, 2)
            all_pass = all(checks.values())
            rec = {
                "trial": trial,
                "lang": lang,
                "followup_query": followup_q,
                "all_pass": all_pass,
                "within_90s": total_s < 90.0,
                "total_s": total_s,
                "chat_latency_ms": chat_ms,
                "selection_mode": chat.get("selection_mode"),
                "fallback_reason": chat.get("fallback_reason"),
                "new_source_ref_label": wc["latest"]["new_source_ref"] if wc else None,
                "repeat_import_note": imp2["import_note"],
                "saved_report_version": doc_res["generated"][0]["version_num"],
                "checks": checks,
            }
            results.append(rec)
            print(f"Trial {trial}: {'PASS' if all_pass else 'FAIL'} | {total_s:.2f}s | mode={rec['selection_mode']} fb={rec['fallback_reason']} ({chat_ms}ms) | new_src={rec['new_source_ref_label']}")

        # Leave demo cleanly reset at baseline for judges!
        client.post(f"/api/cases/{cid}/demo/reset", headers=hdr)
        final_cases = sorted(c["crime_number"] for c in client.get("/api/cases", headers=hdr).json())

    summary = {"judge_facing_cases": final_cases, "trials": results}
    OUT_JSON.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved 3-trial rehearsal report to {OUT_JSON}")


if __name__ == "__main__":
    main()
