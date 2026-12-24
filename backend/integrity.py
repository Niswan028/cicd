"""Evidence integrity, read-only hashing, folder scanning & record-type detection (FR-3.1..3.5, FR-4.1..4.2)."""

from __future__ import annotations

import csv
import hashlib
import io
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config import IMAGE_EXTS, OUTPUT_ROOT_DIR, PDF_EXTS, TABULAR_EXTS, TEXT_EXTS


def compute_sha256_readonly(file_path: Path) -> tuple[str, int, str]:
    """Open file strictly read-only, hash raw bytes before any processing (FR-4.1, FR-4.2)."""
    h = hashlib.sha256()
    size = 0
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
    st = os.stat(file_path)
    mtime_utc = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat()
    return h.hexdigest(), size, mtime_utc


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _detect_pdf_has_text(file_path: Path) -> tuple[bool, str, str | None]:
    """Check whether PDF has extractable text layer (read-only). Returns (has_text, sample_text, err)."""
    try:
        import fitz

        doc = fitz.open(str(file_path))
        samples: list[str] = []
        has_text = False
        for i in range(min(3, len(doc))):
            txt = doc[i].get_text("text") or ""
            if len(txt.strip()) >= 20:
                has_text = True
            samples.append(txt[:2000])
        doc.close()
        return has_text, "\n".join(samples), None
    except Exception as e:
        return False, "", f"Unreadable PDF: {e}"


def _sample_tabular_text(file_path: Path, ext: str) -> tuple[str, str | None]:
    """Read first ~30 rows read-only for header/content classification (FR-3.4)."""
    try:
        if ext in (".csv", ".tsv"):
            delim = "\t" if ext == ".tsv" else ","
            with open(file_path, "r", encoding="utf-8-sig", errors="replace") as f:
                lines = [f.readline() for _ in range(30)]
            return "".join(lines), None
        if ext == ".xlsx":
            import openpyxl

            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            ws = wb.active
            parts = []
            for idx, row in enumerate(ws.iter_rows(values_only=True)):
                if idx >= 30:
                    break
                parts.append(" ".join(str(c) for c in row if c is not None))
            wb.close()
            return "\n".join(parts), None
        if ext == ".xls":
            import xlrd

            wb = xlrd.open_workbook(str(file_path))
            sh = wb.sheet_by_index(0)
            parts = []
            for r in range(min(30, sh.nrows)):
                parts.append(" ".join(str(sh.cell_value(r, c)) for c in range(sh.ncols)))
            return "\n".join(parts), None
    except Exception as e:
        return "", f"Unreadable tabular file: {e}"
    return "", None


def classify_record_type(sample_text: str, file_name: str = "") -> str:
    """Detect CDR, IPDR, CAF, BANK, or OTHER from headers and sample content (FR-3.4)."""
    txt = (sample_text + " " + file_name).lower()

    cdr_hits = sum(
        1
        for kw in (
            "calling", "called", "a_party", "b_party", "a party", "b party",
            "duration", "call type", "call_type", "imei", "imsi", "cell id", "cell_id", "tower", "cgi", "cdr"
        )
        if kw in txt
    )
    ipdr_hits = sum(
        1
        for kw in (
            "source ip", "source_ip", "src_ip", "dest ip", "destination ip", "dst_ip",
            "source port", "src_port", "dest port", "dst_port", "nat", "public ip", "public_ip",
            "session start", "data volume", "bytes", "uplink", "downlink", "ipdr"
        )
        if kw in txt
    )
    caf_hits = sum(
        1
        for kw in (
            "customer acquisition", "caf", "father", "spouse", "iccid", "sim_iccid", "sim number",
            "activation date", "activation_date", "id proof", "id_type", "id_number", "operator",
            "circle", "subscriber name", "dob", "aadhaar"
        )
        if kw in txt
    )
    bank_hits = sum(
        1
        for kw in (
            "narration", "debit", "credit", "withdrawal", "deposit", "balance", "upi",
            "utr", "rrn", "reference", "transaction", "ifsc", "account no", "value date", "txn date",
            "counterparty", "particulars", "chq", "bank"
        )
        if kw in txt
    )

    scores = {
        "CDR": cdr_hits,
        "IPDR": ipdr_hits,
        "CAF": caf_hits,
        "BANK": bank_hits,
    }
    best_type, best_score = max(scores.items(), key=lambda x: x[1])
    if best_score >= 2:
        return best_type
    return "OTHER"


