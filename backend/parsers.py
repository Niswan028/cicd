"""
Multi-format read-only parsers for CDR, IPDR, CAF, Bank Statements, and Other docs
(FR-5.1 .. FR-5.6).

- Detects and skips metadata lines above the header row in CDR/IPDR/CAF/Bank sheets.
- Handles CSV, TSV, XLSX, XLS, and text-layer PDF.
- Retains exact source file name and physical row/page reference on EVERY parsed row.
- Surfaces every rejected row with its physical ref, snippet, and exact reason.
- Streams large CSVs using chunked executemany inserts for 100k-row performance.
"""

from __future__ import annotations

import csv
import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterator

IST_OFFSET = "+05:30"


def _norm_key(k: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(k or "").strip().lower()).strip("_")


def _clean_phone(val: Any) -> str | None:
    if val is None:
        return None
    s = re.sub(r"[^\d+]", "", str(val).strip())
    if not s:
        return None
    if s.startswith("+91") and len(s) == 13:
        return s[3:]
    if s.startswith("91") and len(s) == 12:
        return s[2:]
    if s.startswith("0") and len(s) == 11:
        return s[1:]
    return s


def _clean_digits(val: Any) -> str | None:
    if val is None:
        return None
    s = re.sub(r"[^\d]", "", str(val).strip())
    return s or None


def _parse_amount(val: Any) -> Decimal | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s in ("-", "--", "NA", "N/A", "nil", "NIL"):
        return None
    s = s.replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").replace("INR", "").strip()
    s = s.replace("Cr", "").replace("CR", "").replace("Dr", "").replace("DR", "").strip()
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _parse_duration(val: Any) -> int:
    if val is None:
        return 0
    s = str(val).strip()
    if not s:
        return 0
    if ":" in s:
        parts = s.split(":")
        try:
            if len(parts) == 3:
                return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
            if len(parts) == 2:
                return int(parts[0]) * 60 + int(parts[1])
        except ValueError:
            return 0
    try:
        return max(0, int(float(s)))
    except ValueError:
        return 0


def parse_datetime_flexible(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    s = str(raw).strip()
    if not s:
        return None
    # Strip trailing timezone tags like IST for parsing
    has_ist = "ist" in s.lower()
    has_utc = s.endswith("Z") or "utc" in s.lower()
    cleaned = re.sub(r"\s*(IST|UTC)\s*$", "", s, flags=re.IGNORECASE).strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1]

    fmts = [
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%d-%m-%Y %H:%M:%S",
        "%d-%m-%Y %H:%M",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d-%b-%Y %H:%M:%S",
        "%d-%b-%Y %H:%M",
        "%d %b %Y %H:%M:%S",
        "%d %b %Y %H:%M",
        "%Y-%m-%d %I:%M:%S %p",
        "%Y-%m-%d %I:%M %p",
        "%d-%m-%Y %I:%M:%S %p",
        "%d-%m-%Y %I:%M %p",
        "%d/%m/%Y %I:%M:%S %p",
        "%d/%m/%Y %I:%M %p",
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%d-%b-%Y",
    ]
    for fmt in fmts:
        try:
            dt = datetime.strptime(cleaned, fmt)
            if has_utc:
                return dt.replace(tzinfo=timezone.utc)
            # Default local investigative logs in India to IST (+05:30)
            from datetime import timedelta

            return dt.replace(tzinfo=timezone(timedelta(hours=5, minutes=30)))
        except ValueError:
            continue
    # ISO fallback
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone(timedelta(hours=5, minutes=30)))
    except Exception:
        return None


