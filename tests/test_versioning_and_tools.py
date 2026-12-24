"""
Regression tests for Deliverable 2 (Immutable Evidence Versioning + 3 Timestamp Scenarios)
and Deliverable 3 (Bounded Tool Selection Validation + Isolated Demo Guard).
"""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.agent import _execute_validated_tool
from backend.db import get_conn
from backend.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_evidence_versioning_and_three_timestamp_scenarios(client: TestClient):
    """
    Import 3 distinct revisions of bank_export_2_icici.csv:
      1) CONFLICT (10:01 AM TRANSACTION_TIME) -> DISPUTED
      2) AGREE (10:04 AM TRANSACTION_TIME) -> INDICATOR / AGREES
      3) DIFFERENT_EVENTS (10:01 AM INITIATION_TIME) -> VERIFIED / DIFFERENT_EVENTS
    Then open the OLD finding version after two subsequent imports and verify its
    ORIGINAL archived raw bytes, SHA-256 hash, and cited row are still intact!
    """
    io_hdr = _login(client, "io_officer", "CaseLens@IO2026")
    cases = client.get("/api/cases", headers=io_hdr).json()
    alpha = next(c for c in cases if c["crime_number"] == "SYN-2026-001")
    cid = alpha["id"]

    # Reset synthetic case to clean baseline first
    rr = client.post(f"/api/cases/{cid}/demo/reset", headers=io_hdr)
    assert rr.status_code == 200

    # Import #1: CONFLICT (10:01 AM TRANSACTION_TIME)
    r1 = client.post(
        f"/api/cases/{cid}/demo/import-bank-variant",
        json={"new_datetime": "2026-12-10 10:01:00", "timestamp_type": "TRANSACTION_TIME", "preset": "CONFLICT"},
        headers=io_hdr,
    )
    assert r1.status_code == 200
    f_after_1 = next(
        f for f in client.get(f"/api/cases/{cid}/findings", headers=io_hdr).json()["findings"]
        if f["finding_key"] == "CALL_BANK_UPI987654321001"
    )
    assert f_after_1["status"] == "DISPUTED"
    assert f_after_1["relationship_type"] == "CONFLICT"
    old_bank2_cit = next(c for c in f_after_1["citations"] if c["source_file"] == "bank_export_2_icici.csv")
    assert old_bank2_cit["evidence_version_id"] is not None
    old_hash = old_bank2_cit["sha256_hash"]
    old_ver_id = old_bank2_cit["evidence_version_id"]

    # Check old archived raw bytes BEFORE subsequent imports
    old_bytes_resp = client.get(f"/api/cases/{cid}/evidence-versions/{old_ver_id}/bytes", headers=io_hdr)
    assert old_bytes_resp.status_code == 200
    old_bytes = old_bytes_resp.content
    assert hashlib.sha256(old_bytes).hexdigest() == old_hash
    assert b"2026-12-10 10:01:00" in old_bytes

    # Import #2: AGREE (10:04 AM TRANSACTION_TIME)
    r2 = client.post(
        f"/api/cases/{cid}/demo/import-bank-variant",
        json={"new_datetime": "2026-12-10 10:04:00", "timestamp_type": "TRANSACTION_TIME", "preset": "AGREE"},
        headers=io_hdr,
    )
    assert r2.status_code == 200
    f_after_2 = next(
        f for f in client.get(f"/api/cases/{cid}/findings", headers=io_hdr).json()["findings"]
        if f["finding_key"] == "CALL_BANK_UPI987654321001"
    )
    assert f_after_2["relationship_type"] == "AGREES"

    # Import #3: DIFFERENT_EVENTS (10:01 AM INITIATION_TIME)
    r3 = client.post(
        f"/api/cases/{cid}/demo/import-bank-variant",
        json={"new_datetime": "2026-12-10 10:01:00", "timestamp_type": "INITIATION_TIME", "preset": "DIFFERENT_EVENTS"},
        headers=io_hdr,
    )
    assert r3.status_code == 200
    f_after_3 = next(
        f for f in client.get(f"/api/cases/{cid}/findings", headers=io_hdr).json()["findings"]
        if f["finding_key"] == "CALL_BANK_UPI987654321001"
    )
    assert f_after_3["relationship_type"] == "DIFFERENT_EVENTS"
    assert f_after_3["status"] == "VERIFIED"

    # NOW REGRESSION CHECK: Open the OLD finding version (CONFLICT) AFTER two subsequent imports!
    vers = client.get(f"/api/cases/{cid}/findings/{f_after_3['id']}/versions", headers=io_hdr).json()
    conflict_ver = next(v for v in vers if v["status"] == "DISPUTED")
    assert old_ver_id in conflict_ver["evidence_version_ids"]

    # Retrieve exact old source row & raw bytes bound to old_ver_id
    src = client.get(
        f"/api/cases/{cid}/source",
        params={"source_file": "bank_export_2_icici.csv", "source_ref": old_bank2_cit["source_ref"], "evidence_version_id": old_ver_id},
        headers=io_hdr,
    )
    assert src.status_code == 200
    sdata = src.json()
    assert sdata["file"]["sha256_hash"] == old_hash
    assert sdata["file"]["vault_archived"] is True
    assert sdata["record"]["tx_datetime_raw"] == "2026-12-10 10:01:00"
    assert any("2026-12-10 10:01:00" in ln["text"] and ln["highlight"] for ln in sdata["raw_context"])

    # Raw bytes endpoint MUST still return identical original SHA-256!
    old_bytes_after = client.get(f"/api/cases/{cid}/evidence-versions/{old_ver_id}/bytes", headers=io_hdr)
    assert old_bytes_after.status_code == 200
    assert hashlib.sha256(old_bytes_after.content).hexdigest() == old_hash

    # Leave demo case in clean CONFLICT state? Reset to clean baseline so judges start cleanly!
    client.post(f"/api/cases/{cid}/demo/reset", headers=io_hdr)


