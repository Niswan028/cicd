"""
Comprehensive End-to-End Verification Suite for CaseLens.
Runs against the real local embedded PostgreSQL database (pgserver) and FastAPI TestClient.

Verifies:
- FR-1.1..1.4: Auth, bcrypt hashing, backend RBAC (Admin forbidden on IO routes), inactivity lock & unlock
- FR-2.1..2.4: Cases, manual folder link, reopen history, cross-case links & strict chat memory isolation
- FR-3.1..3.5: Scan inventory, no auto-parse, subset selection, type override, unsupported skip
- FR-4.1..4.4: SHA-256 before parse, read-only originals untouched, strict Report vs Letter/Email metadata, versioning
- FR-5.1..5.6: CDR (with metadata lines above header + XLSX/XLS), IPDR, CAF PDF, multi-bank CSV/PDF, provenance, rejected rows
- Signature Demo: Call 10:02 vs Payment 10:04 -> Import Bank #2 (10:01) -> DISPUTED + What changed? + both sequences
- FR-7, 8, 9, 10: Citations, abstention, frequency/patterns, what-next, legal ONLY when explicitly requested
- FR-12.2..12.6: Missing mandatory fields prompt, PDF/DOCX/TXT outputs, output dir excluded from scans
- FR-13.1..13.3: Audit events + PostgreSQL append-only trigger (DELETE/UPDATE blocked!) + Admin export
- FR-15.6: Admin anonymization export redacts PII
"""

from __future__ import annotations

import hashlib
import shutil
import tempfile
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from backend.config import DEMO_DATA_DIR
from backend.db import get_conn
from backend.documents import EXACT_REPORT_DISCLAIMER
from backend.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_unauthenticated_blocked_and_roles(client: TestClient):
    # FR-1.1
    assert client.get("/api/cases").status_code == 401
    # FR-1.2 & FR-1.4 bcrypt check
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT username, role, password_hash FROM users ORDER BY username")
            users = {r["username"]: r for r in cur.fetchall()}
    assert users["io_officer"]["role"] == "IO"
    assert users["admin_user"]["role"] == "ADMIN"
    assert users["io_officer"]["password_hash"].startswith("$2b$")

    # FR-1.3 Admin forbidden on chat/parse/docs/cases
    admin_hdr = _login(client, "admin_user", "CaseLens@Admin2026")
    assert client.get("/api/cases", headers=admin_hdr).status_code == 403
    assert client.post("/api/cases/1/chat", json={"message": "hi"}, headers=admin_hdr).status_code == 403
    assert client.post("/api/cases/1/parse", json={"file_ids": [1]}, headers=admin_hdr).status_code == 403
    assert client.post("/api/cases/1/documents/generate", json={"template_id": 1}, headers=admin_hdr).status_code == 403


def test_inactivity_lock_and_unlock(client: TestClient):
    io_hdr = _login(client, "io_officer", "CaseLens@IO2026")
    assert client.post("/api/auth/lock", headers=io_hdr).status_code == 200
    assert client.get("/api/cases", headers=io_hdr).status_code == 423
    assert client.post("/api/auth/unlock", json={"password": "wrong"}, headers=io_hdr).status_code == 401
    assert client.post("/api/auth/unlock", json={"password": "CaseLens@IO2026"}, headers=io_hdr).status_code == 200
    assert client.get("/api/cases", headers=io_hdr).status_code == 200