def _iter_raw_rows(file_path: Path, ext: str) -> Iterator[tuple[int, list[Any]]]:
    """Yield (1-based physical row number, cell list) strictly read-only."""
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with open(file_path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
            reader = csv.reader(f, delimiter=delim)
            for idx, row in enumerate(reader, start=1):
                yield idx, row
    elif ext == ".xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        ws = wb.active
        for idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
            yield idx, list(row)
        wb.close()
    elif ext == ".xls":
        import xlrd

        wb = xlrd.open_workbook(str(file_path))
        sh = wb.sheet_by_index(0)
        for r in range(sh.nrows):
            yield r + 1, [sh.cell_value(r, c) for c in range(sh.ncols)]


HEADER_KEYWORDS = {
    "CDR": {"calling", "called", "a_party", "b_party", "msisdn", "duration", "imei", "imsi", "cell", "call_type", "date"},
    "IPDR": {"source_ip", "src_ip", "dest_ip", "destination_ip", "dst_ip", "port", "session", "public_ip", "nat", "bytes", "volume"},
    "CAF": {"subscriber", "name", "father", "spouse", "dob", "address", "iccid", "sim", "imei", "activation", "operator", "circle", "phone", "mobile"},
    "BANK": {"date", "narration", "description", "particulars", "debit", "credit", "withdrawal", "deposit", "balance", "upi", "utr", "ref", "mode", "amount"},
}


def _find_header_and_stream(
    file_path: Path, ext: str, record_type: str
) -> tuple[list[str], int, list[str], Iterator[tuple[int, list[Any]]]]:
    """
    Scan initial rows to locate the true header row (skipping metadata lines per FR-5.1).
    Returns (normalized_headers, header_row_num, metadata_warnings, remaining_row_iter).
    """
    it = _iter_raw_rows(file_path, ext)
    kws = HEADER_KEYWORDS.get(record_type, HEADER_KEYWORDS["CDR"])
    buffered: list[tuple[int, list[Any]]] = []
    warnings: list[str] = []

    best_idx = -1
    best_score = -1
    for _ in range(30):
        try:
            rnum, row = next(it)
        except StopIteration:
            break
        buffered.append((rnum, row))
        non_empty = [c for c in row if c is not None and str(c).strip()]
        if len(non_empty) < 2:
            continue
        joined = " ".join(_norm_key(str(c)) for c in non_empty)
        score = sum(1 for kw in kws if kw in joined)
        if score > best_score:
            best_score = score
            best_idx = len(buffered) - 1
        if score >= 3:
            break

    if best_idx < 0:
        # Fallback: first non-empty row
        for i, (rnum, row) in enumerate(buffered):
            if any(c is not None and str(c).strip() for c in row):
                best_idx = i
                break

    if best_idx < 0:
        return [], 0, ["File appears empty — no header row found."], iter(())

    header_rnum, header_row = buffered[best_idx]
    if best_idx > 0:
        warnings.append(f"Skipped {best_idx} metadata line(s) above header row (Row {header_rnum}).")
    headers = [_norm_key(str(c)) for c in header_row]
    trailing = buffered[best_idx + 1 :]

    def _combined() -> Iterator[tuple[int, list[Any]]]:
        yield from trailing
        yield from it

    return headers, header_rnum, warnings, _combined()


def _pick(row_map: dict[str, Any], aliases: tuple[str, ...]) -> Any:
    for a in aliases:
        if a in row_map and row_map[a] not in (None, ""):
            return row_map[a]
    for a in aliases:
        for k, v in row_map.items():
            if a in k and v not in (None, ""):
                return v
    return None


def _row_dict(headers: list[str], row: list[Any]) -> dict[str, Any]:
    return {headers[i]: (row[i] if i < len(row) else None) for i in range(len(headers)) if headers[i]}


def _flush_chunks(cur: Any, sql: str, buf: list[tuple[Any, ...]]) -> None:
    if buf:
        cur.executemany(sql, buf)
        buf.clear()


def _infer_timestamp_type(raw_val: Any, narration: str = "") -> str:
    """Honor explicit CSV timestamp_type column FIRST; only infer from narration when blank."""
    explicit = str(raw_val or "").strip().upper()
    if explicit in ("TRANSACTION_TIME", "INITIATION_TIME", "SETTLEMENT_TIME", "LEDGER_POSTING"):
        return explicit
    s = f"{explicit} {narration}".lower()
    if any(k in s for k in ("initiat", "auth_time", "authorization", "request_time", "txn_init")):
        return "INITIATION_TIME"
    if any(k in s for k in ("settle", "clearing", "npci_settle", "value_posted")):
        return "SETTLEMENT_TIME"
    if any(k in s for k in ("ledger", "posting", "booked_at", "post_time")):
        return "LEDGER_POSTING"
    return "TRANSACTION_TIME"


def _archive_raw_bytes(case_id: int, file_id: int, version_num: int, source_file: str, sha256_hash: str, file_path: Path) -> Path:
    """Copy exact raw bytes read-only into immutable Evidence Vault (never overwrites prior version)."""
    import os
    import shutil
    from backend.config import EVIDENCE_VAULT_DIR

    vdir = EVIDENCE_VAULT_DIR / f"case_{case_id}"
    vdir.mkdir(parents=True, exist_ok=True)
    safe_fname = re.sub(r"[^A-Za-z0-9._-]+", "_", source_file)
    dest = vdir / f"f{file_id}_v{version_num}_{sha256_hash[:12]}_{safe_fname}"
    if not dest.exists():
        shutil.copyfile(file_path, dest)
        try:
            os.chmod(dest, 0o444)  # Mark vault snapshot read-only
        except Exception:
            pass
    return dest


def parse_evidence_file(conn: Any, case_id: int, file_row: dict[str, Any], file_path: Path) -> dict[str, Any]:
    """
    Parse one confirmed evidence file strictly read-only into PostgreSQL as a NEW immutable version.
    NEVER deletes prior versions' parsed rows or vault bytes (Deliverable 2).
    """
    from backend.integrity import compute_sha256_readonly

    file_id = file_row["id"]
    source_file = file_row["file_name"]
    ext = file_row["file_ext"].lower()
    rec_type = file_row["assigned_record_type"]

    # Always compute fresh SHA-256 of raw bytes BEFORE archiving/parsing
    sha256_hash, file_size, _mtime = compute_sha256_readonly(file_path)

    with conn.cursor() as cur:
        cur.execute(
            "SELECT COALESCE(MAX(version_num), 0) AS mv FROM evidence_file_versions WHERE file_id = %s",
            (file_id,),
        )
        next_ver = int(cur.fetchone()["mv"]) + 1
        vault_path = _archive_raw_bytes(case_id, file_id, next_ver, source_file, sha256_hash, file_path)
        cur.execute(
            """
            INSERT INTO evidence_file_versions
                (case_id, file_id, version_num, file_name, relative_path, assigned_record_type,
                 file_size_bytes, sha256_hash, vault_path)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            RETURNING id
            """,
            (case_id, file_id, next_ver, source_file, file_row.get("relative_path", source_file),
             rec_type, file_size, sha256_hash, str(vault_path)),
        )
        ev_ver_id = int(cur.fetchone()["id"])
        cur.execute(
            "UPDATE evidence_files SET current_version_num=%s, sha256_hash=%s, file_size_bytes=%s WHERE id=%s",
            (next_ver, sha256_hash, file_size, file_id),
        )

    rows_read = 0
    rows_accepted = 0
    rows_rejected = 0
    warnings: list[str] = []
    rejected_samples: list[dict[str, str]] = []
    reject_buf: list[tuple[Any, ...]] = []

    def record_rejection(phys_ref: str, snippet: str, reason: str) -> None:
        nonlocal rows_rejected
        rows_rejected += 1
        reject_buf.append((case_id, file_id, ev_ver_id, phys_ref, snippet[:300], reason))
        if len(rejected_samples) < 25:
            rejected_samples.append({"ref": phys_ref, "reason": reason, "snippet": snippet[:160]})

    # PDF handling (CAF, BANK, OTHER)
    if ext == ".pdf":
        summary = _parse_pdf_file(conn, case_id, file_id, source_file, rec_type, file_path, ev_ver_id)
        _finalize_ev_version(conn, ev_ver_id, summary)
        summary.update({"evidence_version_id": ev_ver_id, "version_num": next_ver, "sha256_hash": sha256_hash, "vault_path": str(vault_path)})
        return summary

    # Plain text handling
    if ext in (".txt", ".log", ".md", ".json"):
        text = file_path.read_text(encoding="utf-8-sig", errors="replace")
        if rec_type == "CAF":
            summary = _parse_caf_text_block(conn, case_id, file_id, source_file, "Line 1", text, ev_ver_id)
            _finalize_ev_version(conn, ev_ver_id, summary)
            summary.update({"evidence_version_id": ev_ver_id, "version_num": next_ver, "sha256_hash": sha256_hash, "vault_path": str(vault_path)})
            return summary
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO generic_documents (case_id, file_id, evidence_version_id, source_file, source_ref, content_text, is_ocr)
                VALUES (%s, %s, %s, %s, %s, %s, FALSE)
                """,
                (case_id, file_id, ev_ver_id, source_file, "Lines 1-end", text),
            )
        summary = {"rows_read": 1, "rows_accepted": 1, "rows_rejected": 0, "warnings": [], "rejected_samples": []}
        _finalize_ev_version(conn, ev_ver_id, summary)
        summary.update({"evidence_version_id": ev_ver_id, "version_num": next_ver, "sha256_hash": sha256_hash, "vault_path": str(vault_path)})
        return summary

    # Tabular handling (CSV, TSV, XLSX, XLS)
    headers, _hdr_rnum, hdr_warnings, row_iter = _find_header_and_stream(file_path, ext, rec_type)
    warnings.extend(hdr_warnings)
    if not headers:
        summary = {"rows_read": 0, "rows_accepted": 0, "rows_rejected": 0, "warnings": warnings, "rejected_samples": []}
        _finalize_ev_version(conn, ev_ver_id, summary)
        summary.update({"evidence_version_id": ev_ver_id, "version_num": next_ver, "sha256_hash": sha256_hash, "vault_path": str(vault_path)})
        return summary

    buf: list[tuple[Any, ...]] = []
    batch_size = 1000

    with conn.cursor() as cur:
        if rec_type == "CDR":
            sql = """
                INSERT INTO cdr_records
                (case_id, file_id, evidence_version_id, source_file, source_ref, calling_number, called_number,
                 call_datetime, call_datetime_raw, duration_seconds, call_type, imei, imsi,
                 cell_id, tower_location, timestamp_type, raw_json)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """
            for rnum, row in row_iter:
                if not any(c is not None and str(c).strip() for c in row):
                    continue
                rows_read += 1
                d = _row_dict(headers, row)
                calling = _clean_phone(_pick(d, ("calling_number", "calling", "a_party", "caller", "msisdn", "from_number")))
                called = _clean_phone(_pick(d, ("called_number", "called", "b_party", "callee", "to_number")))
                dt_raw = str(_pick(d, ("date_time", "datetime", "call_datetime", "timestamp", "call_time", "start_time")) or "")
                date_only = _pick(d, ("call_date", "date"))
                time_only = _pick(d, ("call_time", "time"))
                if not dt_raw and date_only:
                    dt_raw = f"{date_only} {time_only or ''}".strip()
                dt = parse_datetime_flexible(dt_raw)
                if not calling and not called:
                    record_rejection(f"Row {rnum}", str(row), "Missing both calling and called number")
                    continue
                if dt is None:
                    record_rejection(f"Row {rnum}", str(row), f"Invalid or missing date-time: '{dt_raw}'")
                    continue
                dur = _parse_duration(_pick(d, ("duration_seconds", "duration_sec", "duration", "call_duration", "secs")))
                ctype = str(_pick(d, ("call_type", "type", "direction", "event_type")) or "UNKNOWN").strip().upper()
                imei = _clean_digits(_pick(d, ("imei", "device_imei")))
                imsi = _clean_digits(_pick(d, ("imsi", "sim_imsi")))
                cell = str(_pick(d, ("cell_id", "cgi", "first_cgi", "tower_id")) or "").strip() or None
                tower = str(_pick(d, ("tower_location", "location", "site_address", "cell_address", "area")) or "").strip() or None
                buf.append((
                    case_id, file_id, ev_ver_id, source_file, f"Row {rnum}", calling, called,
                    dt, dt_raw, dur, ctype, imei, imsi, cell, tower, "CALL_START",
                    json.dumps({k: str(v) for k, v in d.items() if v is not None}, ensure_ascii=False),
                ))
                rows_accepted += 1
                if len(buf) >= batch_size:
                    _flush_chunks(cur, sql, buf)
            _flush_chunks(cur, sql, buf)

        elif rec_type == "IPDR":
            sql = """
                INSERT INTO ipdr_records
                (case_id, file_id, evidence_version_id, source_file, source_ref, subscriber_number, source_ip, source_port,
                 destination_ip, destination_port, session_start, session_end, session_raw,
                 data_volume_bytes, public_ip, nat_port, protocol, timestamp_type, raw_json)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """
            for rnum, row in row_iter:
                if not any(c is not None and str(c).strip() for c in row):
                    continue
                rows_read += 1
                d = _row_dict(headers, row)
                src_ip = str(_pick(d, ("source_ip", "src_ip", "private_ip", "client_ip")) or "").strip() or None
                dst_ip = str(_pick(d, ("destination_ip", "dest_ip", "dst_ip", "server_ip")) or "").strip() or None
                pub_ip = str(_pick(d, ("public_ip", "nat_ip", "translated_ip", "ext_ip")) or "").strip() or None
                if not src_ip and not pub_ip:
                    record_rejection(f"Row {rnum}", str(row), "Missing source IP and public/NAT IP")
                    continue
                s_start_raw = str(_pick(d, ("session_start", "start_time", "start", "timestamp")) or "")
                s_end_raw = str(_pick(d, ("session_end", "end_time", "end")) or "")
                s_start = parse_datetime_flexible(s_start_raw)
                s_end = parse_datetime_flexible(s_end_raw)
                if s_start is None:
                    record_rejection(f"Row {rnum}", str(row), f"Invalid session start time: '{s_start_raw}'")
                    continue
                src_port = _to_int(_pick(d, ("source_port", "src_port")))
                dst_port = _to_int(_pick(d, ("destination_port", "dest_port", "dst_port")))
                nat_port = _to_int(_pick(d, ("nat_port", "public_port", "translated_port")))
                vol = _to_int(_pick(d, ("data_volume_bytes", "data_volume", "bytes", "total_bytes", "volume"))) or 0
                sub = _clean_phone(_pick(d, ("subscriber_number", "msisdn", "phone", "mobile")))
                proto = str(_pick(d, ("protocol", "proto")) or "").strip() or None
                buf.append((
                    case_id, file_id, ev_ver_id, source_file, f"Row {rnum}", sub, src_ip, src_port,
                    dst_ip, dst_port, s_start, s_end, f"{s_start_raw} → {s_end_raw}".strip(" →"),
                    vol, pub_ip, nat_port, proto, "SESSION_START",
                    json.dumps({k: str(v) for k, v in d.items() if v is not None}, ensure_ascii=False),
                ))
                rows_accepted += 1
                if len(buf) >= batch_size:
                    _flush_chunks(cur, sql, buf)
            _flush_chunks(cur, sql, buf)

        elif rec_type == "CAF":
            sql = """
                INSERT INTO caf_records
                (case_id, file_id, evidence_version_id, source_file, source_ref, phone_number, subscriber_name,
                 father_spouse_name, dob, address, id_type, id_number, sim_iccid, imei_activation,
                 activation_date, operator, circle, raw_json)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """
            for rnum, row in row_iter:
                if not any(c is not None and str(c).strip() for c in row):
                    continue
                rows_read += 1
                d = _row_dict(headers, row)
                phone = _clean_phone(_pick(d, ("phone_number", "mobile_number", "mobile", "msisdn", "number")))
                name = str(_pick(d, ("subscriber_name", "name", "customer_name", "full_name")) or "").strip() or None
                if not phone and not name:
                    record_rejection(f"Row {rnum}", str(row), "Missing both phone number and subscriber name")
                    continue
                buf.append((
                    case_id, file_id, ev_ver_id, source_file, f"Row {rnum}", phone, name,
                    str(_pick(d, ("father_spouse_name", "father_name", "father", "spouse")) or "").strip() or None,
                    str(_pick(d, ("dob", "date_of_birth", "birth_date")) or "").strip() or None,
                    str(_pick(d, ("address", "residential_address", "permanent_address")) or "").strip() or None,
                    str(_pick(d, ("id_type", "proof_type", "document_type")) or "").strip() or None,
                    str(_pick(d, ("id_number", "proof_number", "document_number")) or "").strip() or None,
                    str(_pick(d, ("sim_iccid", "iccid", "sim_number", "sim")) or "").strip() or None,
                    _clean_digits(_pick(d, ("imei_activation", "imei_at_activation", "imei"))),
                    str(_pick(d, ("activation_date", "activated_on", "act_date")) or "").strip() or None,
                    str(_pick(d, ("operator", "tsp", "provider")) or "").strip() or None,
                    str(_pick(d, ("circle", "telecom_circle", "lsa")) or "").strip() or None,
                    json.dumps({k: str(v) for k, v in d.items() if v is not None}, ensure_ascii=False),
                ))
                rows_accepted += 1
            _flush_chunks(cur, sql, buf)

        elif rec_type == "BANK":
            sql = """
                INSERT INTO bank_transactions
                (case_id, file_id, evidence_version_id, source_file, source_ref, bank_name, account_number, account_holder,
                 tx_datetime, tx_datetime_raw, narration, debit, credit, balance, mode, counterparty,
                 upi_reference, timezone_note, timestamp_type, raw_json)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """
            for rnum, row in row_iter:
                if not any(c is not None and str(c).strip() for c in row):
                    continue
                rows_read += 1
                d = _row_dict(headers, row)
                dt_raw = str(_pick(d, ("tx_datetime", "transaction_datetime", "txn_datetime", "txn_date", "value_date", "transaction_date", "date")) or "")
                time_part = _pick(d, ("tx_time", "txn_time", "time"))
                if time_part and ":" not in dt_raw:
                    dt_raw = f"{dt_raw} {time_part}".strip()
                dt = parse_datetime_flexible(dt_raw)
                if dt is None:
                    record_rejection(f"Row {rnum}", str(row), f"Invalid or missing transaction date: '{dt_raw}'")
                    continue
                debit = _parse_amount(_pick(d, ("debit", "withdrawal_amt", "withdrawal", "dr_amount", "dr"))) or Decimal("0")
                credit = _parse_amount(_pick(d, ("credit", "deposit_amt", "deposit", "cr_amount", "cr"))) or Decimal("0")
                if debit == 0 and credit == 0:
                    amt = _parse_amount(_pick(d, ("amount", "txn_amount")))
                    dr_cr = str(_pick(d, ("dr_cr", "cr_dr", "type", "tx_type")) or "").upper()
                    if amt is not None:
                        if "CR" in dr_cr or "CREDIT" in dr_cr:
                            credit = abs(amt)
                        else:
                            debit = abs(amt)
                if debit == 0 and credit == 0:
                    record_rejection(f"Row {rnum}", str(row), "Both debit and credit amounts missing/zero")
                    continue
                bal = _parse_amount(_pick(d, ("balance", "closing_balance", "running_balance")))
                narration = str(_pick(d, ("narration", "description", "particulars", "remarks")) or "").strip()
                upi_ref = str(_pick(d, ("upi_reference", "upi_ref", "utr", "rrn", "reference_number", "ref_no", "chq_ref_no")) or "").strip() or None
                if not upi_ref and narration:
                    m = re.search(r"(UPI[/-]?\d{6,16}|UTR\d{6,16}|RRN\d{6,16}|\b\d{12}\b)", narration, re.IGNORECASE)
                    if m:
                        upi_ref = m.group(1).upper()
                mode = str(_pick(d, ("mode", "channel", "payment_mode")) or ("UPI" if "upi" in narration.lower() else "TRANSFER")).strip().upper()
                counterparty = str(_pick(d, ("counterparty", "beneficiary", "payee", "payer", "merchant")) or "").strip() or None
                bank_name = str(_pick(d, ("bank_name", "bank")) or _infer_bank_from_filename(source_file)).strip()
                acct_no = _clean_digits(_pick(d, ("account_number", "account_no", "acct_no", "a_c_no")))
                acct_holder = str(_pick(d, ("account_holder", "holder_name", "customer_name")) or "").strip() or None
                tz_note = str(_pick(d, ("timezone_note", "timezone", "tz")) or "").strip() or None
                ts_type_raw = _pick(d, ("timestamp_type", "ts_type", "event_type"))
                ts_type = _infer_timestamp_type(ts_type_raw, narration)
                buf.append((
                    case_id, file_id, ev_ver_id, source_file, f"Row {rnum}", bank_name, acct_no, acct_holder,
                    dt, dt_raw, narration, debit, credit, bal, mode, counterparty, upi_ref, tz_note, ts_type,
                    json.dumps({k: str(v) for k, v in d.items() if v is not None}, ensure_ascii=False),
                ))
                rows_accepted += 1
                if len(buf) >= batch_size:
                    _flush_chunks(cur, sql, buf)
            _flush_chunks(cur, sql, buf)

        else:
            # Generic tabular file stored row-by-row for search/inspection
            sql = """
                INSERT INTO generic_documents (case_id, file_id, evidence_version_id, source_file, source_ref, content_text, is_ocr)
                VALUES (%s,%s,%s,%s,%s,%s,FALSE)
            """
            for rnum, row in row_iter:
                if not any(c is not None and str(c).strip() for c in row):
                    continue
                rows_read += 1
                d = _row_dict(headers, row)
                buf.append((case_id, file_id, ev_ver_id, source_file, f"Row {rnum}", json.dumps({k: str(v) for k, v in d.items()}, ensure_ascii=False)))
                rows_accepted += 1
                if len(buf) >= batch_size:
                    _flush_chunks(cur, sql, buf)
            _flush_chunks(cur, sql, buf)

        if reject_buf:
            cur.executemany(
                """
                INSERT INTO rejected_rows (case_id, file_id, evidence_version_id, physical_ref, raw_snippet, reason)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                reject_buf,
            )

    summary = {
        "rows_read": rows_read,
        "rows_accepted": rows_accepted,
        "rows_rejected": rows_rejected,
        "warnings": warnings,
        "rejected_samples": rejected_samples,
    }
    _finalize_ev_version(conn, ev_ver_id, summary)
    summary.update({"evidence_version_id": ev_ver_id, "version_num": next_ver, "sha256_hash": sha256_hash, "vault_path": str(vault_path)})
    return summary


