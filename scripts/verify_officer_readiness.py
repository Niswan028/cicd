"""Final Officer-Readiness Acceptance Checks:
1. Original ₹48,000 case (SYN-2026-001) with 10:01, 10:02, 10:03, 10:04 Bank Export B variants
   + Verify next panel + Open source + Add to draft note (unresolved!) + older revision restoration.
2. Independent ₹18,750 courier practice case (SYN-2026-003) from reset at 1280x720
   + complaint -> awaiting receipt -> import -> Different transaction stages -> approval unresolved
   + Draft Note + Check your review + isolated reset (SYN-2026-001 untouched!).
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import fitz
import httpx
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
OUT = Path(__file__).resolve().parent.parent / "docs" / "qa_screenshots"
OUT.mkdir(parents=True, exist_ok=True)


def make_variant_csv(tmp_dir: Path, minute_str: str) -> Path:
    p = tmp_dir / f"bank_export_2_var_{minute_str.replace(':', '')}.csv"
    p.write_text(
        "Bank Name,Account Number,Account Holder,Txn DateTime,Timestamp Type,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
        f"ICICI Bank (Variant {minute_str}),50100456789012,Arun Kumar (Synthetic),2026-12-10 {minute_str}:00,TRANSACTION_TIME,UPI VARIANT REF UPI987654321001,48000.00,0.00,7000.00,UPI,KarthikTrading9988,UPI987654321001\n",
        encoding="utf-8",
    )
    return p


def check_original_variants(c: httpx.Client, hdr: dict[str, str], cid: int) -> dict[str, str]:
    res = {}
    tmp_dir = Path(tempfile.mkdtemp(prefix="caselens_variants_"))

    expected = {
        "10:01": ("Order disputed", "before the call", "after"),
        "10:02": ("Order unconfirmed", "same minute as the call", None),
        "10:03": ("Payment time differs", "Both bank exports place the payment after the call, assuming IST. They differ by one minute.", None),
        "10:04": ("Payment recorded after call", "Both bank exports agree", None),
    }

    for hhmm, (exp_label, exp_phrase, exp_extra) in expected.items():
        c.post(f"/api/cases/{cid}/demo/reset", headers=hdr).raise_for_status()
        csv_path = make_variant_csv(tmp_dir, hhmm)
        with open(csv_path, "rb") as fh:
            up = c.post(
                f"/api/cases/{cid}/upload-bank-response",
                files={"file": (csv_path.name, fh, "text/csv")},
                headers=hdr,
            )
            up.raise_for_status()
        f_cur = next(f for f in c.get(f"/api/cases/{cid}/findings", headers=hdr).json()["findings"] if f["finding_key"] == "CALL_BANK_UPI987654321001")
        sm = f_cur["status_meta"]
        assert sm["status_label"] == exp_label, f"{hhmm}: expected {exp_label!r}, got {sm['status_label']!r}"
        assert exp_phrase.lower() in sm["headline"].lower(), f"{hhmm}: missing {exp_phrase!r} in {sm['headline']!r}"
        if exp_extra:
            assert exp_extra.lower() in sm["headline"].lower(), f"{hhmm}: missing {exp_extra!r}"
        if hhmm == "10:02":
            low_h = sm["headline"].lower()
            assert "earlier" not in low_h and "later" not in low_h and "before" not in low_h and "after" not in low_h, f"10:02 wrongly described as earlier/later: {sm['headline']}"
        assert sm["assuming_ist"] is True, f"{hhmm}: expected assuming_ist=True"
        assert len(sm["omitted_tz_sources"]) >= 1

        # Queue verify question to draft & export note -> confirm agreement!
        c.post(
            f"/api/cases/{cid}/draft-verification-items",
            json={
                "question": sm["verify_question"],
                "source_file": sm["verify_source_citation"]["source_file"],
                "source_ref": sm["verify_source_citation"]["source_ref"],
                "evidence_version_id": sm["verify_source_citation"].get("evidence_version_id"),
                "record_type": "BANK",
                "excerpt": sm["verify_source_citation"]["excerpt"],
            },
            headers=hdr,
        ).raise_for_status()

        note = c.post(f"/api/cases/{cid}/documents/case-review-note", headers=hdr).json()
        pdf_doc = next(d for d in note["generated"] if d["format"] == "PDF")
        pdf_txt = "\n".join(pg.get_text() for pg in fitz.open(pdf_doc["file_path"]))
        assert exp_label in pdf_txt, f"{hhmm} PDF missing {exp_label!r}"
        assert exp_phrase.lower() in pdf_txt.lower(), f"{hhmm} PDF missing {exp_phrase!r}"
        assert "Assuming IST" in pdf_txt, f"{hhmm} PDF missing Assuming IST"
        assert "[Unresolved" in pdf_txt, f"{hhmm} PDF missing queued unresolved verify item"

        # Confirm archived v1 still resolves original SHA-256 and baseline wording!
        vers = c.get(f"/api/cases/{cid}/findings/{f_cur['id']}/versions", headers=hdr).json()
        v1 = next(v for v in vers if v["version_num"] == 1)
        assert v1["status_meta"]["status_label"] == "Payment recorded after call", v1["status_meta"]
        v1_bank = next(x for x in v1["citations"] if x["record_type"] == "BANK")
        v1_src = c.get(
            f"/api/cases/{cid}/source",
            params={"source_file": v1_bank["source_file"], "source_ref": v1_bank["source_ref"], "evidence_version_id": v1_bank["evidence_version_id"]},
            headers=hdr,
        ).json()
        assert v1_src["file"]["sha256_hash"] == v1_bank["sha256_hash"]
        res[f"variant_{hhmm}"] = f"PASS ({exp_label} | PDF v{pdf_doc['version_num']})"
    return res


def run_ui_checks() -> tuple[dict[str, str], list[str]]:
    res: dict[str, str] = {}
    errs: list[str] = []
    tmp_dir = Path(tempfile.mkdtemp(prefix="caselens_ui_1003_"))
    csv_1003 = make_variant_csv(tmp_dir, "10:03")

    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        ctx = b.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        page = ctx.new_page()
        page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)

        page.goto(BASE, wait_until="networkidle")
        page.get_by_role("button", name="Sign In").click()
        page.wait_for_selector("text=Review the Sequence", timeout=15000)
        page.wait_for_timeout(700)

        # Reset SYN-2026-001 and upload 10:03 via UI
        page.get_by_role("button", name="Reset synthetic session").click()
        page.wait_for_timeout(1200)
        page.get_by_role("button", name="Add bank response").click()
        page.wait_for_timeout(200)
        page.set_input_files("#upload-bank-resp", str(csv_1003))
        page.wait_for_selector("text=Payment time differs", timeout=15000)
        page.wait_for_timeout(700)

        main_txt = page.locator("main").inner_text()
        assert "Both bank exports place the payment after the call, assuming IST. They differ by one minute." in main_txt
        assert "Assuming IST" in main_txt
        assert "Verify next" in main_txt
        assert page.get_by_role("button", name="Open source").is_visible()
        assert page.get_by_role("button", name="Add to draft note").is_visible()

        # Verify Open source + Add to draft note (without resolving!)
        page.get_by_role("button", name="Add to draft note").click()
        page.wait_for_timeout(600)
        assert "Queued for draft note (1 unresolved)" in page.locator("main").inner_text()
        page.screenshot(path=str(OUT / "readiness_1003_1280x720.png"))
        page.get_by_role("button", name="Open source").click()
        page.wait_for_selector("aside[aria-label='Evidence Inspector']", timeout=8000)
        page.locator("aside[aria-label='Evidence Inspector'] button[aria-label='Close']").click()
        page.wait_for_timeout(200)
        res["ui_1003_verify_next_1280x720"] = "PASS"

        # 2. Try a new case -> Independent ₹18,750 courier practice case from reset at 1280x720
        page.get_by_role("button", name="Try a new case").click()
        page.wait_for_selector("text=Courier support impersonation complaint", timeout=15000)
        page.wait_for_timeout(600)
        page.get_by_role("button", name="Reset practice case").click()
        page.wait_for_timeout(1300)

        prac_init = page.locator("main").inner_text()
        assert "Review the complaint. Check what each payment timestamp represents, then save a draft note that another officer can verify." in prac_init
        assert "records received · awaiting review" in prac_init.lower(), prac_init
        assert "payment_app_receipt_pending.csv" in prac_init
        assert "14:16:42" not in prac_init, "Answer spoiler leaked before receipt import!"
        page.screenshot(path=str(OUT / "readiness_practice_initial_1280x720.png"))

        # First action: Open complaint
        page.get_by_role("button", name="Open complaint").click()
        page.wait_for_selector("aside[aria-label='Evidence Inspector']", timeout=8000)
        page.locator("aside[aria-label='Evidence Inspector'] button[aria-label='Close']").click()
        page.wait_for_timeout(200)

        # Toggle Tamil -> EN on complaint account
        page.get_by_role("button", name="EN", exact=True).click()
        page.wait_for_timeout(200)
        assert "approving the ₹18,750 payment after the call" in page.locator("main").inner_text()

        # Import pending payment-app receipt via real intake button
        page.get_by_role("button", name="Import", exact=True).click()
        page.wait_for_selector("text=Different transaction stages", timeout=15000)
        page.wait_for_timeout(800)

        prac_after = page.locator("main").inner_text()
        assert "14:16:42 IST" in prac_after
        assert "14:17:00 IST" in prac_after
        assert "14:19:08 IST" in prac_after
        assert "do not establish when the complainant approved the payment" in prac_after.lower()
        assert "Assuming IST" not in prac_after, "All 3 practice sources declare IST explicitly!"

        # Queue verify next question & save draft note -> open Check your review
        page.get_by_role("button", name="Add to draft note").click()
        page.wait_for_timeout(500)
        page.get_by_role("button", name="Draft Note", exact=True).click()
        page.wait_for_selector("button:has-text('Check your review')", timeout=10000)
        page.get_by_role("button", name="Check your review").click()
        page.wait_for_timeout(400)
        assert "Check your review — what a complete handover covers" in page.locator("main").inner_text()
        page.locator("main > div").evaluate("el => el.scrollTo(0, 0)")
        page.wait_for_timeout(200)
        page.screenshot(path=str(OUT / "readiness_practice_imported_1280x720.png"))
        res["ui_practice_case_1280x720"] = "PASS"

        # Reset ONLY practice case and confirm SYN-2026-001 was NOT touched!
        page.get_by_role("button", name="Reset practice case").click()
        page.wait_for_timeout(1200)
        assert "payment_app_receipt_pending.csv" in page.locator("main").inner_text()

        b.close()
    return res, errs


def main() -> None:
    results: dict[str, str] = {}
    with httpx.Client(base_url=BASE, timeout=60.0) as c:
        tok = c.post("/api/auth/login", json={"username": "io_officer", "password": "CaseLens@IO2026"}).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}
        cases = c.get("/api/cases", headers=hdr).json()
        alpha = next(x for x in cases if x["crime_number"] == "SYN-2026-001")
        gamma = next(x for x in cases if x["crime_number"] == "SYN-2026-003")

        results.update(check_original_variants(c, hdr, alpha["id"]))

        ui_res, ui_errs = run_ui_checks()
        results.update(ui_res)

        # Verify SYN-2026-001 stayed intact (still 10:03 Payment time differs!) after SYN-2026-003 reset!
        f_alpha = next(f for f in c.get(f"/api/cases/{alpha['id']}/findings", headers=hdr).json()["findings"] if f["finding_key"] == "CALL_BANK_UPI987654321001")
        assert f_alpha["status_meta"]["status_label"] == "Payment time differs", f_alpha["status_meta"]
        results["practice_reset_isolated"] = "PASS"

        # Leave SYN-2026-001 cleanly reset to baseline for judges
        c.post(f"/api/cases/{alpha['id']}/demo/reset", headers=hdr).raise_for_status()
        # Leave SYN-2026-003 cleanly reset with receipt awaiting review
        c.post(f"/api/cases/{gamma['id']}/demo/reset", headers=hdr).raise_for_status()

    print("RESULTS:", json.dumps(results, indent=2))
    print("CONSOLE_ERRORS:", json.dumps(ui_errs))


if __name__ == "__main__":
    main()
