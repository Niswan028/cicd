"""End-to-end verification of the redesigned CaseLens officer workspace."""
from __future__ import annotations

import io
from pathlib import Path

import fitz
import httpx
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
OUT = Path(__file__).resolve().parent.parent / "docs" / "qa_screenshots"
OUT.mkdir(parents=True, exist_ok=True)


def verify_api() -> None:
    with httpx.Client(base_url=BASE, timeout=60.0) as c:
        tok = c.post("/api/auth/login", json={"username": "io_officer", "password": "CaseLens@IO2026"}).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}
        alpha = next(x for x in c.get("/api/cases", headers=hdr).json() if x["crime_number"] == "SYN-2026-001")
        cid = alpha["id"]
        print("CASE:", alpha["title"], "| REF:", alpha["complaint_ref"], "| AMT:", alpha["reported_amount_inr"])
        assert alpha["title"] == "Bank-support impersonation complaint"

        # Reset to clean baseline
        c.post(f"/api/cases/{cid}/demo/reset", headers=hdr).raise_for_status()
        f0 = next(f for f in c.get(f"/api/cases/{cid}/findings", headers=hdr).json()["findings"] if f["finding_key"] == "CALL_BANK_UPI987654321001")
        b1_cit = next(x for x in f0["citations"] if x["source_file"] == "bank_export_1_hdfc.csv")

        # Real multipart upload of a judge-edited CSV!
        edited_csv = (
            "Bank Name,Account Number,Account Holder,Txn DateTime,Timestamp Type,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
            "ICICI Judge Edited,50100456789012,Arun Kumar (Synthetic),2026-12-10 10:01:00,TRANSACTION_TIME,JUDGE EDITED CONFLICT UPI987654321001,48000.00,0.00,7000.00,UPI,KarthikTrading9988,UPI987654321001\n"
        ).encode("utf-8")
        up = c.post(
            f"/api/cases/{cid}/upload-bank-response",
            files={"file": ("judge_edit_b2.csv", io.BytesIO(edited_csv), "text/csv")},
            headers=hdr,
        )
        up.raise_for_status()
        up_j = up.json()
        print("UPLOAD:", up_j["imported_file"], "| disputed:", up_j["parse_result"]["disputed_count"], "| note:", up_j["import_note"])
        assert up_j["parse_result"]["disputed_count"] >= 1

        # Verify previous citation STILL opens original archived row + timestamp_meta!
        old_src = c.get(
            f"/api/cases/{cid}/source",
            params={
                "source_file": b1_cit["source_file"],
                "source_ref": b1_cit["source_ref"],
                "evidence_version_id": b1_cit["evidence_version_id"],
            },
            headers=hdr,
        ).json()
        assert old_src["file"]["sha256_hash"] == b1_cit["sha256_hash"]
        assert old_src["timestamp_meta"]["original_timestamp"] == "2026-12-10 10:04:00"
        print("OLD CITATION TS_META:", old_src["timestamp_meta"])

        # Save officer note & review status
        f_disp = next(f for f in c.get(f"/api/cases/{cid}/findings", headers=hdr).json()["findings"] if f["finding_key"] == "CALL_BANK_UPI987654321001")
        fid = f_disp["id"]
        rv = c.patch(
            f"/api/cases/{cid}/findings/{fid}/review",
            json={"officer_note": "Requested timezone and settlement log from both banks.", "review_status": "NEEDS_VERIFICATION"},
            headers=hdr,
        )
        rv.raise_for_status()

        # Exact Tamil question!
        tq = "இந்தப் பணப்பரிவர்த்தனை அழைப்புக்குப் பிறகு நடந்ததா? எந்தப் பதிவைச் சரிபார்க்க வேண்டும்?"
        ch = c.post(f"/api/cases/{cid}/chat", json={"message": tq, "use_llm": True}, headers=hdr).json()
        print("TAMIL AGENT:", ch["selection_mode"], "| fb:", ch["fallback_reason"], "| cits:", len(ch["citations"]))
        assert len(ch["citations"]) >= 2

        # Export one-page Case Review Note PDF + DOCX!
        crn = c.post(f"/api/cases/{cid}/documents/case-review-note", headers=hdr)
        crn.raise_for_status()
        pdf_doc = next(d for d in crn.json()["generated"] if d["format"] == "PDF")
        pdoc = fitz.open(pdf_doc["file_path"])
        ptxt = "\n".join(p.get_text("text") for p in pdoc)
        print("CASE REVIEW NOTE PAGES:", len(pdoc), "| FILE:", pdf_doc["file_name"])
        assert len(pdoc) == 1, f"Expected 1 page, got {len(pdoc)}"
        assert "Requested timezone and settlement log" in ptxt
        assert "DISPUTED" in ptxt.upper()
        assert "I received a call" in ptxt

        # Clean temporary uploaded judge_edit_b2.csv and reset cleanly
        je = Path(alpha["evidence_folder"]) / "judge_edit_b2.csv"
        if je.exists():
            je.unlink()
        c.post(f"/api/cases/{cid}/demo/reset", headers=hdr).raise_for_status()
        print("API REDESIGN CHECKS PASSED!")


def capture_ui() -> None:
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)

        # 1. Baseline 1280x720
        ctx1 = b.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        p1 = ctx1.new_page()
        errs1 = []
        p1.on("console", lambda m: errs1.append(m.text) if m.type == "error" else None)
        p1.goto(BASE, wait_until="networkidle")
        p1.get_by_role("button", name="Sign In").click()
        p1.wait_for_timeout(1500)
        p1.screenshot(path=str(OUT / "redesign_baseline_1280x720.png"))
        print("Baseline 1280x720 console_errors:", len(errs1), errs1[:3])
        ctx1.close()

        # 2. Disputed + Light Evidence Inspector + Tamil Agent at 1440x900
        ctx2 = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1.5)
        p2 = ctx2.new_page()
        errs2 = []
        p2.on("console", lambda m: errs2.append(m.text) if m.type == "error" else None)
        p2.goto(BASE, wait_until="networkidle")
        p2.get_by_role("button", name="Sign In").click()
        p2.wait_for_timeout(1400)
        p2.get_by_role("button", name="Add bank response").click()
        p2.wait_for_timeout(300)
        p2.get_by_role("button", name="Bank Export B — 10:01 AM (Disputed)").click()
        p2.wait_for_timeout(1600)
        # Click Bank Export B on dark timeline to open light Evidence Inspector
        p2.locator("button", has_text="Export B").first.click()
        p2.wait_for_timeout(600)
        p2.screenshot(path=str(OUT / "redesign_disputed_1440x900.png"))
        print("Disputed 1440x900 console_errors:", len(errs2), errs2[:3])
        # Reset cleanly back to baseline!
        p2.get_by_role("button", name="Reset demo").click()
        p2.wait_for_timeout(1400)
        ctx2.close()
        b.close()


if __name__ == "__main__":
    verify_api()
    capture_ui()