def _finalize_ev_version(conn: Any, ev_ver_id: int, summary: dict[str, Any]) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE evidence_file_versions
            SET rows_read=%s, rows_accepted=%s, rows_rejected=%s, warnings_json=%s
            WHERE id=%s
            """,
            (summary["rows_read"], summary["rows_accepted"], summary["rows_rejected"],
             json.dumps(summary["warnings"]), ev_ver_id),
        )


def _to_int(val: Any) -> int | None:
    if val is None or str(val).strip() == "":
        return None
    try:
        return int(float(str(val).strip()))
    except ValueError:
        return None


def _infer_bank_from_filename(name: str) -> str:
    low = name.lower()
    for b in ("hdfc", "sbi", "icici", "axis", "kotak", "iob", "indian bank", "canara", "pnb", "paytm"):
        if b in low:
            return b.upper()
    return "UNKNOWN BANK"


def _parse_caf_text_block(
    conn: Any, case_id: int, file_id: int, source_file: str, source_ref: str, text: str, ev_ver_id: int | None = None
) -> dict[str, Any]:
    """Extract structured subscriber fields from CAF key-value PDF/text (FR-5.3)."""
    def grab(patterns: list[str]) -> str | None:
        for pat in patterns:
            m = re.search(pat, text, re.IGNORECASE)
            if m:
                val = m.group(1).strip().rstrip(".,;")
                if val:
                    return val
        return None

    phone = _clean_phone(grab([r"(?:mobile|phone|msisdn)\s*(?:no\.?|number)?\s*[:\-]\s*([+\d\-\s]{10,16})"]))
    name = grab([r"(?:subscriber|customer|full)\s*name\s*[:\-]\s*([^\n]+)", r"\bname\s*[:\-]\s*([^\n]+)"])
    father = grab([r"(?:father|spouse|s/o|w/o|d/o)[^\n:]*[:\-]\s*([^\n]+)"])
    dob = grab([r"(?:dob|date of birth)\s*[:\-]\s*([^\n]+)"])
    addr = grab([r"address\s*[:\-]\s*([^\n]+)"])
    id_type = grab([r"id\s*type\s*[:\-]\s*([^\n]+)"])
    id_num = grab([r"id\s*(?:no\.?|number)\s*[:\-]\s*([^\n]+)"])
    sim = grab([r"(?:sim|iccid)\s*(?:no\.?|number)?\s*[:\-]\s*([A-Z0-9\-]+)"])
    imei = _clean_digits(grab([r"imei[^\n:]*[:\-]\s*([\d\s]{14,17})"]))
    act_date = grab([r"activation\s*date\s*[:\-]\s*([^\n]+)"])
    operator = grab([r"(?:operator|tsp|provider)\s*[:\-]\s*([^\n]+)"])
    circle = grab([r"circle\s*[:\-]\s*([^\n]+)"])

    if not phone and not name:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO rejected_rows (case_id, file_id, evidence_version_id, physical_ref, raw_snippet, reason)
                VALUES (%s,%s,%s,%s,%s,%s)
                """,
                (case_id, file_id, ev_ver_id, source_ref, text[:240], "Could not extract subscriber name or phone number from CAF text"),
            )
        return {"rows_read": 1, "rows_accepted": 0, "rows_rejected": 1, "warnings": ["CAF PDF missing labeled fields"], "rejected_samples": [{"ref": source_ref, "reason": "Missing subscriber name/phone", "snippet": text[:120]}]}

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO caf_records
            (case_id, file_id, evidence_version_id, source_file, source_ref, phone_number, subscriber_name,
             father_spouse_name, dob, address, id_type, id_number, sim_iccid, imei_activation,
             activation_date, operator, circle, raw_json)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (
                case_id, file_id, ev_ver_id, source_file, source_ref, phone, name,
                father, dob, addr, id_type, id_num, sim, imei, act_date, operator, circle,
                json.dumps({"excerpt": text[:600]}, ensure_ascii=False),
            ),
        )
    return {"rows_read": 1, "rows_accepted": 1, "rows_rejected": 0, "warnings": [], "rejected_samples": []}