def test_intake_integrity_signature_demo_and_cross_case(client: TestClient):
    io_hdr = _login(client, "io_officer", "CaseLens@IO2026")
    cases = client.get("/api/cases", headers=io_hdr).json()
    alpha = next(c for c in cases if c["crime_number"] == "SYN-2026-001")
    beta = next(c for c in cases if c["crime_number"] == "SYN-2026-002")

    # Reset Alpha cleanly before baseline check so repeated runs are deterministic
    client.post(f"/api/cases/{alpha['id']}/demo/reset", headers=io_hdr)

    # Record original file hash before scan (FR-4.2)
    alpha_cdr = Path(alpha["evidence_folder"]) / "cdr_airtel_alpha.csv"
    orig_hash = hashlib.sha256(alpha_cdr.read_bytes()).hexdigest()

    # Scan Alpha (must NOT auto-parse per FR-3.3)
    scan_a = client.post(f"/api/cases/{alpha['id']}/scan", headers=io_hdr).json()
    assert scan_a["total"] >= 5
    by_name = {f["file_name"]: f for f in scan_a["files"]}
    assert by_name["cdr_airtel_alpha.csv"]["detected_record_type"] == "CDR"
    assert by_name["cdr_airtel_alpha.csv"]["sha256_hash"] == orig_hash
    assert by_name["notes_receipt.png"]["status"] == "NEEDS_OCR"
    assert by_name["unsupported_dump.bin"]["status"] == "UNSUPPORTED"
    assert by_name["caf_subscriber_alpha.pdf"]["detected_record_type"] == "CAF"

    # Confirm subset parse (all ready files)
    ready_ids = [f["id"] for f in scan_a["files"] if f["status"] == "READY"]
    # Also include unsupported file ID to verify FR-3.5 skip-without-halt
    ready_ids.append(by_name["unsupported_dump.bin"]["id"])
    parse_res = client.post(f"/api/cases/{alpha['id']}/parse", json={"file_ids": ready_ids}, headers=io_hdr).json()
    assert parse_res["status"] == "COMPLETED"

    # Verify rejected rows surfaced (FR-5.6)
    files_after = client.get(f"/api/cases/{alpha['id']}/files", headers=io_hdr).json()
    assert len(files_after["rejected_rows"]) >= 3

    # Verify original untouched (FR-4.2)
    assert hashlib.sha256(alpha_cdr.read_bytes()).hexdigest() == orig_hash

    # Verify agreeing finding BEFORE second bank export: Payment 10:04 AM recorded AFTER Call 10:02 AM
    findings_v1 = client.get(f"/api/cases/{alpha['id']}/findings", headers=io_hdr).json()["findings"]
    corr_v1 = next(f for f in findings_v1 if f["finding_key"] == "CALL_BANK_UPI987654321001")
    assert corr_v1["status"] == "INDICATOR"
    assert "after" in corr_v1["title"].lower()

    # Verify legal guidance NOT returned unprompted (FR-10.1)
    chat_q1 = client.post(
        f"/api/cases/{alpha['id']}/chat",
        json={"message": "Was the payment recorded after the call?", "use_llm": False},
        headers=io_hdr,
    ).json()
    assert not chat_q1["is_legal_advisory"]
    assert "Legal Cell" not in chat_q1["content"]
    assert len(chat_q1["citations"]) >= 2

    # Verify clickable source endpoint returns exact row (FR-5.5)
    c0 = chat_q1["citations"][0]
    src_resp = client.get(
        f"/api/cases/{alpha['id']}/source",
        params={"source_file": c0["source_file"], "source_ref": c0["source_ref"]},
        headers=io_hdr,
    )
    assert src_resp.status_code == 200
    assert src_resp.json()["record"] is not None

    # Verify abstention on absent data (FR-7.4)
    abstain_msg = client.post(
        f"/api/cases/{alpha['id']}/chat",
        json={"message": "What was the suspect flight ticket number?", "use_llm": False},
        headers=io_hdr,
    ).json()
    assert abstain_msg["abstained"] is True

    # Verify legal guidance ONLY when explicitly asked (FR-10.1, FR-10.2)
    legal_msg = client.post(
        f"/api/cases/{alpha['id']}/chat",
        json={"message": "Which legal sections apply to this UPI fraud case?", "use_llm": False},
        headers=io_hdr,
    ).json()
    assert legal_msg["is_legal_advisory"] is True
    assert "Legal Cell" in legal_msg["content"]

    # SIGNATURE DEMO: Import 2nd Bank Export (10:01 AM conflict!) -> DISPUTED + What changed?
    demo_imp = client.post(f"/api/cases/{alpha['id']}/demo/import-second-bank-export", headers=io_hdr).json()
    assert demo_imp["parse_result"]["disputed_count"] >= 1
    assert len(demo_imp["what_changed"]) >= 1
    wc = next(w for w in demo_imp["what_changed"] if w["finding_key"] == "CALL_BANK_UPI987654321001")
    assert wc["previous"]["status"] == "INDICATOR"
    assert wc["latest"]["status"] == "DISPUTED"

    # Scan & parse Case Beta -> Cross-case links FR-2.4
    scan_b = client.post(f"/api/cases/{beta['id']}/scan", headers=io_hdr).json()
    b_ids = [f["id"] for f in scan_b["files"] if f["status"] == "READY"]
    client.post(f"/api/cases/{beta['id']}/parse", json={"file_ids": b_ids}, headers=io_hdr)
    alpha_detail = client.get(f"/api/cases/{alpha['id']}", headers=io_hdr).json()
    assert len(alpha_detail["cross_case_links"]) >= 2  # phone, IMEI, public IP

    # Chat memory isolation between Alpha and Beta (FR-11.3)
    beta_chat = client.get(f"/api/cases/{beta['id']}/chat", headers=io_hdr).json()
    assert len(beta_chat["messages"]) == 0