def test_demo_controls_blocked_on_non_synthetic_case(client: TestClient):
    io_hdr = _login(client, "io_officer", "CaseLens@IO2026")
    with tempfile.TemporaryDirectory() as td:
        c = client.post(
            "/api/cases",
            json={
                "crime_number": "REAL-TEST-999",
                "title": "Non-Synthetic Case Guard Test",
                "incident_date": "2026-12-20",
                "station": "Test PS",
                "district": "Chennai",
                "description": "Verifies demo reset/edit cannot touch real cases.",
                "evidence_folder": td,
            },
            headers=io_hdr,
        )
        if c.status_code == 200:
            real_id = c.json()["id"]
        else:
            all_c = client.get("/api/cases", headers=io_hdr).json()
            real_id = next(x["id"] for x in all_c if x["crime_number"] == "REAL-TEST-999")

        assert client.post(f"/api/cases/{real_id}/demo/reset", headers=io_hdr).status_code == 403
        assert client.post(
            f"/api/cases/{real_id}/demo/import-bank-variant",
            json={"new_datetime": "2026-12-10 10:01:00", "preset": "CONFLICT"},
            headers=io_hdr,
        ).status_code == 403


def test_bounded_tool_validation_and_legal_gate():
    with get_conn() as conn:
        # Unknown tool name MUST be rejected
        with pytest.raises(ValueError, match="Disallowed tool"):
            _execute_validated_tool(conn, 1, "hello", "delete_all_evidence", {}, "evil", "ollama-tool-select", "test")
        # Unprompted legal tool call MUST be rejected (FR-10.1)
        with pytest.raises(ValueError, match="explicitly ask"):
            _execute_validated_tool(conn, 1, "Was payment after call?", "get_legal_references", {}, "unprompted", "ollama-tool-select", "test")
        # Invalid Pydantic arg type MUST be rejected
        with pytest.raises(Exception):
            _execute_validated_tool(conn, 1, "profile", "get_suspect_profile", {"phone_or_query": "x"}, "too short", "ollama-tool-select", "test")