def _parse_pdf_file(
    conn: Any, case_id: int, file_id: int, source_file: str, rec_type: str, file_path: Path, ev_ver_id: int | None = None
) -> dict[str, Any]:
    """Parse text-layer PDFs page-by-page (CAF, BANK, OTHER) keeping exact Page N provenance."""
    import fitz

    doc = fitz.open(str(file_path))
    rows_read = 0
    rows_accepted = 0
    rows_rejected = 0
    warnings: list[str] = []
    rejected_samples: list[dict[str, str]] = []

    if rec_type == "CAF":
        full_res = {"rows_read": 0, "rows_accepted": 0, "rows_rejected": 0, "warnings": [], "rejected_samples": []}
        for pno in range(len(doc)):
            txt = doc[pno].get_text("text") or ""
            if len(txt.strip()) < 15:
                continue
            r = _parse_caf_text_block(conn, case_id, file_id, source_file, f"Page {pno + 1}", txt, ev_ver_id)
            full_res["rows_read"] += r["rows_read"]
            full_res["rows_accepted"] += r["rows_accepted"]
            full_res["rows_rejected"] += r["rows_rejected"]
            full_res["warnings"].extend(r["warnings"])
            full_res["rejected_samples"].extend(r["rejected_samples"])
        doc.close()
        return full_res

    if rec_type == "BANK":
        # Parse structured transaction lines from text-layer PDF statements
        line_re = re.compile(
            r"(\d{2,4}[-/]\d{2}[-/]\d{2,4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?)?)\s+(.+?)\s+([\d,]+\.\d{2})\s+(DR|CR|DEBIT|CREDIT)?\s*([\d,]+\.\d{2})?",
            re.IGNORECASE,
        )
        with conn.cursor() as cur:
            for pno in range(len(doc)):
                txt = doc[pno].get_text("text") or ""
                for lno, line in enumerate(txt.splitlines(), start=1):
                    line = line.strip()
                    if not line:
                        continue
                    m = line_re.search(line)
                    if not m:
                        continue
                    rows_read += 1
                    dt_raw, narr, amt_s, drcr, bal_s = m.groups()
                    dt = parse_datetime_flexible(dt_raw)
                    amt = _parse_amount(amt_s)
                    if dt is None or amt is None:
                        rows_rejected += 1
                        cur.execute(
                            "INSERT INTO rejected_rows (case_id, file_id, evidence_version_id, physical_ref, raw_snippet, reason) VALUES (%s,%s,%s,%s,%s,%s)",
                            (case_id, file_id, ev_ver_id, f"Page {pno + 1}, Line {lno}", line[:240], "Could not parse date or amount"),
                        )
                        continue
                    is_cr = (drcr or "").upper().startswith("CR") or "CREDIT" in (drcr or "").upper()
                    debit = Decimal("0") if is_cr else amt
                    credit = amt if is_cr else Decimal("0")
                    bal = _parse_amount(bal_s) if bal_s else None
                    ref_m = re.search(r"(UPI[/-]?\d{6,16}|UTR\d{6,16}|RRN\d{6,16})", narr, re.IGNORECASE)
                    upi_ref = ref_m.group(1).upper() if ref_m else None
                    ts_type = _infer_timestamp_type("", narr)
                    cur.execute(
                        """
                        INSERT INTO bank_transactions
                        (case_id, file_id, evidence_version_id, source_file, source_ref, bank_name, tx_datetime, tx_datetime_raw,
                         narration, debit, credit, balance, mode, upi_reference, timestamp_type, raw_json)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        """,
                        (
                            case_id, file_id, ev_ver_id, source_file, f"Page {pno + 1}, Line {lno}",
                            _infer_bank_from_filename(source_file), dt, dt_raw, narr.strip(),
                            debit, credit, bal, "UPI" if "upi" in narr.lower() else "TRANSFER",
                            upi_ref, ts_type, json.dumps({"line": line}, ensure_ascii=False),
                        ),
                    )
                    rows_accepted += 1
        doc.close()
        if rows_read == 0:
            warnings.append("No structured bank transaction lines matched regex; stored pages as generic text.")
            return _parse_pdf_file_generic(conn, case_id, file_id, source_file, file_path, ev_ver_id)
        return {"rows_read": rows_read, "rows_accepted": rows_accepted, "rows_rejected": rows_rejected, "warnings": warnings, "rejected_samples": rejected_samples}

    doc.close()
    return _parse_pdf_file_generic(conn, case_id, file_id, source_file, file_path, ev_ver_id)


def _parse_pdf_file_generic(conn: Any, case_id: int, file_id: int, source_file: str, file_path: Path, ev_ver_id: int | None = None) -> dict[str, Any]:
    import fitz

    doc = fitz.open(str(file_path))
    accepted = 0
    with conn.cursor() as cur:
        for pno in range(len(doc)):
            txt = doc[pno].get_text("text") or ""
            cur.execute(
                """
                INSERT INTO generic_documents (case_id, file_id, evidence_version_id, source_file, source_ref, content_text, is_ocr)
                VALUES (%s,%s,%s,%s,%s,%s,FALSE)
                """,
                (case_id, file_id, ev_ver_id, source_file, f"Page {pno + 1}", txt),
            )
            accepted += 1
    doc.close()
    return {"rows_read": accepted, "rows_accepted": accepted, "rows_rejected": 0, "warnings": [], "rejected_samples": []}
