"""
Document generation, template storage, versioning, hashing, and strict FR-4.3 metadata enforcement.

- FR-4.3:
  * REPORTS MUST include: case number, source file names & SHA-256 hashes, generating user,
    timestamp, and EXACT disclaimer:
    “This document is a processed extract. Original files are preserved unaltered.”
  * LETTERS and EMAIL DRAFTS MUST include: case number, generating user, timestamp,
    and MUST NOT include source file names, SHA-256 hashes, or that disclaimer!
- FR-4.4: Every generated document is hashed (SHA-256), logged, and versioned (never overwrites).
- FR-12.2: Officer-supplied templates are stored in PostgreSQL and offered for reuse.
- FR-12.3: Missing mandatory fields are detected BEFORE generation; no unfilled placeholders allowed.
- FR-12.4: Reports & letters -> PDF and DOCX; Email drafts -> plain text (.txt).
- FR-12.5: NEVER sends emails — drafts stay in the app.
- FR-12.6: Stored inside system-managed output folder separate from evidence folder.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from backend.analysis import build_structured_case_summary
from backend.config import OUTPUT_ROOT_DIR

EXACT_REPORT_DISCLAIMER = "This document is a processed extract. Original files are preserved unaltered."

DEFAULT_TEMPLATES: list[dict[str, Any]] = [
    {
        "name": "Standard Investigation Report",
        "doc_type": "REPORT",
        "description": "Structured cybercrime case analysis report with findings, timeline summary, and integrity annexure.",
        "required_fields": ["investigating_officer_rank", "recipient_authority"],
        "body_text": (
            "INVESTIGATION ANALYSIS REPORT\n"
            "To: {{recipient_authority}}\n"
            "Crime Number: {{crime_number}} | Station: {{station}}, {{district}}\n"
            "Incident Date: {{incident_date}}\n"
            "Prepared By: {{generated_by}} ({{investigating_officer_rank}})\n"
            "Description: {{description}}\n\n"
            "FINDINGS SUMMARY\n{{findings_summary}}\n\n"
            "NOTE: All findings are analytical indicators for Investigating Officer review and not conclusions of guilt."
        ),
    },
    {
        "name": "Telecom Nodal Officer Notice (Airtel/Jio)",
        "doc_type": "LETTER",
        "description": "Official Sec. 94 BNSS letter requesting CDR, CAF, and IPDR logs from a telecom operator.",
        "required_fields": ["operator_name", "target_number", "date_range", "nodal_email"],
        "body_text": (
            "OFFICIAL NOTICE — SECTION 94 BNSS (PRODUCTION OF TELECOM RECORDS)\n"
            "To: The Nodal Officer, {{operator_name}} ({{nodal_email}})\n"
            "Ref Crime No.: {{crime_number}} | Police Station: {{station}}, {{district}}\n\n"
            "Sir / Madam,\n"
            "In connection with the investigation of Crime No. {{crime_number}}, you are requested to furnish "
            "certified CDR, CAF, and IPDR records for mobile number {{target_number}} covering the period {{date_range}}.\n\n"
            "Kindly provide the certified records along with custodian certificate at the earliest.\n\n"
            "Yours faithfully,\n{{generated_by}}\n{{station}}, {{district}}"
        ),
    },
    {
        "name": "Bank Timestamp Clarification Letter",
        "doc_type": "LETTER",
        "description": "Official request to bank nodal officer for UTC/IST settlement timestamp clarification.",
        "required_fields": ["bank_name", "transaction_ref", "account_number"],
        "body_text": (
            "OFFICIAL REQUEST — TRANSACTION TIMESTAMP & LEDGER CLARIFICATION\n"
            "To: The Nodal Officer, {{bank_name}}\n"
            "Ref Crime No.: {{crime_number}} | Police Station: {{station}}, {{district}}\n\n"
            "Sir / Madam,\n"
            "Please furnish the authoritative authorization timestamp, ledger posting timestamp, timezone offset (UTC/IST), "
            "and NPCI switch settlement log for account {{account_number}}, transaction reference {{transaction_ref}}.\n\n"
            "Yours faithfully,\n{{generated_by}}\n{{station}}, {{district}}"
        ),
    },
    {
        "name": "Official Notice Email Draft",
        "doc_type": "EMAIL",
        "description": "Plain-text email draft for official channel dispatch (NOT sent by CaseLens).",
        "required_fields": ["recipient_name", "target_number", "date_range"],
        "body_text": (
            "Subject: Request for records under Sec. 94 BNSS — Crime No. {{crime_number}}\n"
            "To: {{recipient_name}}\n\n"
            "Sir / Madam,\n"
            "This email draft requests urgent certified records for number {{target_number}} for the period {{date_range}} "
            "in connection with Crime No. {{crime_number}} registered at {{station}}, {{district}}.\n\n"
            "Regards,\n{{generated_by}}"
        ),
    },
]


def seed_default_templates(conn: Any) -> None:
    with conn.cursor() as cur:
        for t in DEFAULT_TEMPLATES:
            cur.execute(
                """
                INSERT INTO templates (name, doc_type, description, body_text, required_fields_json)
                VALUES (%s,%s,%s,%s,%s)
                ON CONFLICT (name) DO NOTHING
                """,
                (t["name"], t["doc_type"], t["description"], t["body_text"], json.dumps(t["required_fields"])),
            )


def extract_placeholders(template_text: str) -> list[str]:
    return sorted(set(re.findall(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}", template_text)))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            ch = f.read(65536)
            if not ch:
                break
            h.update(ch)
    return h.hexdigest()


def _render_findings_block(summary: dict[str, Any]) -> str:
    lines = []
    for i, f in enumerate(summary["findings"], start=1):
        lines.append(f"{i}. [{f['status']}] {f['title']} (v{f['current_version']})")
        lines.append(f"   {f['summary']}")
        if f["sequences"]:
            for seq in f["sequences"]:
                lines.append(f"   - {seq['label']}: {seq['detail']}")
        if f["needed_info"]:
            lines.append("   - Needed to resolve: " + "; ".join(f["needed_info"]))
        lines.append("")
    return "\n".join(lines).strip() or "No findings recorded yet."


def _build_context(conn: Any, case_id: int, username: str, extra_fields: dict[str, str]) -> dict[str, str]:
    summary = build_structured_case_summary(conn, case_id)
    case = summary["case"]
    ctx: dict[str, str] = {
        "crime_number": case["crime_number"],
        "station": case["station"],
        "district": case["district"],
        "incident_date": case["incident_date"],
        "description": case["description"],
        "generated_by": username,
        "findings_summary": _render_findings_block(summary),
    }
    # Auto-fill known case values when empty
    with conn.cursor() as cur:
        cur.execute("SELECT phone_number, operator FROM caf_records WHERE case_id = %s LIMIT 1", (case_id,))
        caf = cur.fetchone()
        if caf:
            ctx.setdefault("target_number", caf["phone_number"] or "")
            ctx.setdefault("operator_name", caf["operator"] or "")
        cur.execute("SELECT bank_name, account_number, upi_reference FROM bank_transactions WHERE case_id = %s LIMIT 1", (case_id,))
        bnk = cur.fetchone()
        if bnk:
            ctx.setdefault("bank_name", bnk["bank_name"] or "")
            ctx.setdefault("account_number", bnk["account_number"] or "")
            ctx.setdefault("transaction_ref", bnk["upi_reference"] or "")

    for k, v in extra_fields.items():
        if v is not None and str(v).strip():
            ctx[k.strip()] = str(v).strip()
    return ctx


def check_missing_fields(conn: Any, case_id: int, template_row: dict[str, Any], username: str, extra_fields: dict[str, str]) -> list[str]:
    ctx = _build_context(conn, case_id, username, extra_fields)
    placeholders = set(extract_placeholders(template_row["body_text"]))
    required = set(json.loads(template_row["required_fields_json"] or "[]"))
    all_needed = sorted(placeholders | required)
    return [k for k in all_needed if not ctx.get(k, "").strip()]


def generate_document(
    conn: Any,
    case_id: int,
    template_row: dict[str, Any],
    user: dict[str, Any],
    extra_fields: dict[str, str],
    formats: list[str] | None = None,
    model_version: str = "deterministic-only",
) -> list[dict[str, Any]]:
    """
    Generate versioned PDF/DOCX (REPORT/LETTER) or plain-text TXT (EMAIL) in system output dir.
    Strictly enforces FR-4.3 metadata separation and FR-12.3 missing-field check.
    """
    missing = check_missing_fields(conn, case_id, template_row, user["username"], extra_fields)
    if missing:
        raise ValueError(f"MISSING_FIELDS:{','.join(missing)}")

    doc_type = template_row["doc_type"]
    ctx = _build_context(conn, case_id, user["username"], extra_fields)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    # Fill template strictly leaving zero unfilled placeholders
    body = template_row["body_text"]
    for k, v in ctx.items():
        body = re.sub(r"\{\{\s*" + re.escape(k) + r"\s*\}\}", lambda _m, val=v: val, body)
    leftover = extract_placeholders(body)
    if leftover:
        raise ValueError(f"MISSING_FIELDS:{','.join(leftover)}")

    with conn.cursor() as cur:
        cur.execute("SELECT crime_number, output_folder FROM cases WHERE id = %s", (case_id,))
        case_row = cur.fetchone()
        crime_no = case_row["crime_number"]
        out_dir = Path(case_row["output_folder"])
        out_dir.mkdir(parents=True, exist_ok=True)

        cur.execute(
            "SELECT file_name, sha256_hash, file_size_bytes FROM evidence_files WHERE case_id = %s AND status IN ('PARSED','PARTIAL') ORDER BY id",
            (case_id,),
        )
        src_files = [dict(r) for r in cur.fetchall()]

        cur.execute(
            "SELECT COALESCE(MAX(version_num), 0) AS max_v FROM generated_documents WHERE case_id = %s AND template_id = %s",
            (case_id, template_row["id"]),
        )
        next_ver = int(cur.fetchone()["max_v"]) + 1

    # STRICT FR-4.3 METADATA RULES
    if doc_type == "REPORT":
        src_lines = "\n".join(
            f"- {sf['file_name']} | SHA-256: {sf['sha256_hash']}" for sf in src_files
        ) or "- (No parsed source files)"
        header_block = (
            f"Case Number: {crime_no}\n"
            f"Version: v{next_ver}\n"
            f"Generated By: {user['username']} ({user['full_name']})\n"
            f"Generated At: {now_iso}\n"
            f"Source Files & SHA-256 Hashes:\n{src_lines}\n"
            f"Disclaimer: {EXACT_REPORT_DISCLAIMER}\n"
            + ("=" * 68)
        )
        disclaimer_included = True
        full_text = f"{header_block}\n\n{body}\n"
    else:
        # LETTER and EMAIL: case number, user, timestamp ONLY — NO source filenames, hashes, or disclaimer!
        header_block = (
            f"Case Number: {crime_no}\n"
            f"Generated By: {user['username']}\n"
            f"Generated At: {now_iso}\n"
            + ("-" * 60)
        )
        disclaimer_included = False
        full_text = f"{header_block}\n\n{body}\n"

    if formats is None:
        formats = ["TXT"] if doc_type == "EMAIL" else ["PDF", "DOCX"]

    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", template_row["name"]).strip("_")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    created_docs = []

    for fmt in formats:
        fmt = fmt.upper()
        if doc_type == "EMAIL" and fmt != "TXT":
            continue
        if doc_type in ("REPORT", "LETTER") and fmt not in ("PDF", "DOCX"):
            continue
        fname = f"{safe_name}_v{next_ver}_{stamp}.{fmt.lower()}"
        fpath = out_dir / fname

        if fmt == "TXT":
            fpath.write_text(full_text, encoding="utf-8")
        elif fmt == "DOCX":
            d = DocxDocument()
            for para in full_text.splitlines():
                d.add_paragraph(para)
            d.save(str(fpath))
        elif fmt == "PDF":
            _write_pdf(fpath, full_text)

        doc_hash = _sha256_file(fpath)
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO generated_documents
                    (case_id, template_id, doc_type, title, version_num, format, file_path,
                     file_name, sha256_hash, source_files_json, generated_by, model_version, disclaimer_included)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING *
                """,
                (
                    case_id,
                    template_row["id"],
                    doc_type,
                    template_row["name"],
                    next_ver,
                    fmt,
                    str(fpath),
                    fname,
                    doc_hash,
                    json.dumps(src_files, ensure_ascii=False),
                    user["id"],
                    model_version,
                    disclaimer_included,
                ),
            )
            created_docs.append(dict(cur.fetchone()))

    return created_docs


