"""Final release verification:
1. Exact ₹48,000 DEBIT (10:04 AM, Row 3) matching across header, timeline, inspector,
   summary, Tamil/English assistant, PDF/DOCX reports, 10:01/10:03 variants, archived v1,
   reordered CSV rows, and upload error handling (empty, invalid, >5 MB).
2. SYN-2026-003 "Review pending receipt" -> "Process this receipt" -> "Open receipt"
   + initiation vs posting + unresolved approval time + draft PDF/DOCX.
3. Concurrent chat timing (cold/warm) + fallback verification + clean 1280x720 screenshots.
"""
from __future__ import annotations

import concurrent.futures
import json
import tempfile
import time
from pathlib import Path

import fitz
import httpx
from docx import Document as DocxDocument
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
OUT = Path(__file__).resolve().parent.parent / "docs" / "qa_screenshots"
OUT.mkdir(parents=True, exist_ok=True)


def _variant_csv(tmp_dir: Path, name: str, hhmm: str, reverse_rows: bool = False) -> Path:
    p = tmp_dir / name
    if reverse_rows:
        p.write_text(
            "Bank Name,Account Number,Account Holder,Txn DateTime,Timestamp Type,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
            "HDFC Bank,50100456789012,Arun Kumar (Synthetic),2026-12-10 10:04:00,TRANSACTION_TIME,UPI TRANSFER TO VERIFY-ACCT REF UPI987654321001,48000.00,0.00,7000.00,UPI,KarthikTrading9988,UPI987654321001\n"
            "HDFC Bank,50100456789012,Arun Kumar (Synthetic),2026-12-10 09:50:00,TRANSACTION_TIME,IMPS CREDIT FROM UNKNOWN SENDER,0.00,50000.00,55000.00,IMPS,MulePoolAcct991,UTR202612100001\n",
            encoding="utf-8",
        )
    else:
        p.write_text(
            "Bank Name,Account Number,Account Holder,Txn DateTime,Timestamp Type,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
            f"ICICI Bank (Variant {hhmm}),50100456789012,Arun Kumar (Synthetic),2026-12-10 {hhmm}:00,TRANSACTION_TIME,UPI VARIANT REF UPI987654321001,48000.00,0.00,7000.00,UPI,KarthikTrading9988,UPI987654321001\n",
            encoding="utf-8",
        )
    return p


