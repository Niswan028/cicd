"""End-to-end verification of data-driven ReviewSequenceView, collapsed Evidence Inspector,
edited Bank Export B (10:03 AM) upload, archived v1 revision, and Case Review Note agreement."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import fitz
import httpx
from docx import Document as DocxDocument
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
OUT = Path(__file__).resolve().parent.parent / "docs" / "qa_screenshots"
OUT.mkdir(parents=True, exist_ok=True)


def make_edited_1003_csv() -> Path:
    tmp_dir = Path(tempfile.mkdtemp(prefix="caselens_1003_"))
    p = tmp_dir / "bank_export_2_edited_1003.csv"
    p.write_text(
        "Bank Name,Account Number,Account Holder,Txn DateTime,Timestamp Type,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
        "ICICI Bank (Edited B),50100456789012,Arun Kumar (Synthetic),2026-12-10 10:03:00,TRANSACTION_TIME,UPI EDITED MIRROR REF UPI987654321001,48000.00,0.00,7000.00,UPI,KarthikTrading9988,UPI987654321001\n",
        encoding="utf-8",
    )
    return p


def main() -> None:
    results: dict[str, str] = {}
    console_errors: dict[str, list[str]] = {}
    edited_csv = make_edited_1003_csv()

    # Clean baseline via API first
    with httpx.Client(base_url=BASE, timeout=60.0) as c:
        tok = c.post("/api/auth/login", json={"username": "io_officer", "password": "CaseLens@IO2026"}).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}
        alpha = next(x for x in c.get("/api/cases", headers=hdr).json() if x["crime_number"] == "SYN-2026-001")
        cid = alpha["id"]
        c.post(f"/api/cases/{cid}/demo/reset", headers=hdr).raise_for_status()
        f_base = next(f for f in c.get(f"/api/cases/{cid}/findings", headers=hdr).json()["findings"] if f["finding_key"] == "CALL_BANK_UPI987654321001")
        v1_title = f_base["title"]
        v1_bank_a = next(x for x in f_base["citations"] if x["source_file"] == "bank_export_1_hdfc.csv")
        assert v1_bank_a["timestamp_short"] == "10:04 AM", v1_bank_a
        assert v1_bank_a["timezone_known"] is False, v1_bank_a
        assert v1_bank_a["timestamp_type_explicit"] is False, v1_bank_a
        results["baseline_metadata"] = f"PASS ({v1_title})"

    # Playwright UI verification across upload, timeline ticks, collapsed/open inspector, archived v1 & note
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        page = ctx.new_page()
        errs: list[str] = []
        page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)

        page.goto(BASE, wait_until="networkidle")
        page.get_by_role("button", name="Sign In").click()
        page.wait_for_selector("text=Review the Sequence", timeout=15000)
        page.wait_for_timeout(800)

        # 1. Confirm Evidence Inspector is COLLAPSED before any citation is clicked
        insp_count_before = page.locator("aside[aria-label='Evidence Inspector']").count()
        insp_text_before = page.locator("text=Click any timestamp or source record").count()
        assert insp_count_before == 0 and insp_text_before == 0, (insp_count_before, insp_text_before)
        results["inspector_collapsed_initially"] = "PASS"

        # 2. Upload edited Bank Export B (10:03 AM) via real file upload UI
        page.get_by_role("button", name="Add bank response").click()
        page.wait_for_timeout(200)
        page.set_input_files("#upload-bank-resp", str(edited_csv))
        page.wait_for_selector("text=10:03 AM", timeout=15000)
        page.wait_for_timeout(900)

        body_txt = page.locator("main").inner_text()
        assert "10:03 AM" in body_txt, "Timeline missing 10:03 AM"
        assert "10:04 AM" in body_txt, "Timeline missing 10:04 AM"
        assert "10:02 AM" in body_txt, "Timeline missing 10:02 AM"
        assert "10:00 AM" not in body_txt, "Hardcoded 10:00 AM tick leaked into timeline!"
        assert "10:01 AM" not in body_txt, "Hardcoded 10:01 AM tick leaked into timeline!"
        assert "both exports place payment after" in body_txt.lower(), f"Missing both-after summary:\n{body_txt}"
        assert "1 minute timestamp difference" in body_txt.lower() or "timestamp difference (1 minute)" in body_txt.lower(), body_txt
        assert "10:02 AM call → 10:03 AM pay (+1 min)" in body_txt, body_txt
        assert "10:02 AM call → 10:04 AM pay (+2 min)" in body_txt, body_txt
        results["ui_1003_timeline_and_delta"] = "PASS"

        page.screenshot(path=str(OUT / "edited_1003_collapsed_1280x720.png"))

        # 3. Expand to 1440x900, click 10:03 AM marker -> verify Evidence Inspector opens and agrees
        page.set_viewport_size({"width": 1440, "height": 900})
        page.wait_for_timeout(300)
        page.locator("button", has_text="10:03 AM ★").first.click()
        page.wait_for_selector("aside[aria-label='Evidence Inspector']", timeout=10000)
        page.wait_for_timeout(600)
        insp_1003 = page.locator("aside[aria-label='Evidence Inspector']").inner_text()
        assert "2026-12-10 10:03:00" in insp_1003, insp_1003
        assert "10-Dec-2026 10:03 AM IST" in insp_1003, insp_1003
        assert "Not specified in file" in insp_1003, insp_1003
        assert "Transaction Time" in insp_1003, insp_1003
        assert "not explicit in file" not in insp_1003.lower(), insp_1003
        results["inspector_1003_agrees"] = "PASS"
        page.screenshot(path=str(OUT / "edited_1003_inspector_1440x900.png"))

        # 4. Click 10:04 AM marker -> verify Bank Export A flags implicit timestamp type AND unknown TZ
        page.locator("button", has_text="10:04 AM").first.click()
        page.wait_for_timeout(700)
        insp_1004 = page.locator("aside[aria-label='Evidence Inspector']").inner_text()
        assert "2026-12-10 10:04:00" in insp_1004, insp_1004
        assert "Not specified in file" in insp_1004, insp_1004
        assert "not explicit in file" in insp_1004.lower(), insp_1004
        results["inspector_1004_metadata"] = "PASS"

        # 5. Reopen archived v1 revision -> confirm original baseline headline & single-sequence 10:02->10:04 (no Bank Export B marker!)
        page.get_by_role("button", name="v1", exact=True).click()
        page.wait_for_timeout(500)
        v1_ui = page.locator("main").inner_text()
        assert "Viewing archived finding revision v1" in v1_ui, v1_ui
        assert "10:04 AM" in v1_ui and "10:02 AM" in v1_ui, v1_ui
        assert page.locator("button", has_text="10:03 AM").count() == 0, "v2 Bank Export B marker leaked into archived v1!"
        assert "10:03 AM ★" not in v1_ui, "v2 New row badge leaked into archived v1!"
        assert "Payment (10:04 AM) recorded after call (10:02 AM)" in v1_ui, v1_ui
        results["archived_v1_reopen"] = "PASS"
        page.set_viewport_size({"width": 1280, "height": 720})
        page.wait_for_timeout(300)
        page.screenshot(path=str(OUT / "edited_1003_archived_v1_1280x720.png"))

        # Close inspector and verify it collapses completely again
        page.locator("aside[aria-label='Evidence Inspector'] button[aria-label='Close']").click()
        page.wait_for_timeout(200)
        assert page.locator("aside[aria-label='Evidence Inspector']").count() == 0
        results["inspector_recollapses"] = "PASS"

        # Switch back to v2 and export Draft Case Review Note
        page.get_by_role("button", name="v2", exact=True).click()
        page.wait_for_timeout(300)
        page.get_by_role("button", name="Draft Note", exact=True).click()
        page.wait_for_timeout(1200)

        console_errors["ui_flow"] = errs
        browser.close()

    # 6. Verify exported PDF + DOCX agree with headline, 10:03 vs 10:04, both-after call, 1-min delta, and metadata
    with httpx.Client(base_url=BASE, timeout=60.0) as c:
        tok = c.post("/api/auth/login", json={"username": "io_officer", "password": "CaseLens@IO2026"}).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}
        alpha = next(x for x in c.get("/api/cases", headers=hdr).json() if x["crime_number"] == "SYN-2026-001")
        cid = alpha["id"]

        findings = c.get(f"/api/cases/{cid}/findings", headers=hdr).json()["findings"]
        f_cur = next(f for f in findings if f["finding_key"] == "CALL_BANK_UPI987654321001")
        vers = c.get(f"/api/cases/{cid}/findings/{f_cur['id']}/versions", headers=hdr).json()
        assert len(vers) == 2, f"Expected 2 versions, got {len(vers)}"
        # Confirm v1 archived citation still resolves its exact SHA-256 bytes!
        v1_row = next(v for v in vers if v["version_num"] == 1)
        v1_bank_cit = next(x for x in v1_row["citations"] if x["record_type"] == "BANK")
        v1_src = c.get(
            f"/api/cases/{cid}/source",
            params={
                "source_file": v1_bank_cit["source_file"],
                "source_ref": v1_bank_cit["source_ref"],
                "evidence_version_id": v1_bank_cit["evidence_version_id"],
            },
            headers=hdr,
        ).json()
        assert v1_src["file"]["sha256_hash"] == v1_bank_cit["sha256_hash"]
        results["archived_v1_sha256"] = "PASS"

        # Verify PDF & DOCX note contents
        docs = c.get(f"/api/cases/{cid}/documents", headers=hdr).json()
        pdf_doc = next(d for d in docs if d["title"] == "Case Review Note" and d["format"] == "PDF")
        docx_doc = next(d for d in docs if d["title"] == "Case Review Note" and d["format"] == "DOCX")
        pdoc = fitz.open(pdf_doc["file_path"])
        pdf_txt = "\n".join(pg.get_text() for pg in pdoc)
        assert len(pdoc) == 1, f"Expected 1-page PDF, got {len(pdoc)}"
        docx_txt = "\n".join(par.text for par in DocxDocument(docx_doc["file_path"]).paragraphs)

        for label, txt in (("PDF", pdf_txt), ("DOCX", docx_txt)):
            assert "10:03 AM" in txt, f"{label} missing 10:03 AM"
            assert "10:04 AM" in txt, f"{label} missing 10:04 AM"
            assert "10:02 AM" in txt, f"{label} missing 10:02 AM"
            assert "1 minute" in txt.lower(), f"{label} missing 1 minute difference"
            assert "after" in txt.lower(), f"{label} missing 'after' relation"
            assert "not explicit in file" in txt.lower(), f"{label} missing implicit type note"
            assert "not specified in file" in txt.lower(), f"{label} missing unknown TZ note"
            assert f"Finding Version: v{f_cur['current_version']}" in txt, f"{label} missing finding version"
        results["exported_note_pdf_docx_agree"] = f"PASS (1-page PDF v{pdf_doc['version_num']} + DOCX)"

        # Clean reset back to baseline for judges
        c.post(f"/api/cases/{cid}/demo/reset", headers=hdr).raise_for_status()

    print("RESULTS:", json.dumps(results, indent=2))
    print("CONSOLE_ERRORS:", json.dumps(console_errors, indent=2))


if __name__ == "__main__":
    main()