def _write_pdf(path: Path, full_text: str) -> None:
    from xml.sax.saxutils import escape

    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=44, rightMargin=44, topMargin=44, bottomMargin=44)
    styles = getSampleStyleSheet()
    body_style = ParagraphStyle(
        "CaseLensBody", parent=styles["Normal"], fontName="Helvetica", fontSize=9.5, leading=13.5, spaceAfter=4
    )
    bold_style = ParagraphStyle(
        "CaseLensBold", parent=body_style, fontName="Helvetica-Bold", fontSize=10.5, spaceBefore=6, spaceAfter=4
    )
    story = []
    for line in full_text.splitlines():
        if not line.strip():
            story.append(Spacer(1, 5))
            continue
        escaped = escape(line)
        if line.isupper() or line.startswith("Case Number:") or line.startswith("Disclaimer:"):
            story.append(Paragraph(escaped, bold_style))
        else:
            story.append(Paragraph(escaped, body_style))
    doc.build(story)


def generate_case_review_note(
    conn: Any, case_id: int, user: dict[str, Any], model_version: str = "deterministic-only"
) -> list[dict[str, Any]]:
    """
    Generate a crisp one-page DRAFT Case Review Note (PDF + DOCX) using the existing
    versioning, SHA-256 hashing, output-folder separation, and FR-4.3 disclaimer workflow.
    No government branding or claim of official NCRP integration.
    """
    from reportlab.lib import colors
    from reportlab.platypus import HRFlowable

    with conn.cursor() as cur:
        cur.execute("SELECT * FROM cases WHERE id = %s", (case_id,))
        case_row = dict(cur.fetchone())
        cur.execute(
            "SELECT file_name, current_version_num, sha256_hash, status FROM evidence_files WHERE case_id = %s AND status IN ('PARSED','PARTIAL') ORDER BY id",
            (case_id,),
        )
        src_files = [dict(r) for r in cur.fetchall()]
        cur.execute(
            "SELECT * FROM findings WHERE case_id = %s AND category IN ('CORRELATION','FINANCIAL') ORDER BY CASE status WHEN 'DISPUTED' THEN 0 ELSE 1 END, id",
            (case_id,),
        )
        findings = [dict(r) for r in cur.fetchall()]
        cur.execute(
            "SELECT COALESCE(MAX(version_num), 0) AS mv FROM generated_documents WHERE case_id = %s AND title = 'Case Review Note'",
            (case_id,),
        )
        next_ver = int(cur.fetchone()["mv"]) + 1

    from backend.analysis import annotate_and_sort_findings, select_primary_correlation_finding
    hydrated_findings = []
    for ff in findings:
        df = dict(ff)
        df["citations"] = json.loads(df.get("citations_json") or "[]")
        df["status_meta"] = json.loads(df.get("status_meta_json") or "{}")
        hydrated_findings.append(df)
    annotate_and_sort_findings(case_row, hydrated_findings)
    primary = select_primary_correlation_finding(case_row, hydrated_findings)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    amt = f"Rs. {float(case_row.get('reported_amount_inr') or 0):,.2f}"
    comp_ref = case_row.get("complaint_ref") or "Not recorded"
    csr_no = (case_row.get("csr_number") or "").strip() or "Not recorded"
    ncrp_ack = (case_row.get("ncrp_ack_masked") or "").strip() or "Not recorded"
    rep_channel = (case_row.get("reporting_channel") or "").strip() or "Not recorded"
    funds_st = (case_row.get("funds_status") or "").strip()
    funds_src = (case_row.get("funds_status_source") or "").strip()
    comp_en = case_row.get("complaint_excerpt_en") or case_row.get("description") or ""
    disputed = primary and primary["status"] == "DISPUTED"
    rel = (primary or {}).get("relationship_type") or "INDICATOR"
    status_meta = (primary or {}).get("status_meta") or {}
    plain_status = status_meta.get("status_label") or (primary["status"] if primary else "Pending")
    plain_headline = status_meta.get("headline") or (primary["title"] if primary else "No finding generated yet.")
    assuming_ist = bool(status_meta.get("assuming_ist"))
    omitted_tz = status_meta.get("omitted_tz_sources") or []
    officer_note = ((primary or {}).get("officer_note") or "").strip() or "No officer remarks recorded yet."
    rev_status = ((primary or {}).get("review_status") or "NEEDS_VERIFICATION").replace("_", " ").title()
    needed = json.loads((primary or {}).get("needed_info_json") or "[]")
    draft_verify_items = json.loads(case_row.get("verification_items_json") or "[]")
    cits = (primary or {}).get("citations") or []
    seqs = json.loads((primary or {}).get("sequences_json") or "[]")

    tz_line = (
        f"Timezone note: Assuming IST (timezone omitted in: {', '.join(omitted_tz)})."
        if assuming_ist and omitted_tz
        else ("Timezone note: Assuming IST (source timezone omitted)." if assuming_ist else "Timezone note: Declared in cited source records.")
    )
    verify_lines = list(needed)
    for vi in draft_verify_items:
        cit_info = vi.get("citation") or {}
        src_tag = f" [Source: {cit_info.get('source_file', 'n/a')} · {cit_info.get('source_ref', 'n/a')}]" if cit_info.get("source_file") else ""
        verify_lines.append(f"[Unresolved — added to draft by {vi.get('added_by', 'IO')}] {vi.get('question', '')}{src_tag}")
    if not verify_lines:
        verify_lines = ["Confirm transaction stage and timezone offset across cited records."]

    funds_line = (
        f"Funds / Bank status (recorded by officer): {funds_st} — Source: {funds_src or 'Not specified'}"
        if funds_st
        else "Funds / Bank status: Not recorded (no confirmed bank hold/lien response attached)."
    )

    def _fmt_cit_line(c: dict[str, Any]) -> str:
        dir_part = f"{c['direction']} · " if c.get("direction") else ""
        amt_part = f"Rs. {float(c['amount_inr']):,.2f} · " if c.get("amount_inr") is not None else ""
        exp_part = "" if c.get("timestamp_type_explicit") is not False else " [type not explicit in file]"
        tz_part = f", TZ: {c['timezone_note']}" if c.get("timezone_note") else ""
        return f"• {c['source_file']} (v{c.get('version_num') or 1}, {c['source_ref']}, {dir_part}{amt_part}{c.get('timestamp_type') or 'EVENT'}{exp_part}{tz_part}) — {c['excerpt']}"

    sections: list[tuple[str, list[str]]] = [
        ("1. WHAT THE COMPLAINANT REPORTED  (Complainant's account)", [
            f'"{comp_en}"',
            f"Channel: {rep_channel}  |  NCRP Ack: {ncrp_ack}  |  CSR: {csr_no}  |  FIR/Crime No.: {case_row['crime_number']}",
            f"Reported Amount: {amt}  |  Complaint Ref: {comp_ref}  |  Incident Date: {case_row['incident_date']}",
        ]),
        ("2. WHAT THE SOURCE RECORDS SUPPORT  (with archived versions)", [
            _fmt_cit_line(c) for c in cits
        ] or ["No source citations available yet."]),
        ("3. FINDING STATUS & SEQUENCE", [
            f"Finding Status: {plain_status}{'  |  Assuming IST' if assuming_ist else ''}  |  Finding Version: v{primary.get('current_version', 1) if primary else 1}  |  Officer Review: {rev_status}",
            plain_headline,
            tz_line,
            primary["summary"] if primary else "",
            *[f"  - {s['label']}: {s.get('order') or s.get('detail')}" for s in seqs],
            "Caution: Temporal proximity alone does not establish who made the call or why the payment occurred.",
        ]),
        ("4. WHAT REMAINS TO VERIFY  (Unresolved)", verify_lines),
        ("5. OFFICER REMARKS, FUNDS STATUS & HANDOVER VERSION", [
            f"Officer remarks: {officer_note}",
            funds_line,
            f"Draft prepared by: {user['username']} ({user['full_name']})  |  Generated: {now_iso}  |  Report Version: v{next_ver}",
            "Source files & SHA-256: " + "; ".join(f"{sf['file_name']} (v{sf['current_version_num'] or 1}: {sf['sha256_hash'][:12]}...)" for sf in src_files),
            f"Disclaimer: {EXACT_REPORT_DISCLAIMER} Official submissions remain outside this prototype.",
        ]),
    ]

    plain_lines = [
        f"CASE REVIEW NOTE — DRAFT FOR OFFICER REVIEW  (v{next_ver})",
        f"Case File: {case_row['title']}  |  Case Number: {case_row['crime_number']}",
        "Synthetic demonstration record — not an official government or NCRP output.",
        "=" * 72,
        "",
    ]
    for h, body in sections:
        plain_lines.append(h)
        plain_lines.extend(b for b in body if b)
        plain_lines.append("")
    full_text = "\n".join(plain_lines)

    out_dir = Path(case_row["output_folder"])
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    created = []

    for fmt in ("PDF", "DOCX"):
        fname = f"Case_Review_Note_v{next_ver}_{stamp}.{fmt.lower()}"
        fpath = out_dir / fname
        if fmt == "DOCX":
            d = DocxDocument()
            for ln in full_text.splitlines():
                d.add_paragraph(ln)
            d.save(str(fpath))
        else:
            from xml.sax.saxutils import escape as _esc
            doc = SimpleDocTemplate(str(fpath), pagesize=A4, leftMargin=38, rightMargin=38, topMargin=32, bottomMargin=28)
            styles = getSampleStyleSheet()
            st_title = ParagraphStyle("CRNTitle", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=14, textColor=colors.HexColor("#0F172A"), spaceAfter=2)
            st_sub = ParagraphStyle("CRNSub", parent=styles["Normal"], fontName="Helvetica", fontSize=8.2, textColor=colors.HexColor("#64748B"), spaceAfter=6)
            st_h = ParagraphStyle("CRNH", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=9.2, textColor=colors.HexColor("#B45309" if disputed else "#1E3A8A"), spaceBefore=8, spaceAfter=3)
            st_b = ParagraphStyle("CRNB", parent=styles["Normal"], fontName="Helvetica", fontSize=8.4, leading=11.4, textColor=colors.HexColor("#1E293B"), spaceAfter=2.5)
            story = [
                Paragraph(f"CASE REVIEW NOTE — DRAFT FOR OFFICER REVIEW (v{next_ver})", st_title),
                Paragraph(_esc(f"Case File: {case_row['title']}  |  Case Number: {case_row['crime_number']}  |  Ref: {comp_ref}  |  Synthetic demo only (no official NCRP/police endorsement)"), st_sub),
                HRFlowable(width="100%", thickness=1.2, color=colors.HexColor("#D97706" if disputed else "#1E40AF")),
            ]
            for h, body in sections:
                story.append(Paragraph(_esc(h), st_h))
                for b in body:
                    if b:
                        story.append(Paragraph(_esc(b.replace("₹", "Rs. ")), st_b))
            doc.build(story)

        doc_hash = _sha256_file(fpath)
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO generated_documents
                    (case_id, template_id, doc_type, title, version_num, format, file_path,
                     file_name, sha256_hash, source_files_json, generated_by, model_version, disclaimer_included)
                VALUES (%s,NULL,'REPORT','Case Review Note',%s,%s,%s,%s,%s,%s,%s,%s,TRUE)
                RETURNING *
                """,
                (case_id, next_ver, fmt, str(fpath), fname, doc_hash, json.dumps(src_files, ensure_ascii=False), user["id"], model_version),
            )
            created.append(dict(cur.fetchone()))

    return created