def scan_evidence_folder(evidence_folder: Path, case_output_folder: Path | None = None) -> list[dict[str, Any]]:
    """
    Scan assigned local folder without modifying any file and without parsing.
    Strictly excludes system-managed output folder (FR-12.6).
    Computes SHA-256 hash of raw bytes on first read (FR-4.1).
    """
    if not evidence_folder.exists() or not evidence_folder.is_dir():
        raise FileNotFoundError(f"Evidence folder not found: {evidence_folder}")

    items: list[dict[str, Any]] = []
    for root, dirs, files in os.walk(evidence_folder):
        root_path = Path(root)
        # Skip system-managed output directories if nested inside
        dirs[:] = [
            d
            for d in sorted(dirs)
            if not _is_within(root_path / d, OUTPUT_ROOT_DIR)
            and (case_output_folder is None or not _is_within(root_path / d, case_output_folder))
            and d not in ("__pycache__", ".git", "caselens_outputs")
        ]
        for fname in sorted(files):
            fpath = root_path / fname
            if _is_within(fpath, OUTPUT_ROOT_DIR):
                continue
            if case_output_folder and _is_within(fpath, case_output_folder):
                continue

            ext = fpath.suffix.lower()
            rel = str(fpath.relative_to(evidence_folder)).replace("\\", "/")

            try:
                sha256, size, mtime_utc = compute_sha256_readonly(fpath)
            except Exception as e:
                items.append(
                    {
                        "relative_path": rel,
                        "file_name": fname,
                        "file_ext": ext,
                        "file_format": "UNSUPPORTED",
                        "detected_record_type": "OTHER",
                        "file_size_bytes": 0,
                        "sha256_hash": "",
                        "file_mtime_utc": None,
                        "status": "ERROR",
                        "status_reason": f"Cannot read file: {e}",
                    }
                )
                continue

            file_format = "UNSUPPORTED"
            status = "UNSUPPORTED"
            status_reason = f"Unsupported file extension ({ext or 'none'})"
            rec_type = "OTHER"

            if ext in TABULAR_EXTS:
                sample, err = _sample_tabular_text(fpath, ext)
                file_format = ext.lstrip(".").upper()
                if err:
                    status = "ERROR"
                    status_reason = err
                else:
                    status = "READY"
                    status_reason = "Ready for investigator confirmation"
                    rec_type = classify_record_type(sample, fname)
            elif ext in PDF_EXTS:
                has_text, sample, err = _detect_pdf_has_text(fpath)
                if err:
                    file_format = "UNSUPPORTED"
                    status = "ERROR"
                    status_reason = err
                elif has_text:
                    file_format = "PDF_NATIVE"
                    status = "READY"
                    status_reason = "Text-layer PDF ready for parsing"
                    rec_type = classify_record_type(sample, fname)
                else:
                    file_format = "PDF_SCANNED"
                    status = "NEEDS_OCR"
                    status_reason = "No text layer detected — marked 'needs OCR' (optional FR-6.1)"
                    rec_type = classify_record_type("", fname)
            elif ext in IMAGE_EXTS:
                file_format = "IMAGE"
                status = "NEEDS_OCR"
                status_reason = "Image file — marked 'needs OCR' (optional FR-6.1)"
                rec_type = classify_record_type("", fname)
            elif ext in TEXT_EXTS:
                file_format = "TEXT"
                try:
                    with open(fpath, "r", encoding="utf-8-sig", errors="replace") as f:
                        sample = f.read(4000)
                    status = "READY"
                    status_reason = "Text file ready for parsing"
                    rec_type = classify_record_type(sample, fname)
                except Exception as e:
                    status = "ERROR"
                    status_reason = f"Unreadable text file: {e}"

            items.append(
                {
                    "relative_path": rel,
                    "file_name": fname,
                    "file_ext": ext,
                    "file_format": file_format,
                    "detected_record_type": rec_type,
                    "file_size_bytes": size,
                    "sha256_hash": sha256,
                    "file_mtime_utc": mtime_utc,
                    "status": status,
                    "status_reason": status_reason,
                }
            )
    return items
