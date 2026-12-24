"""Verify all 5 record scenarios, Tamil chat, real activity timeline, 1-page note, and 1280x720 / 1440x900 UI."""
from __future__ import annotations

import json
from pathlib import Path

import fitz
import httpx
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
OUT = Path(__file__).resolve().parent.parent / "docs" / "qa_screenshots"
OUT.mkdir(parents=True, exist_ok=True)


def run_api_tests() -> dict:
    results = {}
    with httpx.Client(base_url=BASE, timeout=60.0) as c:
        tok = c.post("/api/auth/login", json={"username": "io_officer", "password": "CaseLens@IO2026"}).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}
        alpha = next(x for x in c.get("/api/cases", headers=hdr).json() if x["crime_number"] == "SYN-2026-001")
        cid = alpha["id"]

        # Verify header fields
        assert alpha["reporting_channel"] == "NCRP / 1930 (Synthetic Demo)"
        assert alpha["ncrp_ack_masked"] == "NCRP-2026-****-4821"
        assert (alpha.get("csr_number") or "") == ""  # UI renders "Not recorded"
        results["case_header_fields"] = "PASS"

        # Reset baseline -> Bank Export B awaited
        c.post(f"/api/cases/{cid}/demo/reset", headers=hdr).raise_for_status()
        act0 = c.get(f"/api/cases/{cid}/activity", headers=hdr).json()
        assert any(a["state"] == "AWAITED" for a in act0)
        results["baseline_activity_awaited"] = "PASS"

        f_base = next(f for f in c.get(f"/api/cases/{cid}/findings", headers=hdr).json()["findings"] if f["finding_key"] == "CALL_BANK_UPI987654321001")
        old_b1 = next(x for x in f_base["citations"] if x["source_file"] == "bank_export_1_hdfc.csv")

        # 1. Conflicting records (10:01 vs 10:04)
        imp_c = c.post(f"/api/cases/{cid}/demo/import-bank-variant", json={"new_datetime": "2026-12-10 10:01:00", "timestamp_type": "TRANSACTION_TIME", "preset": "CONFLICT"}, headers=hdr).json()
        assert imp_c["parse_result"]["disputed_count"] >= 1
        assert "bank_export_2_icici.csv" in imp_c["what_changed"][0]["latest"]["new_source_ref"]
        results["conflicting_records"] = "PASS"

        # 2. Repeated identical import -> "No change to the finding"
        imp_rep = c.post(f"/api/cases/{cid}/demo/import-bank-variant", json={"new_datetime": "2026-12-10 10:01:00", "timestamp_type": "TRANSACTION_TIME", "preset": "CONFLICT"}, headers=hdr).json()
        assert imp_rep["finding_changed"] is False
        results["repeated_import_no_change"] = "PASS"

        # 3. Different event types (INITIATION vs SETTLEMENT)
        imp_de = c.post(f"/api/cases/{cid}/demo/import-bank-variant", json={"new_datetime": "2026-12-10 10:01:00", "timestamp_type": "INITIATION_TIME", "preset": "DIFFERENT_EVENTS"}, headers=hdr).json()
        f_de = next(f for f in c.get(f"/api/cases/{cid}/findings", headers=hdr).json()["findings"] if f["finding_key"] == "CALL_BANK_UPI987654321001")
        assert f_de["relationship_type"] == "DIFFERENT_EVENTS"
        results["different_event_types"] = "PASS"

        # 4. Agreeing records (10:04 vs 10:04)
        imp_ag = c.post(f"/api/cases/{cid}/demo/import-bank-variant", json={"new_datetime": "2026-12-10 10:04:00", "timestamp_type": "TRANSACTION_TIME", "preset": "AGREE"}, headers=hdr).json()
        f_ag = next(f for f in c.get(f"/api/cases/{cid}/findings", headers=hdr).json()["findings"] if f["finding_key"] == "CALL_BANK_UPI987654321001")
        assert f_ag["relationship_type"] == "AGREES"
        results["agreeing_records"] = "PASS"

        # 5. Archived citation & missing timezone gap check
        old_src = c.get(f"/api/cases/{cid}/source", params={"source_file": old_b1["source_file"], "source_ref": old_b1["source_ref"], "evidence_version_id": old_b1["evidence_version_id"]}, headers=hdr).json()
        assert old_src["file"]["sha256_hash"] == old_b1["sha256_hash"]
        assert "Not specified" in old_src["timestamp_meta"]["timezone"]
        results["archived_citation_and_missing_tz"] = "PASS"

        # Exact Tamil follow-up via local Ollama
        tq = "அழைப்புக்குப் பிறகுதான் பணம் செலுத்தப்பட்டதா? எந்தப் பதிவைச் சரிபார்க்க வேண்டும்?"
        ch = c.post(f"/api/cases/{cid}/chat", json={"message": tq, "use_llm": True}, headers=hdr).json()
        assert len(ch["citations"]) >= 2
        results["tamil_chat"] = f"PASS ({ch['selection_mode']}, fb={ch['fallback_reason']}, cits={len(ch['citations'])})"

        # One-page draft Case Review Note PDF
        crn = c.post(f"/api/cases/{cid}/documents/case-review-note", headers=hdr).json()
        pdf_doc = next(d for d in crn["generated"] if d["format"] == "PDF")
        pdoc = fitz.open(pdf_doc["file_path"])
        assert len(pdoc) == 1
        results["one_page_draft_note"] = f"PASS (1 page, v{pdf_doc['version_num']})"

        # Reset back to clean baseline for screenshots & judges
        c.post(f"/api/cases/{cid}/demo/reset", headers=hdr).raise_for_status()
    return results