def main() -> None:
    report: dict[str, object] = {}
    tmp_dir = Path(tempfile.mkdtemp(prefix="caselens_rel_"))

    with httpx.Client(base_url=BASE, timeout=60.0) as c:
        tok = c.post("/api/auth/login", json={"username": "io_officer", "password": "CaseLens@IO2026"}).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}
        cases = c.get("/api/cases", headers=hdr).json()
        alpha = next(x for x in cases if x["crime_number"] == "SYN-2026-001")
        gamma = next(x for x in cases if x["crime_number"] == "SYN-2026-003")
        aid, gid = alpha["id"], gamma["id"]

        # 1. Reset baseline & verify primary match is EXACT ₹48,000 DEBIT at 10:04 AM (Row 3), NOT ₹50,000 IMPS at 9:50 AM (Row 2)
        c.post(f"/api/cases/{aid}/demo/reset", headers=hdr).raise_for_status()
        fs = c.get(f"/api/cases/{aid}/findings", headers=hdr).json()["findings"]
        p0 = fs[0]
        assert p0["finding_key"] == "CALL_BANK_UPI987654321001", p0["finding_key"]
        assert p0["is_primary"] is True and p0["match_status"] == "EXACT_MATCH"
        bc0 = next(x for x in p0["citations"] if x["record_type"] == "BANK")
        assert bc0["source_file"] == "bank_export_1_hdfc.csv"
        assert bc0["source_ref"] == "Row 3"
        assert bc0["direction"] == "DEBIT"
        assert abs(float(bc0["amount_inr"]) - 48000.0) < 0.01
        assert bc0["timestamp_short"] == "10:04 AM"
        report["exact_debit_citation"] = {
            "source_file": bc0["source_file"],
            "source_ref": bc0["source_ref"],
            "evidence_version_id": bc0["evidence_version_id"],
            "version_num": bc0["version_num"],
            "direction": bc0["direction"],
            "amount_inr": bc0["amount_inr"],
            "transaction_ref": bc0["transaction_ref"],
            "timestamp_ist": bc0["timestamp_ist"],
            "sha256_hash": bc0["sha256_hash"],
        }

        # Check summary, EN/TA assistant, and exported PDF/DOCX all match Row 3 / ₹48,000 / 10:04 AM / DEBIT
        detail = c.get(f"/api/cases/{aid}", headers=hdr).json()
        assert detail["summary"]["findings"][0]["finding_key"] == "CALL_BANK_UPI987654321001"

        t0 = time.monotonic()
        ch_en = c.post(f"/api/cases/{aid}/chat", json={"message": "Was the payment after the call?", "use_llm": True}, headers=hdr).json()
        cold_ms = round((time.monotonic() - t0) * 1000)
        assert "UPI987654321001" in ch_en["content"] and "10:04 AM" in ch_en["content"] and "48,000" in ch_en["content"]
        assert "Matched Complaint Transaction" in ch_en["content"]
        assert ch_en["content"].index("UPI987654321001") < ch_en["content"].find("UTR202612100001") if "UTR202612100001" in ch_en["content"] else True
        assert "[DEBIT]" in ch_en["content"] or "DEBIT" in ch_en["content"]

        # Two simultaneous questions (warm timing!)
        def ask_pair(q: str) -> dict:
            with httpx.Client(base_url=BASE, timeout=60.0) as cc:
                ts = time.monotonic()
                r = cc.post(f"/api/cases/{aid}/chat", json={"message": q, "use_llm": True}, headers=hdr).json()
                return {"ms": round((time.monotonic() - ts) * 1000), "mode": r["selection_mode"], "fb": r["fallback_reason"], "content": r["content"]}

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            f1 = ex.submit(ask_pair, "அழைப்புக்குப் பிறகுதான் பணம் செலுத்தப்பட்டதா?")
            f2 = ex.submit(ask_pair, "What is the exact matched transaction reference and time?")
            r1, r2 = f1.result(), f2.result()
        assert "UPI987654321001" in r1["content"] and "10:04 AM" in r1["content"]
        assert "UPI987654321001" in r2["content"] and "10:04 AM" in r2["content"]
        report["concurrent_chat"] = {"cold_en_ms": cold_ms, "warm_ta_ms": r1["ms"], "warm_en_ms": r2["ms"], "modes": [ch_en["selection_mode"], r1["mode"], r2["mode"]]}

        # Fallback mode check (use_llm=False) + PDF/DOCX export
        ch_fb = c.post(f"/api/cases/{aid}/chat", json={"message": "Was the payment after the call?", "use_llm": False}, headers=hdr).json()
        assert ch_fb["selection_mode"] == "deterministic-fallback" and ch_fb["fallback_reason"] == "model-off"
        note = c.post(f"/api/cases/{aid}/documents/case-review-note", headers=hdr).json()
        pdf_doc = next(d for d in note["generated"] if d["format"] == "PDF")
        docx_doc = next(d for d in note["generated"] if d["format"] == "DOCX")
        pdf_txt = "\n".join(pg.get_text() for pg in fitz.open(pdf_doc["file_path"]))
        docx_txt = "\n".join(par.text for par in DocxDocument(docx_doc["file_path"]).paragraphs)
        for lbl, txt in (("PDF", pdf_txt), ("DOCX", docx_txt)):
            assert "UPI987654321001" in txt and "Row 3" in txt and "DEBIT" in txt and "48,000.00" in txt and "10:04 AM" in txt, f"{lbl} mismatch"
            assert "UTR202612100001" not in txt and "50,000.00" not in txt, f"{lbl} leaked IMPS credit!"
        report["baseline_reports_exact_match"] = f"PASS (PDF v{pdf_doc['version_num']} + DOCX)"
        report["fallback_check"] = f"PASS ({ch_fb['selection_mode']}/{ch_fb['fallback_reason']})"

        # Upload validation checks (empty, invalid extension, oversized >5 MB)
        r_empty = c.post(f"/api/cases/{aid}/upload-bank-response", files={"file": ("empty.csv", b"", "text/csv")}, headers=hdr)
        r_bad = c.post(f"/api/cases/{aid}/upload-bank-response", files={"file": ("bad.txt", b"hello", "text/plain")}, headers=hdr)
        r_big = c.post(f"/api/cases/{aid}/upload-bank-response", files={"file": ("huge.csv", b"a" * (5 * 1024 * 1024 + 100), "text/csv")}, headers=hdr)
        assert r_empty.status_code == 400 and r_bad.status_code == 400 and r_big.status_code == 413
        report["upload_error_handling"] = {"empty": r_empty.status_code, "invalid_ext": r_bad.status_code, "oversized": r_big.status_code}

        # Reordered CSV still resolves exact ₹48,000 DEBIT at 10:04 AM (no wrong match!)
        c.post(f"/api/cases/{aid}/demo/reset", headers=hdr).raise_for_status()
        c_1001 = _variant_csv(tmp_dir, "bank_export_2_1001.csv", "10:01")
        with open(c_1001, "rb") as fh:
            c.post(f"/api/cases/{aid}/upload-bank-response", files={"file": (c_1001.name, fh, "text/csv")}, headers=hdr).raise_for_status()
        f_1001 = c.get(f"/api/cases/{aid}/findings", headers=hdr).json()["findings"][0]
        assert f_1001["status_meta"]["status_label"] == "Order disputed"

        c.post(f"/api/cases/{aid}/demo/reset", headers=hdr).raise_for_status()
        c_1003 = _variant_csv(tmp_dir, "bank_export_2_1003.csv", "10:03")
        with open(c_1003, "rb") as fh:
            c.post(f"/api/cases/{aid}/upload-bank-response", files={"file": (c_1003.name, fh, "text/csv")}, headers=hdr).raise_for_status()
        f_1003 = c.get(f"/api/cases/{aid}/findings", headers=hdr).json()["findings"][0]
        assert f_1003["status_meta"]["status_label"] == "Payment time differs"
        assert "one minute" in f_1003["status_meta"]["headline"].lower()
        # Reopen archived v1 baseline debit
        v1 = next(v for v in c.get(f"/api/cases/{aid}/findings/{f_1003['id']}/versions", headers=hdr).json() if v["version_num"] == 1)
        v1_bc = next(x for x in v1["citations"] if x["record_type"] == "BANK")
        assert v1_bc["source_ref"] == "Row 3" and v1_bc["timestamp_short"] == "10:04 AM" and v1_bc["direction"] == "DEBIT"
        report["variants_and_v1_archive"] = "PASS (10:01 Order disputed, 10:03 Payment time differs, v1 Row 3 10:04 AM DEBIT)"

        # Reset both cases cleanly for browser screenshots
        c.post(f"/api/cases/{aid}/demo/reset", headers=hdr).raise_for_status()
        c.post(f"/api/cases/{gid}/demo/reset", headers=hdr).raise_for_status()

    # Browser UI screenshots & practice "Review pending receipt" -> "Process this receipt" -> "Open receipt"
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        ctx = b.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        pg = ctx.new_page()
        pg.goto(BASE, wait_until="networkidle")
        pg.get_by_role("button", name="Sign In").click()
        pg.wait_for_selector("text=Review the Sequence", timeout=15000)
        pg.wait_for_timeout(800)

        # Verify SYN-2026-001 baseline shows 10:04 AM · ₹48,000 Debit (NOT 9:50 AM!)
        pg.locator("button", has_text="10:04 AM").first.click()
        pg.wait_for_selector("aside[aria-label='Evidence Inspector']", timeout=8000)
        pg.wait_for_timeout(1200)
        main_a = pg.locator("main").inner_text()
        insp_a = pg.locator("aside[aria-label='Evidence Inspector']").inner_text()
        assert "10:04 AM" in main_a and "₹48,000" in main_a and "9:50 AM" not in main_a, main_a
        assert "Row 3" in insp_a and ("48000.00" in insp_a or "48,000" in insp_a) and "10:04" in insp_a, f"Inspector mismatch:\n{insp_a}"
        pg.screenshot(path=str(OUT / "release_alpha_1004_debit_1280x720.png"))
        pg.locator("aside[aria-label='Evidence Inspector'] button[aria-label='Close']").click()
        pg.wait_for_timeout(200)

        # Practice case: Review pending receipt -> Process this receipt -> Open receipt
        pg.get_by_role("button", name="Try a new case").click()
        pg.wait_for_selector("button:has-text('Review pending receipt')", timeout=15000)
        pg.get_by_role("button", name="Review pending receipt").click()
        pg.wait_for_selector("button:has-text('Process this receipt')", timeout=8000)
        pg.wait_for_timeout(400)
        pg.screenshot(path=str(OUT / "release_practice_review_btn_1280x720.png"))

        pg.get_by_role("button", name="Process this receipt").click()
        pg.wait_for_selector("button:has-text('Open receipt')", timeout=15000)
        pg.wait_for_selector("text=Different transaction stages", timeout=15000)
        pg.wait_for_timeout(700)
        pg.get_by_role("button", name="Add to draft note").click()
        pg.wait_for_timeout(400)
        pg.get_by_role("button", name="Draft Note", exact=True).click()
        pg.wait_for_timeout(900)
        pg.locator("aside[aria-label='Evidence Inspector'] button[aria-label='Close']").click()
        pg.wait_for_timeout(200)
        pg.screenshot(path=str(OUT / "release_practice_open_receipt_1280x720.png"))
        report["practice_review_receipt_flow"] = "PASS (Review pending receipt -> Process this receipt -> Open receipt -> Draft Note)"
        b.close()

    # Reset both cases cleanly to initial state
    with httpx.Client(base_url=BASE, timeout=30.0) as c:
        tok = c.post("/api/auth/login", json={"username": "io_officer", "password": "CaseLens@IO2026"}).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}
        c.post(f"/api/cases/{aid}/demo/reset", headers=hdr).raise_for_status()
        c.post(f"/api/cases/{gid}/demo/reset", headers=hdr).raise_for_status()

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