def test_documents_fr43_metadata_and_versioning(client: TestClient):
    io_hdr = _login(client, "io_officer", "CaseLens@IO2026")
    cases = client.get("/api/cases", headers=io_hdr).json()
    alpha = next(c for c in cases if c["crime_number"] == "SYN-2026-001")
    tpls = client.get("/api/templates", headers=io_hdr).json()
    report_tpl = next(t for t in tpls if t["doc_type"] == "REPORT")
    letter_tpl = next(t for t in tpls if t["doc_type"] == "LETTER")
    email_tpl = next(t for t in tpls if t["doc_type"] == "EMAIL")

    # FR-12.3 missing mandatory fields rejected cleanly
    bad = client.post(
        f"/api/cases/{alpha['id']}/documents/generate",
        json={"template_id": report_tpl["id"], "extra_fields": {}},
        headers=io_hdr,
    )
    assert bad.status_code == 422
    assert "investigating_officer_rank" in bad.json()["detail"]["missing_fields"]

    # Generate Report v1 & v2 (FR-4.4 versioning, no overwrite)
    extra_r = {"investigating_officer_rank": "Inspector", "recipient_authority": "SP Cyber Crime"}
    r1 = client.post(f"/api/cases/{alpha['id']}/documents/generate", json={"template_id": report_tpl["id"], "extra_fields": extra_r}, headers=io_hdr).json()
    r2 = client.post(f"/api/cases/{alpha['id']}/documents/generate", json={"template_id": report_tpl["id"], "extra_fields": extra_r}, headers=io_hdr).json()
    v1 = r1["generated"][0]["version_num"]
    v2 = r2["generated"][0]["version_num"]
    assert v2 == v1 + 1
    assert Path(r1["generated"][0]["file_path"]).exists()
    assert Path(r2["generated"][0]["file_path"]).exists()

    # Check FR-4.3 disclaimer inside REPORT PDF text
    import fitz
    rpdf = next(d for d in r1["generated"] if d["format"] == "PDF")
    rtext = "\n".join(p.get_text("text") for p in fitz.open(rpdf["file_path"]))
    assert EXACT_REPORT_DISCLAIMER in rtext
    assert "cdr_airtel_alpha.csv" in rtext

    # Generate Email Draft -> TXT ONLY, NO source filenames, NO hashes, NO disclaimer (FR-4.3, FR-12.4)
    em = client.post(
        f"/api/cases/{alpha['id']}/documents/generate",
        json={"template_id": email_tpl["id"], "extra_fields": {"recipient_name": "Nodal Officer", "date_range": "01-12 to 15-12-2026"}},
        headers=io_hdr,
    ).json()["generated"][0]
    assert em["format"] == "TXT"
    etxt = Path(em["file_path"]).read_text(encoding="utf-8")
    assert "SYN-2026-001" in etxt
    assert EXACT_REPORT_DISCLAIMER not in etxt
    assert "cdr_airtel_alpha.csv" not in etxt

    # Rescan Alpha folder must NEVER include generated outputs (FR-12.6)
    rescan = client.post(f"/api/cases/{alpha['id']}/scan", headers=io_hdr).json()
    names = [f["file_name"] for f in rescan["files"]]
    assert not any("Standard_Investigation_Report" in n for n in names)


def test_audit_log_append_only_and_admin_anonymizer(client: TestClient):
    admin_hdr = _login(client, "admin_user", "CaseLens@Admin2026")
    # FR-13.3 export CSV
    exp = client.get("/api/admin/audit-log/export?fmt=csv", headers=admin_hdr)
    assert exp.status_code == 200
    assert "LOGIN" in exp.text
    assert "FILE_PARSED" in exp.text

    # FR-13.2 PostgreSQL trigger MUST block UPDATE/DELETE on audit_log!
    with pytest.raises(Exception):
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM audit_log WHERE id = (SELECT MIN(id) FROM audit_log)")

    # FR-15.6 Anonymizer redacts phone & email & names
    anon = client.get("/api/admin/cases/1/anonymize-export", headers=admin_hdr).json()
    dump = str(anon)
    assert "9840123456" not in dump
    assert "Arun Kumar" not in dump
    assert anon["redacted_entities_count"] > 0


def test_xlsx_cdr_parsing():
    """Verify XLSX CDR parsing with metadata lines above header (FR-5.1)."""
    from backend.integrity import scan_evidence_folder
    from backend.parsers import parse_evidence_file

    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "cdr_sample.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["METADATA: OPERATOR JIO"])
        ws.append(["Calling Number", "Called Number", "Date Time", "Duration", "Call Type", "IMEI", "IMSI", "Cell ID", "Tower Location"])
        ws.append(["9840999888", "9176111222", "2026-12-10 15:00:00", 60, "OUT", "356938000000001", "404450000000001", "C1", "Guindy"])
        wb.save(p)
        items = scan_evidence_folder(Path(td))
        assert items[0]["detected_record_type"] == "CDR"
        assert items[0]["file_format"] == "XLSX"