def capture_screens() -> dict:
    errs = {}
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)

        # 1280x720 baseline above-the-fold check!
        c1 = b.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        p1 = c1.new_page()
        e1 = []
        p1.on("console", lambda m: e1.append(m.text) if m.type == "error" else None)
        p1.goto(BASE, wait_until="networkidle")
        p1.get_by_role("button", name="Sign In").click()
        p1.wait_for_timeout(1500)
        p1.screenshot(path=str(OUT / "final_baseline_1280x720.png"))
        errs["1280x720_baseline"] = len(e1)
        c1.close()

        # 1440x900 Disputed split timeline + warm off-white Evidence Inspector + Tamil chat!
        c2 = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1.5)
        p2 = c2.new_page()
        e2 = []
        p2.on("console", lambda m: e2.append(m.text) if m.type == "error" else None)
        p2.goto(BASE, wait_until="networkidle")
        p2.get_by_role("button", name="Sign In").click()
        p2.wait_for_timeout(1300)
        p2.get_by_role("button", name="Add bank response").click()
        p2.wait_for_timeout(250)
        p2.get_by_role("button", name="Sample CSV — 10:01 AM (Disputed)").click()
        p2.wait_for_timeout(1600)
        p2.locator("button", has_text="10:01 ★").first.click()
        p2.wait_for_timeout(700)
        p2.get_by_role("button", name="அழைப்புக்குப் பிறகுதான் பணம் செலுத்தப்பட்டதா? எந்தப் பதிவைச் சரிபார்க்க வேண்டும்?").click()
        p2.wait_for_selector("text=Checking records locally...", state="detached", timeout=25000)
        p2.wait_for_timeout(400)
        p2.screenshot(path=str(OUT / "final_disputed_1440x900.png"))
        errs["1440x900_disputed"] = len(e2)
        # Reset cleanly for judges
        p2.get_by_role("button", name="Reset synthetic session").click()
        p2.wait_for_timeout(1200)
        c2.close()
        b.close()
    return errs


if __name__ == "__main__":
    api_res = run_api_tests()
    print("API RESULTS:", json.dumps(api_res, indent=2))
    ui_errs = capture_screens()
    print("UI CONSOLE ERRORS:", json.dumps(ui_errs))
