"""Admin-only case data anonymizer (FR-15.6). Redacts PII before any dev-team export."""

from __future__ import annotations

import hashlib
import re
from typing import Any


def _token(prefix: str, val: str, mapping: dict[str, str]) -> str:
    if val not in mapping:
        h = hashlib.sha256(val.encode("utf-8")).hexdigest()[:6].upper()
        mapping[val] = f"[{prefix}_{h}]"
    return mapping[val]


def anonymize_text(text: str, known_names: list[str], mapping: dict[str, str]) -> str:
    if not text:
        return text
    out = text
    # Known subscriber/account holder names first
    for nm in sorted({n.strip() for n in known_names if n and len(n.strip()) >= 3}, key=len, reverse=True):
        out = re.sub(re.escape(nm), lambda m: _token("NAME", m.group(0).lower(), mapping), out, flags=re.IGNORECASE)
    # Emails
    out = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", lambda m: _token("EMAIL", m.group(0), mapping), out)
    # UPI handles
    out = re.sub(r"\b[A-Za-z0-9._-]{2,}@(ybl|okaxis|okicici|oksbi|okhdfcbank|upi|paytm|ibl)\b",
                 lambda m: _token("UPI", m.group(0).lower(), mapping), out, flags=re.IGNORECASE)
    # IPv4 addresses
    out = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", lambda m: _token("IP", m.group(0), mapping), out)
    # IMEI (15 digits) / IMSI / long account numbers (11-18 digits)
    out = re.sub(r"\b\d{14,18}\b", lambda m: _token("ID_NUM", m.group(0), mapping), out)
    # Indian phone numbers (10 digits starting with 6-9, optionally +91)
    out = re.sub(r"(?:\+91[\-\s]?)?\b[6-9]\d{9}\b", lambda m: _token("PHONE", re.sub(r"\D", "", m.group(0))[-10:], mapping), out)
    # PAN-like IDs
    out = re.sub(r"\b[A-Z]{5}\d{4}[A-Z]\b", lambda m: _token("PAN", m.group(0), mapping), out)
    return out


def build_anonymized_case_export(conn: Any, case_id: int) -> dict[str, Any]:
    """Export anonymized case bundle for Administrator review (FR-15.6)."""
    mapping: dict[str, str] = {}
    with conn.cursor() as cur:
        cur.execute("SELECT id, crime_number, incident_date, status, description FROM cases WHERE id = %s", (case_id,))
        case_row = cur.fetchone()
        if not case_row:
            raise ValueError(f"Case {case_id} not found")

        cur.execute("SELECT subscriber_name, father_spouse_name, address, id_number FROM caf_records WHERE case_id = %s", (case_id,))
        caf_rows = cur.fetchall()
        cur.execute("SELECT account_holder, counterparty FROM bank_transactions WHERE case_id = %s", (case_id,))
        bank_names = cur.fetchall()

        known_names: list[str] = []
        for r in caf_rows:
            if r["subscriber_name"]:
                known_names.append(r["subscriber_name"])
            if r["father_spouse_name"]:
                known_names.append(r["father_spouse_name"])
        for r in bank_names:
            if r["account_holder"]:
                known_names.append(r["account_holder"])
            if r["counterparty"]:
                known_names.append(r["counterparty"])

        cur.execute("SELECT source_ref, calling_number, called_number, call_datetime_raw, duration_seconds, call_type, imei, imsi, tower_location FROM cdr_records WHERE case_id = %s LIMIT 500", (case_id,))
        cdr = [
            {
                "source_ref": r["source_ref"],
                "calling": _token("PHONE", r["calling_number"], mapping) if r["calling_number"] else None,
                "called": _token("PHONE", r["called_number"], mapping) if r["called_number"] else None,
                "datetime": r["call_datetime_raw"],
                "duration_sec": r["duration_seconds"],
                "call_type": r["call_type"],
                "imei": _token("IMEI", r["imei"], mapping) if r["imei"] else None,
                "imsi": _token("IMSI", r["imsi"], mapping) if r["imsi"] else None,
                "tower": anonymize_text(r["tower_location"] or "", known_names, mapping),
            }
            for r in cur.fetchall()
        ]

        cur.execute("SELECT source_ref, source_ip, destination_ip, public_ip, source_port, destination_port, data_volume_bytes, session_raw FROM ipdr_records WHERE case_id = %s LIMIT 500", (case_id,))
        ipdr = [
            {
                "source_ref": r["source_ref"],
                "source_ip": _token("IP", r["source_ip"], mapping) if r["source_ip"] else None,
                "destination_ip": _token("IP", r["destination_ip"], mapping) if r["destination_ip"] else None,
                "public_ip": _token("IP", r["public_ip"], mapping) if r["public_ip"] else None,
                "ports": f"{r['source_port']}->{r['destination_port']}",
                "bytes": r["data_volume_bytes"],
                "session": r["session_raw"],
            }
            for r in cur.fetchall()
        ]

        cur.execute("SELECT source_ref, bank_name, tx_datetime_raw, narration, debit, credit, mode, upi_reference FROM bank_transactions WHERE case_id = %s LIMIT 500", (case_id,))
        bank = [
            {
                "source_ref": r["source_ref"],
                "bank": r["bank_name"],
                "datetime": r["tx_datetime_raw"],
                "narration": anonymize_text(r["narration"] or "", known_names, mapping),
                "debit": float(r["debit"]),
                "credit": float(r["credit"]),
                "mode": r["mode"],
                "upi_reference": _token("UPI_REF", r["upi_reference"], mapping) if r["upi_reference"] else None,
            }
            for r in cur.fetchall()
        ]

        cur.execute("SELECT role, language, content FROM chat_messages WHERE case_id = %s ORDER BY id", (case_id,))
        chats = [
            {"role": r["role"], "language": r["language"], "content": anonymize_text(r["content"], known_names, mapping)}
            for r in cur.fetchall()
        ]

    return {
        "export_type": "ANONYMIZED_CASE_BUNDLE_FR_15_6",
        "redacted_entities_count": len(mapping),
        "case": {
            "crime_number": _token("CASE", case_row["crime_number"], mapping),
            "incident_date": case_row["incident_date"],
            "status": case_row["status"],
            "description": anonymize_text(case_row["description"], known_names, mapping),
        },
        "cdr_records": cdr,
        "ipdr_records": ipdr,
        "bank_transactions": bank,
        "chat_messages": chats,
        "redaction_notice": "Personal and identifying details redacted by Administrator prior to any development-team transfer (FR-15.6). Re-identification mapping is NOT included.",
    }
