"""
Deterministic SQL & Python Analysis, Correlation, Pattern Detection,
Cross-Case Matching & Signature Conflict Reconciliation Engine.

Implements:
- FR-2.4: Cross-case entity matching (phone, IMEI, bank account, name, IP) with citations from BOTH cases.
- FR-8.1: Suspect/number profile (CDR, IPDR, CAF, bank links).
- FR-8.2: Frequency & ranking (top contacts, busiest days, time window, first/last call, unique vs repeat).
- FR-8.3: Cross-record correlation (calls <-> bank tx within configurable window; IPDR IP cross-match).
- FR-8.4: Pattern detection (call forwarding, night-time activity, activity spikes).
- FR-8.5: Financial patterns (rapid credit-then-debit, round-amount transfers).
- FR-8.6: All findings framed as indicators for IO review, NOT guilt conclusions.
- FR-9.1..9.3: "What next?" investigative steps + structured case summary.
- Signature Demo: Multi-export transaction timestamp conflict detection -> DISPUTED finding,
  both possible sequences, required resolution info, and versioned "What changed?" history.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))


def _to_ist_str(dt: datetime | None, raw: str | None = None, include_seconds: bool = False) -> str:
    if dt is None:
        return raw or "unknown time"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    fmt = "%d-%b-%Y %H:%M:%S IST" if include_seconds else "%d-%b-%Y %I:%M %p IST"
    return dt.astimezone(IST).strftime(fmt)


def _fmt_short_time(dt: datetime, include_seconds: bool = False) -> str:
    ist_dt = dt.astimezone(IST)
    if include_seconds:
        return ist_dt.strftime("%H:%M:%S IST")
    return ist_dt.strftime("%I:%M %p").lstrip("0")


def _stage_human_name(ts_type: str | None) -> str:
    t = (ts_type or "").strip().upper()
    if t == "INITIATION_TIME":
        return "initiation"
    if t == "LEDGER_POSTING":
        return "bank posting"
    if t == "SETTLEMENT_TIME":
        return "settlement"
    if t == "TRANSACTION_TIME":
        return "transaction time"
    if t == "CALL_START":
        return "call start"
    return t.replace("_", " ").lower() or "event"


def _fmt_minutes_words(mins: float) -> str:
    abs_m = abs(mins)
    word_map = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}
    if abs(abs_m - round(abs_m)) < 0.05:
        n = int(round(abs_m))
        w = word_map.get(n, str(n))
        return f"{w} minute" if n == 1 else f"{w} minutes"
    return f"{abs_m:.1f} minutes"


def resolve_timezone_label(raw_ts: str | None, tz_note: str | None) -> tuple[str, bool]:
    """Return (human_label, is_known) strictly from actual source metadata."""
    if tz_note and str(tz_note).strip():
        return str(tz_note).strip(), True
    s = str(raw_ts or "").strip()
    low = s.lower()
    if "utc" in low or s.endswith("Z"):
        return "UTC (from record)", True
    if "ist" in low or "+05:30" in s:
        return "IST (+05:30)", True
    return "Not specified in file (interpreted as IST)", False


def resolve_ts_type_meta(raw_json_str: str | None, stored_ts_type: str | None, fallback: str = "EVENT") -> tuple[str, bool]:
    """Return (ts_type_code, is_explicit) strictly from actual source metadata."""
    try:
        meta = json.loads(raw_json_str or "{}")
    except Exception:
        meta = {}
    explicit = any(
        str(meta.get(k) or "").strip() != ""
        for k in ("timestamp_type", "ts_type", "event_type")
    )
    code = (stored_ts_type or fallback).strip().upper()
    return code, explicit


def _rel_to_call(pay_dt: datetime, call_dt: datetime) -> str:
    delta = (pay_dt - call_dt).total_seconds()
    if delta > 0:
        return "after"
    if delta < 0:
        return "before"
    return "at the same minute as"


def _fmt_minutes(mins: float) -> str:
    abs_m = abs(mins)
    if abs(abs_m - round(abs_m)) < 0.05:
        n = int(round(abs_m))
        return "1 minute" if n == 1 else f"{n} minutes"
    return f"{abs_m:.1f} minutes"


def _export_short_label(source_file: str, fallback_idx: int) -> str:
    low = source_file.lower()
    if "payment_app_receipt" in low:
        return "Payment-app receipt"
    if "bank_statement" in low:
        return "Bank statement"
    if "bank_export_1" in low:
        return "Bank Export A"
    if "bank_export_2" in low or "bank_response_" in low:
        return "Bank Export B"
    return f"Bank Export {fallback_idx}"


def _cit(case_id: int, crime_number: str, file_id: int, source_file: str, source_ref: str,
         record_type: str, excerpt: str, record_id: int | None = None,
         evidence_version_id: int | None = None, version_num: int | None = None,
         sha256_hash: str | None = None, timestamp_type: str | None = None,
         amount_inr: float | None = None, transaction_ref: str | None = None,
         timestamp_ist: str | None = None, timestamp_short: str | None = None,
         timestamp_iso: str | None = None, timestamp_raw: str | None = None,
         timezone_note: str | None = None, timezone_known: bool | None = None,
         timestamp_type_explicit: bool | None = None, bank_name: str | None = None,
         direction: str | None = None, debit_inr: float | None = None,
         credit_inr: float | None = None) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "crime_number": crime_number,
        "file_id": file_id,
        "source_file": source_file,
        "source_ref": source_ref,
        "record_type": record_type,
        "record_id": record_id,
        "evidence_version_id": evidence_version_id,
        "version_num": version_num,
        "sha256_hash": sha256_hash,
        "timestamp_type": timestamp_type,
        "amount_inr": amount_inr,
        "transaction_ref": transaction_ref,
        "direction": direction,
        "debit_inr": debit_inr,
        "credit_inr": credit_inr,
        "timestamp_ist": timestamp_ist,
        "timestamp_short": timestamp_short,
        "timestamp_iso": timestamp_iso,
        "timestamp_raw": timestamp_raw,
        "timezone_note": timezone_note,
        "timezone_known": timezone_known,
        "timestamp_type_explicit": timestamp_type_explicit,
        "bank_name": bank_name,
        "excerpt": excerpt[:220],
    }


def _upsert_finding(
    conn: Any,
    case_id: int,
    finding_key: str,
    category: str,
    title: str,
    summary: str,
    status: str,
    severity: str,
    citations: list[dict[str, Any]],
    sequences: list[dict[str, Any]] | None = None,
    needed_info: list[str] | None = None,
    change_reason: str = "Initial deterministic calculation",
    new_source_ref: str | None = None,
    relationship_type: str = "INDICATOR",
    status_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Insert or create a new version of a finding when status/content/citations change."""
    sequences = sequences or []
    needed_info = needed_info or []
    status_meta = status_meta or {}
    cit_json = json.dumps(citations, ensure_ascii=False)
    seq_json = json.dumps(sequences, ensure_ascii=False)
    need_json = json.dumps(needed_info, ensure_ascii=False)
    meta_json = json.dumps(status_meta, ensure_ascii=False)
    ev_ver_ids = sorted({c["evidence_version_id"] for c in citations if c.get("evidence_version_id")})
    ev_ver_json = json.dumps(ev_ver_ids)

    with conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM findings WHERE case_id = %s AND finding_key = %s",
            (case_id, finding_key),
        )
        existing = cur.fetchone()
        if not existing:
            cur.execute(
                """
                INSERT INTO findings
                    (case_id, finding_key, category, title, summary, status, severity,
                     citations_json, sequences_json, needed_info_json, relationship_type, status_meta_json, current_version, updated_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,1,NOW())
                RETURNING *
                """,
                (case_id, finding_key, category, title, summary, status, severity, cit_json, seq_json, need_json, relationship_type, meta_json),
            )
            f = cur.fetchone()
            cur.execute(
                """
                INSERT INTO finding_versions
                    (finding_id, version_num, status, title, summary, citations_json,
                     sequences_json, needed_info_json, relationship_type, evidence_version_ids_json, status_meta_json, change_reason, new_source_ref)
                VALUES (%s,1,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (f["id"], status, title, summary, cit_json, seq_json, need_json, relationship_type, ev_ver_json, meta_json, change_reason, new_source_ref),
            )
            return dict(f)

        # Check whether meaningful change occurred (IGNORE volatile ev_version_id/vN/sha256 metadata if substance unchanged!)
        import re as _re

        def _norm_txt(s: str) -> str:
            return _re.sub(r"\bv\d+\b", "v#", s or "")

        def _semantic_sig(c_json_str: str) -> list[tuple[Any, ...]]:
            try:
                items = json.loads(c_json_str or "[]")
            except Exception:
                return []
            return sorted(
                (c.get("source_file"), c.get("source_ref"), c.get("timestamp_type"), c.get("amount_inr"), c.get("transaction_ref"), _norm_txt(c.get("excerpt", "")))
                for c in items
            )

        def _seq_sig(s_json_str: str) -> list[tuple[Any, ...]]:
            try:
                items = json.loads(s_json_str or "[]")
            except Exception:
                return []
            return [(x.get("label"), x.get("order"), x.get("amount_inr"), x.get("transaction_ref"), x.get("timestamp_type"), x.get("timestamp_ist")) for x in items]

        changed = (
            existing["status"] != status
            or existing["title"] != title
            or _norm_txt(existing["summary"]) != _norm_txt(summary)
            or _semantic_sig(existing["citations_json"]) != _semantic_sig(cit_json)
            or _seq_sig(existing["sequences_json"]) != _seq_sig(seq_json)
            or existing.get("relationship_type") != relationship_type
            or (existing.get("status_meta_json") or "{}") != meta_json
        )
        if not changed:
            return dict(existing)

        new_ver = int(existing["current_version"]) + 1
        cur.execute(
            """
            UPDATE findings
            SET title=%s, summary=%s, status=%s, severity=%s,
                citations_json=%s, sequences_json=%s, needed_info_json=%s,
                relationship_type=%s, status_meta_json=%s, current_version=%s, updated_at=NOW()
            WHERE id=%s
            RETURNING *
            """,
            (title, summary, status, severity, cit_json, seq_json, need_json, relationship_type, meta_json, new_ver, existing["id"]),
        )
        f = cur.fetchone()
        cur.execute(
            """
            INSERT INTO finding_versions
                (finding_id, version_num, status, title, summary, citations_json,
                 sequences_json, needed_info_json, relationship_type, evidence_version_ids_json, status_meta_json, change_reason, new_source_ref)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (f["id"], new_ver, status, title, summary, cit_json, seq_json, need_json, relationship_type, ev_ver_json, meta_json, change_reason, new_source_ref),
        )
        return dict(f)


def recompute_case_findings(conn: Any, case_id: int, corr_window_minutes: int = 15) -> list[dict[str, Any]]:
    """Recompute all deterministic findings, conflicts, patterns & missing-evidence indicators."""
    with conn.cursor() as cur:
        cur.execute("SELECT id, crime_number, owner_user_id FROM cases WHERE id = %s", (case_id,))
        case_row = cur.fetchone()
        if not case_row:
            return []
        crime_no = case_row["crime_number"]

        # Fetch ONLY the latest imported version per evidence file for current calculation,
        # while historical finding_versions stay permanently bound to their original evidence_version_id!
        cur.execute(
            """
            SELECT r.*, efv.version_num AS ev_version_num, efv.sha256_hash AS ev_sha256
            FROM cdr_records r
            LEFT JOIN evidence_file_versions efv ON efv.id = r.evidence_version_id
            WHERE r.case_id = %s
              AND (r.evidence_version_id IS NULL OR r.evidence_version_id = (
                  SELECT MAX(id) FROM evidence_file_versions WHERE file_id = r.file_id
              ))
            ORDER BY r.call_datetime NULLS LAST, r.id
            """,
            (case_id,),
        )
        cdrs = cur.fetchall()
        cur.execute(
            """
            SELECT r.*, efv.version_num AS ev_version_num, efv.sha256_hash AS ev_sha256
            FROM bank_transactions r
            LEFT JOIN evidence_file_versions efv ON efv.id = r.evidence_version_id
            WHERE r.case_id = %s
              AND (r.evidence_version_id IS NULL OR r.evidence_version_id = (
                  SELECT MAX(id) FROM evidence_file_versions WHERE file_id = r.file_id
              ))
            ORDER BY r.tx_datetime NULLS LAST, r.id
            """,
            (case_id,),
        )
        banks = cur.fetchall()
        cur.execute(
            """
            SELECT r.*, efv.version_num AS ev_version_num, efv.sha256_hash AS ev_sha256
            FROM ipdr_records r
            LEFT JOIN evidence_file_versions efv ON efv.id = r.evidence_version_id
            WHERE r.case_id = %s
              AND (r.evidence_version_id IS NULL OR r.evidence_version_id = (
                  SELECT MAX(id) FROM evidence_file_versions WHERE file_id = r.file_id
              ))
            ORDER BY r.session_start NULLS LAST, r.id
            """,
            (case_id,),
        )
        ipdrs = cur.fetchall()
        cur.execute("SELECT * FROM caf_records WHERE case_id = %s ORDER BY id", (case_id,))
        cafs = cur.fetchall()

    # 1. Group bank transactions by UPI/reference number to detect multi-export conflicts (SIGNATURE DEMO!)
    tx_by_ref: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for b in banks:
        ref = (b["upi_reference"] or "").strip().upper()
        if ref:
            tx_by_ref[ref].append(b)

    window_sec = corr_window_minutes * 60
    active_keys: set[str] = set()

    # 2. Cross-record correlation: Calls <-> Bank transactions (FR-8.3 + Conflict vs Agree vs Different Events)
    processed_refs: set[str] = set()
    for b in banks:
        ref = (b["upi_reference"] or "").strip().upper()
        if ref:
            if ref in processed_refs:
                continue
            processed_refs.add(ref)
            versions = tx_by_ref[ref]
        else:
            versions = [b]

        valid_dts = sorted({v["tx_datetime"].astimezone(IST) for v in versions if v["tx_datetime"] is not None})
        distinct_files = list(dict.fromkeys(v["source_file"] for v in versions))
        distinct_ts_types = list(dict.fromkeys((v.get("timestamp_type") or "TRANSACTION_TIME") for v in versions))

        # Classify multi-export relationship accurately:
        #   - DIFFERENT_EVENTS: different timestamp types (e.g. INITIATION_TIME vs SETTLEMENT_TIME)
        #   - CONFLICT: different timestamps for the SAME event/timestamp type
        #   - AGREES: timestamps match (or single source export)
        is_different_events = len(distinct_files) > 1 and len(distinct_ts_types) > 1
        has_conflict = len(valid_dts) > 1 and len(distinct_files) > 1 and not is_different_events
        is_explicit_agree = len(distinct_files) > 1 and len(valid_dts) == 1

        anchor_dt = valid_dts[0] if valid_dts else None
        matched_call = None
        min_abs_gap = 10**9
        for v_dt in valid_dts:
            for c in cdrs:
                if c["call_datetime"] is None:
                    continue
                c_dt = c["call_datetime"].astimezone(IST)
                gap = abs((v_dt - c_dt).total_seconds())
                if gap <= window_sec and gap < min_abs_gap:
                    min_abs_gap = gap
                    matched_call = c

        if not matched_call and not has_conflict and not is_different_events:
            continue

        amt_val = versions[0]["debit"] if versions[0]["debit"] and versions[0]["debit"] > 0 else versions[0]["credit"]
        amt_float = float(amt_val) if amt_val else None
        amt_str = f"₹{amt_float:,.2f}" if amt_float is not None else "amount N/A"
        fkey = f"CALL_BANK_{ref or versions[0]['id']}"
        active_keys.add(fkey)

        citations: list[dict[str, Any]] = []
        # Detect whether sub-minute precision (seconds != 0) is present across the correlated records
        all_dts_for_prec = [dt for dt in valid_dts]
        if matched_call and matched_call["call_datetime"] is not None:
            all_dts_for_prec.append(matched_call["call_datetime"].astimezone(IST))
        has_seconds = any(dt.second != 0 for dt in all_dts_for_prec)

        call_cit = None
        if matched_call:
            c_dt_ist = matched_call["call_datetime"].astimezone(IST)
            c_ist = _to_ist_str(c_dt_ist, matched_call["call_datetime_raw"], include_seconds=has_seconds)
            c_tz_label, c_tz_known = resolve_timezone_label(matched_call["call_datetime_raw"], matched_call.get("timezone_note"))
            c_ts_type, c_ts_explicit = resolve_ts_type_meta(matched_call.get("raw_json"), matched_call.get("timestamp_type"), "CALL_START")
            call_cit = _cit(
                case_id, crime_no, matched_call["file_id"], matched_call["source_file"],
                matched_call["source_ref"], "CDR",
                f"Call {matched_call['calling_number']} → {matched_call['called_number']} at {c_ist} ({matched_call['duration_seconds']}s, {matched_call['call_type']})",
                matched_call["id"],
                evidence_version_id=matched_call.get("evidence_version_id"),
                version_num=matched_call.get("ev_version_num"),
                sha256_hash=matched_call.get("ev_sha256"),
                timestamp_type=c_ts_type,
                timestamp_ist=c_ist,
                timestamp_short=_fmt_short_time(c_dt_ist, include_seconds=has_seconds),
                timestamp_iso=c_dt_ist.isoformat(),
                timestamp_raw=matched_call.get("call_datetime_raw"),
                timezone_note=c_tz_label,
                timezone_known=c_tz_known,
                timestamp_type_explicit=c_ts_explicit or True,  # CDR call start is structurally defined by CDR schema
            )
            citations.append(call_cit)
        # Compute exact per-row direction & amount (NEVER mix row 0's amount with row 1's timestamp!)
        bank_cits = []
        row_value_sigs: set[tuple[str, float | None]] = set()
        for v in versions:
            v_deb = float(v["debit"] or 0)
            v_crd = float(v["credit"] or 0)
            if v_deb > 0 and v_crd == 0:
                v_dir = "DEBIT"
                v_amt = v_deb
            elif v_crd > 0 and v_deb == 0:
                v_dir = "CREDIT"
                v_amt = v_crd
            elif v_deb > 0:
                v_dir = "DEBIT"
                v_amt = v_deb
            else:
                v_dir = "UNKNOWN"
                v_amt = None
            row_value_sigs.add((v_dir, round(v_amt, 2) if v_amt is not None else None))
            v_amt_str = f"₹{v_amt:,.2f}" if v_amt is not None else "amount N/A"
            v_dt_ist = v["tx_datetime"].astimezone(IST) if v["tx_datetime"] else None
            v_ist = _to_ist_str(v_dt_ist, v["tx_datetime_raw"], include_seconds=has_seconds)
            v_tz_label, v_tz_known = resolve_timezone_label(v["tx_datetime_raw"], v.get("timezone_note"))
            v_ts_type, v_ts_explicit = resolve_ts_type_meta(v.get("raw_json"), v.get("timestamp_type"), "TRANSACTION_TIME")
            bc = _cit(
                case_id, crime_no, v["file_id"], v["source_file"],
                v["source_ref"], "BANK",
                f"{v['bank_name']} [{v_dir}] {v_amt_str} ref {ref or 'N/A'} [{v_ts_type}] at {v_ist} — {v['narration']}",
                v["id"],
                evidence_version_id=v.get("evidence_version_id"),
                version_num=v.get("ev_version_num"),
                sha256_hash=v.get("ev_sha256"),
                timestamp_type=v_ts_type,
                amount_inr=v_amt,
                transaction_ref=ref or None,
                timestamp_ist=v_ist,
                timestamp_short=_fmt_short_time(v_dt_ist, include_seconds=has_seconds) if v_dt_ist else None,
                timestamp_iso=v_dt_ist.isoformat() if v_dt_ist else None,
                timestamp_raw=v.get("tx_datetime_raw"),
                timezone_note=v_tz_label,
                timezone_known=v_tz_known,
                timestamp_type_explicit=v_ts_explicit,
                bank_name=v.get("bank_name"),
                direction=v_dir,
                debit_inr=v_deb if v_deb > 0 else 0.0,
                credit_inr=v_crd if v_crd > 0 else 0.0,
            )
            citations.append(bc)
            bank_cits.append((v, bc))

        value_mismatch_across_exports = len(row_value_sigs) > 1

        # Common timezone / metadata flags strictly from actual cited sources
        omitted_tz_sources = list(dict.fromkeys(
            [cit["source_file"] for _v, cit in bank_cits if not cit.get("timezone_known")]
            + ([call_cit["source_file"]] if call_cit and not call_cit.get("timezone_known") else [])
        ))
        assuming_ist = len(omitted_tz_sources) > 0
        ist_clause = ", assuming IST" if assuming_ist else ""
        implicit_type_files = list(dict.fromkeys(
            bv["source_file"] for bv, bc in bank_cits if not bc.get("timestamp_type_explicit")
        ))
        newest_v = max(versions, key=lambda vv: (vv.get("evidence_version_id") or 0, vv.get("id") or 0))
        newest_cit = next((bc for bv, bc in bank_cits if bv["id"] == newest_v["id"]), bank_cits[0][1])

        if has_conflict and matched_call:
            c_dt = matched_call["call_datetime"].astimezone(IST)
            c_time = _fmt_short_time(c_dt, include_seconds=has_seconds)
            t_strs = [_fmt_short_time(dt, include_seconds=has_seconds) for dt in valid_dts]
            ordered_bank = sorted(bank_cits, key=lambda pair: pair[0]["tx_datetime"].astimezone(IST))
            early_v, early_c = ordered_bank[0]
            late_v, late_c = ordered_bank[-1]
            e_dt = early_v["tx_datetime"].astimezone(IST)
            l_dt = late_v["tx_datetime"].astimezone(IST)
            e_time = _fmt_short_time(e_dt, include_seconds=has_seconds)
            l_time = _fmt_short_time(l_dt, include_seconds=has_seconds)
            export_gap_min = abs((l_dt - e_dt).total_seconds()) / 60.0
            gap_phrase = _fmt_minutes(export_gap_min)
            gap_words = _fmt_minutes_words(export_gap_min)
            reverses_order = (e_dt < c_dt < l_dt)
            has_same_minute = any(
                (not has_seconds and bv["tx_datetime"].astimezone(IST).replace(second=0, microsecond=0) == c_dt.replace(second=0, microsecond=0))
                or (bv["tx_datetime"].astimezone(IST) == c_dt)
                for bv, _bc in ordered_bank
            )

            sequences = []
            for idx_b, (bv, bc) in enumerate(ordered_bank, start=1):
                b_dt = bv["tx_datetime"].astimezone(IST)
                p_time = _fmt_short_time(b_dt, include_seconds=has_seconds)
                diff_min = (b_dt - c_dt).total_seconds() / 60.0
                rel_w = _rel_to_call(b_dt, c_dt)
                src_lbl = _export_short_label(bv["source_file"], idx_b)
                if diff_min > 0:
                    order_str = f"Call {c_time} → Payment {p_time} ({diff_min:+.1f} min)"
                    seq_lbl = f"{src_lbl} — Payment After Call"
                elif diff_min < 0:
                    order_str = f"Payment {p_time} → Call {c_time} ({diff_min:+.1f} min)"
                    seq_lbl = f"{src_lbl} — Payment Before Call"
                else:
                    order_str = f"Same recorded minute ({c_time})"
                    seq_lbl = f"{src_lbl} — Same Minute as Call"
                b_ts_type = bc.get("timestamp_type") or "TRANSACTION_TIME"
                b_ts_note = b_ts_type if bc.get("timestamp_type_explicit") else f"{b_ts_type} (not explicit in file)"
                sequences.append({
                    "label": seq_lbl,
                    "source_label": src_lbl,
                    "relation_to_call": rel_w,
                    "diff_from_call_min": round(diff_min, 1),
                    "call_time_short": c_time,
                    "payment_time_short": p_time,
                    "order": order_str,
                    "detail": f"{bv['bank_name']} · {amt_str} · Ref {ref} · {b_ts_note}",
                    "amount_inr": amt_float,
                    "transaction_ref": ref,
                    "timestamp_type": b_ts_type,
                    "timestamp_type_explicit": bc.get("timestamp_type_explicit"),
                    "timezone_note": bc.get("timezone_note"),
                    "timezone_known": bc.get("timezone_known"),
                    "timestamp_ist": _to_ist_str(b_dt, include_seconds=has_seconds),
                    "source_citation": bc,
                    "call_citation": call_cit,
                })

            tz_known_vals = [bc.get("timezone_note") for _bv, bc in bank_cits if bc.get("timezone_known")]
            meta_notes = []
            if len(set(tz_known_vals)) >= 2:
                meta_notes.append(f"Timezone notes differ ({', '.join(sorted(set(tz_known_vals)))}).")
            if omitted_tz_sources:
                meta_notes.append(f"Timezone omitted in: {', '.join(omitted_tz_sources)}.")
            if implicit_type_files:
                meta_notes.append(f"Timestamp type not explicit in: {', '.join(implicit_type_files)}.")
            tz_explain = " ".join(meta_notes) if meta_notes else "Both exports share matching timestamp metadata without explaining the difference."

            needed = [
                "Confirm whether both bank exports record the same transaction stage and which timezone each export uses.",
                f"Request NPCI / UPI switch settlement timestamp (with timezone offset) for reference {ref}.",
                "Request telecom MSC/billing switch clock offset confirmation for the CDR timestamp.",
            ]

            if has_same_minute:
                plain_status_label = "Order unconfirmed"
                plain_headline = f"One bank export records the payment in the same minute as the call ({c_time}){ist_clause}. Order relative to the call cannot be confirmed."
                title = f"Order unconfirmed: same recorded minute ({c_time}) vs {l_time} — {ref}"
                verify_q = f"Confirm sub-minute timestamps, whether both bank exports record the same transaction stage, and which timezone each export uses ({c_time} same recorded minute as call)."
                rel_kind = "UNCONFIRMED"
                change_reason = f"Same recorded minute as call ({c_time}) in one export for ref {ref}"
            elif reverses_order:
                plain_status_label = "Order disputed"
                plain_headline = f"One bank export places the payment before the call ({e_time}) and another places it after ({l_time}){ist_clause}."
                title = f"Order disputed: Call ({c_time}) vs Payment {ref} ({' vs '.join(t_strs)})"
                verify_q = "Confirm whether both bank exports record the same transaction stage and which timezone each export uses."
                rel_kind = "CONFLICT"
                change_reason = f"Conflicting bank export imported for ref {ref}: ordering reversed ({', '.join(t_strs)} vs call {c_time})"
            else:
                both_rel = _rel_to_call(e_dt, c_dt)
                plain_status_label = "Payment time differs"
                plain_headline = f"Both bank exports place the payment {both_rel} the call{ist_clause}. They differ by {gap_words}."
                title = plain_headline
                verify_q = "Confirm whether both bank exports record the same transaction stage and which timezone each export uses."
                rel_kind = "TIME_DIFF"
                change_reason = f"Bank export imported for ref {ref}: {gap_phrase} timestamp difference ({', '.join(t_strs)}; both {both_rel} call {c_time})"

            status_meta = {
                "status_label": plain_status_label,
                "headline": plain_headline,
                "assuming_ist": assuming_ist,
                "omitted_tz_sources": omitted_tz_sources,
                "implicit_type_sources": implicit_type_files,
                "same_minute": has_same_minute,
                "reverses_order": reverses_order,
                "export_gap_minutes": round(export_gap_min, 2),
                "export_gap_words": gap_words,
                "verify_question": verify_q,
                "verify_source_citation": newest_cit,
                "approval_unresolved": False,
                "tone": "AMBER",
            }
            summary = (
                f"{plain_status_label}: {plain_headline} "
                + " vs ".join(
                    f"{v['source_file']} v{v.get('ev_version_num') or 1} ({v['source_ref']}, {v.get('timestamp_type') or 'TRANSACTION_TIME'}) records {_to_ist_str(v['tx_datetime'], v['tx_datetime_raw'], include_seconds=has_seconds)}"
                    for v in versions
                )
                + f". {tz_explain} Presented for Investigating Officer review — not a conclusion of guilt."
            )
            _upsert_finding(
                conn, case_id, fkey, "CORRELATION", title, summary,
                status="DISPUTED", severity="AMBER", citations=citations,
                sequences=sequences, needed_info=needed,
                change_reason=change_reason,
                new_source_ref=f"{newest_v['source_file']} v{newest_v.get('ev_version_num') or 1} · {newest_v['source_ref']}",
                relationship_type=rel_kind,
                status_meta=status_meta,
            )
        elif is_different_events:
            ordered_bank = sorted(bank_cits, key=lambda pair: pair[0]["tx_datetime"].astimezone(IST))
            first_v, first_c = ordered_bank[0]
            last_v, last_c = ordered_bank[-1]
            f_dt = first_v["tx_datetime"].astimezone(IST)
            l_dt = last_v["tx_datetime"].astimezone(IST)
            span_sec = (l_dt - f_dt).total_seconds()
            span_min = span_sec / 60.0
            f_time = _fmt_short_time(f_dt, include_seconds=has_seconds)
            l_time = _fmt_short_time(l_dt, include_seconds=has_seconds)
            t1_code = first_c.get("timestamp_type") or "INITIATION_TIME"
            t2_code = last_c.get("timestamp_type") or "SETTLEMENT_TIME"
            t1_name = _stage_human_name(t1_code) if first_c.get("timestamp_type_explicit") else "stage 1 (type unspecified)"
            t2_name = _stage_human_name(t2_code) if last_c.get("timestamp_type_explicit") else "stage 2 (type unspecified)"

            plain_status_label = "Different transaction stages"
            approval_unresolved = ("INITIATION" in t1_code or "INITIATION" in t2_code)
            if matched_call:
                c_dt = matched_call["call_datetime"].astimezone(IST)
                c_time = _fmt_short_time(c_dt, include_seconds=has_seconds)
                r1 = "predates" if f_dt < c_dt else ("follows" if f_dt > c_dt else "shares the minute of")
                r2 = "predates" if l_dt < c_dt else ("follows" if l_dt > c_dt else "shares the minute of")
                plain_headline = (
                    f"Recorded {t1_name} ({f_time}) {r1} the recorded call start ({c_time}), "
                    f"while {t2_name} ({l_time}) {r2} it{ist_clause}. "
                    f"These describe different transaction stages"
                    + (" and do not establish when the complainant approved the payment." if approval_unresolved else ".")
                )
            else:
                plain_headline = (
                    f"Recorded {t1_name} ({f_time}) and {t2_name} ({l_time}) describe different transaction stages{ist_clause}."
                )

            title = f"{plain_status_label}: {t1_name.title()} ({f_time}) vs {t2_name.title()} ({l_time})"
            summary = (
                f"{plain_headline} "
                f"Sources: {first_v['source_file']} ({first_v['source_ref']}) logs {t1_code} at {_to_ist_str(f_dt, include_seconds=has_seconds)}, "
                f"while {last_v['source_file']} ({last_v['source_ref']}) logs {t2_code} at {_to_ist_str(l_dt, include_seconds=has_seconds)}."
            )
            verify_q = (
                "Confirm when the complainant approved the payment (UPI PIN / authorization timestamp). Initiation and posting timestamps do not establish approval time."
                if approval_unresolved
                else "Confirm with the issuing bank whether each exported stage matches its switch timestamp and timezone."
            )
            status_meta = {
                "status_label": plain_status_label,
                "headline": plain_headline,
                "assuming_ist": assuming_ist,
                "omitted_tz_sources": omitted_tz_sources,
                "implicit_type_sources": implicit_type_files,
                "same_minute": False,
                "reverses_order": False,
                "export_gap_minutes": round(span_min, 2),
                "export_gap_words": _fmt_minutes_words(span_min),
                "verify_question": verify_q,
                "verify_source_citation": first_c,
                "approval_unresolved": approval_unresolved,
                "tone": "TEAL",
            }
            sequences = [
                {
                    "label": f"Event 1 · {t1_name.title()}",
                    "source_label": _export_short_label(first_v["source_file"], 1),
                    "order": f_time,
                    "detail": f"{first_v['bank_name']} · {amt_str} · Ref {ref}",
                    "amount_inr": amt_float,
                    "transaction_ref": ref,
                    "timestamp_type": t1_code,
                    "timestamp_type_explicit": first_c.get("timestamp_type_explicit"),
                    "timezone_note": first_c.get("timezone_note"),
                    "timezone_known": first_c.get("timezone_known"),
                    "timestamp_ist": _to_ist_str(f_dt, include_seconds=has_seconds),
                    "source_citation": first_c,
                    "call_citation": call_cit,
                },
                {
                    "label": f"Event 2 · {t2_name.title()}",
                    "source_label": _export_short_label(last_v["source_file"], 2),
                    "order": f"{l_time} (+{span_min:.1f} min)",
                    "detail": f"{last_v['bank_name']} · {amt_str} · Ref {ref}",
                    "amount_inr": amt_float,
                    "transaction_ref": ref,
                    "timestamp_type": t2_code,
                    "timestamp_type_explicit": last_c.get("timestamp_type_explicit"),
                    "timezone_note": last_c.get("timezone_note"),
                    "timezone_known": last_c.get("timezone_known"),
                    "timestamp_ist": _to_ist_str(l_dt, include_seconds=has_seconds),
                    "source_citation": last_c,
                    "call_citation": call_cit,
                },
            ]
            needed_de = [verify_q] if approval_unresolved else ["Verify stage semantics with issuing bank if needed for court exhibit."]
            _upsert_finding(
                conn, case_id, fkey, "CORRELATION", title, summary,
                status="VERIFIED", severity="INFO", citations=citations,
                sequences=sequences,
                needed_info=needed_de,
                change_reason=f"Distinguished transaction stages ({t1_code} vs {t2_code}) for ref {ref}",
                new_source_ref=f"{newest_v['source_file']} v{newest_v.get('ev_version_num') or 1} · {newest_v['source_ref']}",
                relationship_type="DIFFERENT_EVENTS",
                status_meta=status_meta,
            )
        elif has_conflict:
            t_strs = [_fmt_short_time(dt, include_seconds=has_seconds) for dt in valid_dts]
            plain_status_label = "Payment time differs"
            plain_headline = f"Bank exports record differing timestamps for {ref} ({' vs '.join(t_strs)}){ist_clause}."
            status_meta = {
                "status_label": plain_status_label,
                "headline": plain_headline,
                "assuming_ist": assuming_ist,
                "omitted_tz_sources": omitted_tz_sources,
                "implicit_type_sources": implicit_type_files,
                "verify_question": "Confirm whether both bank exports record the same transaction stage and which timezone each export uses.",
                "verify_source_citation": newest_cit,
                "tone": "AMBER",
            }
            _upsert_finding(
                conn, case_id, fkey, "FINANCIAL", plain_headline,
                f"{plain_headline} No metadata in the source files resolves the discrepancy.",
                status="DISPUTED", severity="AMBER", citations=citations,
                needed_info=[f"NPCI settlement timestamp for {ref}", "Bank core-banking UTC/IST log"],
                change_reason=f"Conflicting export for {ref}",
                new_source_ref=f"{versions[-1]['source_file']} · {versions[-1]['source_ref']}",
                relationship_type="CONFLICT",
                status_meta=status_meta,
            )
        elif matched_call and anchor_dt:
            c_dt = matched_call["call_datetime"].astimezone(IST)
            diff_min = (anchor_dt - c_dt).total_seconds() / 60.0
            same_min = (
                (not has_seconds and anchor_dt.replace(second=0, microsecond=0) == c_dt.replace(second=0, microsecond=0))
                or (anchor_dt == c_dt)
            )
            relation = _rel_to_call(anchor_dt, c_dt)
            c_time = _fmt_short_time(c_dt, include_seconds=has_seconds)
            p_time = _fmt_short_time(anchor_dt, include_seconds=has_seconds)
            b0_cit = bank_cits[0][1]
            b0_stage = _stage_human_name(b0_cit.get("timestamp_type")) if b0_cit.get("timestamp_type_explicit") else "payment"

            if same_min:
                plain_status_label = "Order unconfirmed"
                plain_headline = f"The payment is recorded in the same minute as the call ({c_time}){ist_clause}. Order relative to the call cannot be confirmed."
                verify_q = "Confirm sub-minute timestamps, transaction stage, and timezone offset for this payment and call."
                tone = "AMBER"
                rel_kind = "UNCONFIRMED"
            elif is_explicit_agree:
                plain_status_label = f"Payment recorded {relation} call"
                plain_headline = f"Both bank exports agree that the payment ({p_time}) is recorded {relation} the call ({c_time}){ist_clause}."
                verify_q = (
                    "Confirm the timezone used by each export and whether both report the same transaction stage."
                    if (assuming_ist or implicit_type_files)
                    else "Confirm when the complainant approved the payment (UPI PIN/authorization time)."
                )
                tone = "TEAL"
                rel_kind = "AGREES"
            else:
                plain_status_label = f"{b0_stage.capitalize()} recorded {relation} call" if b0_cit.get("timestamp_type_explicit") else f"Payment recorded {relation} call"
                plain_headline = f"Recorded {b0_stage} ({p_time}) is {relation} the call ({c_time}){ist_clause}."
                verify_q = (
                    "Confirm whether an awaiting receipt or payment-app log is available to inspect earlier transaction stages."
                    if not assuming_ist and b0_cit.get("timestamp_type_explicit")
                    else "Confirm what transaction stage this export records and which timezone it uses."
                )
                tone = "TEAL"
                rel_kind = "AGREES"

            status_meta = {
                "status_label": plain_status_label,
                "headline": plain_headline,
                "assuming_ist": assuming_ist,
                "omitted_tz_sources": omitted_tz_sources,
                "implicit_type_sources": implicit_type_files,
                "same_minute": same_min,
                "reverses_order": False,
                "verify_question": verify_q,
                "verify_source_citation": b0_cit,
                "approval_unresolved": False,
                "tone": tone,
            }
            agree_note = "Both bank exports agree on this timestamp." if is_explicit_agree else "Single export currently imported."
            title = f"Payment ({p_time}) recorded {relation} call ({c_time}) — {ref or 'UPI'}" if not same_min else plain_headline
            summary = (
                f"{plain_headline} "
                f"Call recorded at {_to_ist_str(c_dt, include_seconds=has_seconds)} ({matched_call['source_file']}, {matched_call['source_ref']}). "
                f"{b0_stage.capitalize()} of {amt_str} (ref {ref or 'N/A'}) recorded at {_to_ist_str(anchor_dt, include_seconds=has_seconds)} "
                f"({versions[0]['source_file']}, {versions[0]['source_ref']}). "
                f"{agree_note} Indicator for IO verification — does not establish causation or guilt."
            )
            _upsert_finding(
                conn, case_id, fkey, "CORRELATION", title, summary,
                status="DISPUTED" if same_min else "INDICATOR",
                severity="AMBER" if same_min else "INFO",
                citations=citations,
                sequences=[{
                    "label": "Agreed Sequence" if is_explicit_agree else "Single Observed Sequence",
                    "source_label": _export_short_label(versions[0]["source_file"], 1),
                    "relation_to_call": relation,
                    "diff_from_call_min": round(diff_min, 1),
                    "call_time_short": c_time,
                    "payment_time_short": p_time,
                    "order": (f"Same recorded minute ({c_time})" if same_min else (f"Call {c_time} → Payment {p_time} ({diff_min:+.1f} min)" if diff_min >= 0 else f"Payment {p_time} → Call {c_time} ({diff_min:+.1f} min)")),
                    "detail": f"{versions[0]['bank_name']} · {amt_str} · Ref {ref or 'N/A'} · {b0_cit.get('timestamp_type')}",
                    "amount_inr": amt_float,
                    "transaction_ref": ref or None,
                    "timestamp_type": b0_cit.get("timestamp_type"),
                    "timestamp_type_explicit": b0_cit.get("timestamp_type_explicit"),
                    "timezone_note": b0_cit.get("timezone_note"),
                    "timezone_known": b0_cit.get("timezone_known"),
                    "timestamp_ist": _to_ist_str(anchor_dt, include_seconds=has_seconds),
                    "source_citation": b0_cit,
                    "call_citation": call_cit,
                }],
                needed_info=[verify_q],
                change_reason=f"Matched call ({c_time}) and {b0_stage} ({p_time}) — {'AGREES across exports' if is_explicit_agree else 'single export'}",
                new_source_ref=f"{newest_v['source_file']} v{newest_v.get('ev_version_num') or 1} · {newest_v['source_ref']}",
                relationship_type=rel_kind,
                status_meta=status_meta,
            )

    # 3. CDR Pattern Detection: Night-time activity (00:00–05:00 IST), Call forwarding, Activity spikes (FR-8.4)
    night_calls = [
        c for c in cdrs
        if c["call_datetime"] is not None and 0 <= c["call_datetime"].astimezone(IST).hour < 5
    ]
    if night_calls:
        fkey = "PATTERN_NIGHT_ACTIVITY"
        active_keys.add(fkey)
        ncits = [
            _cit(case_id, crime_no, c["file_id"], c["source_file"], c["source_ref"], "CDR",
                 f"Night call {c['calling_number']} → {c['called_number']} at {_to_ist_str(c['call_datetime'])}", c["id"])
            for c in night_calls[:6]
        ]
        _upsert_finding(
            conn, case_id, fkey, "PATTERN",
            f"Night-time call activity detected ({len(night_calls)} call(s), 00:00–05:00 IST)",
            f"{len(night_calls)} CDR record(s) occurred between midnight and 5:00 AM IST. Indicator for officer review.",
            status="INDICATOR", severity="AMBER" if len(night_calls) >= 3 else "INFO", citations=ncits,
        )

    fwd_calls = [c for c in cdrs if c["call_type"] and any(k in c["call_type"].upper() for k in ("FWD", "FORWARD", "CF"))]
    if fwd_calls:
        fkey = "PATTERN_CALL_FORWARDING"
        active_keys.add(fkey)
        fcits = [
            _cit(case_id, crime_no, c["file_id"], c["source_file"], c["source_ref"], "CDR",
                 f"Forwarded call {c['calling_number']} → {c['called_number']} ({c['call_type']})", c["id"])
            for c in fwd_calls[:6]
        ]
        _upsert_finding(
            conn, case_id, fkey, "PATTERN",
            f"Call forwarding indicator ({len(fwd_calls)} record(s))",
            f"Found {len(fwd_calls)} call forwarding event(s). May obscure actual recipient device; verify with TSP.",
            status="INDICATOR", severity="AMBER", citations=fcits,
        )

    # Daily spike detection (mean + 2*std or >= 3x median when >= 3 days)
    day_counts: Counter[str] = Counter()
    for c in cdrs:
        if c["call_datetime"]:
            day_counts[c["call_datetime"].astimezone(IST).strftime("%Y-%m-%d")] += 1
    if len(day_counts) >= 2:
        avg_d = sum(day_counts.values()) / len(day_counts)
        spikes = [(d, cnt) for d, cnt in day_counts.items() if cnt >= max(5, avg_d * 2.0)]
        if spikes:
            fkey = "PATTERN_ACTIVITY_SPIKE"
            active_keys.add(fkey)
            spike_days = ", ".join(f"{d} ({cnt} calls)" for d, cnt in sorted(spikes))
            scits = [
                _cit(case_id, crime_no, c["file_id"], c["source_file"], c["source_ref"], "CDR",
                     f"Spike day call at {_to_ist_str(c['call_datetime'])}", c["id"])
                for c in cdrs if c["call_datetime"] and c["call_datetime"].astimezone(IST).strftime("%Y-%m-%d") in {d for d, _ in spikes}
            ][:6]
            _upsert_finding(
                conn, case_id, fkey, "PATTERN",
                f"Call volume spike on {spike_days}",
                f"Daily average is {avg_d:.1f} calls/day; elevated activity detected on {spike_days}. Indicator for review.",
                status="INDICATOR", severity="AMBER", citations=scits,
            )

    # 4. Financial Patterns: Rapid credit-then-debit & Round-amount transfers (FR-8.5)
    seen_bank_refs = set()
    dedup_banks = []
    for b in banks:
        key = ((b["upi_reference"] or "").upper(), b["source_file"], b["source_ref"])
        if key not in seen_bank_refs:
            seen_bank_refs.add(key)
            dedup_banks.append(b)

    rapid_pairs = []
    credits = [b for b in dedup_banks if b["credit"] and b["credit"] > 0 and b["tx_datetime"]]
    debits = [b for b in dedup_banks if b["debit"] and b["debit"] > 0 and b["tx_datetime"]]
    for cr in credits:
        for dr in debits:
            if cr["source_file"] == dr["source_file"] and cr["source_ref"] == dr["source_ref"]:
                continue
            dt_sec = (dr["tx_datetime"] - cr["tx_datetime"]).total_seconds()
            if 0 <= dt_sec <= 3600:
                cr_amt, dr_amt = float(cr["credit"]), float(dr["debit"])
                if dr_amt >= 0.5 * cr_amt:
                    rapid_pairs.append((cr, dr, dt_sec / 60.0))
    if rapid_pairs:
        fkey = "FIN_RAPID_CREDIT_DEBIT"
        active_keys.add(fkey)
        rcits = []
        for cr, dr, mins in rapid_pairs[:3]:
            rcits.append(_cit(case_id, crime_no, cr["file_id"], cr["source_file"], cr["source_ref"], "BANK",
                              f"Credit ₹{float(cr['credit']):,.2f} at {_to_ist_str(cr['tx_datetime'])}", cr["id"]))
            rcits.append(_cit(case_id, crime_no, dr["file_id"], dr["source_file"], dr["source_ref"], "BANK",
                              f"Debit ₹{float(dr['debit']):,.2f} ({mins:.1f} min later)", dr["id"]))
        _upsert_finding(
            conn, case_id, fkey, "FINANCIAL",
            f"Rapid credit-then-debit pattern ({len(rapid_pairs)} pair(s) within 60 min)",
            "Funds credited were substantially debited within 60 minutes. Indicator for mule/layering verification — not a conclusion of guilt.",
            status="INDICATOR", severity="AMBER", citations=rcits,
        )

    round_txs = [
        b for b in dedup_banks
        if max(float(b["debit"] or 0), float(b["credit"] or 0)) >= 5000
        and max(float(b["debit"] or 0), float(b["credit"] or 0)) % 1000 == 0
    ]
    if round_txs:
        fkey = "FIN_ROUND_AMOUNTS"
        active_keys.add(fkey)
        rcits = [
            _cit(case_id, crime_no, b["file_id"], b["source_file"], b["source_ref"], "BANK",
                 f"{b['mode']} ₹{max(float(b['debit']), float(b['credit'])):,.0f} ({b['upi_reference'] or 'no ref'})", b["id"])
            for b in round_txs[:6]
        ]
        _upsert_finding(
            conn, case_id, fkey, "FINANCIAL",
            f"Round-amount transfers detected ({len(round_txs)} record(s) ≥ ₹5,000)",
            "Transactions in exact multiples of ₹1,000 may warrant counterparty verification. Indicator for IO review.",
            status="INDICATOR", severity="INFO", citations=rcits,
        )

    # 5. Missing Evidence Check (FR-9.1, FR-9.2)
    missing_items = []
    if cdrs and not cafs:
        missing_items.append("CAF/subscriber records missing for parsed CDR phone numbers — submit TSP request under Sec. 94 BNSS.")
    if cdrs and not ipdrs:
        missing_items.append("IPDR session records missing — request ISP/TSP NAT logs for data-session correlation.")
    if banks and not cdrs:
        missing_items.append("CDR call logs missing — cannot correlate payment timings with suspect calls.")
    if missing_items:
        fkey = "MISSING_EVIDENCE_CHECK"
        active_keys.add(fkey)
        _upsert_finding(
            conn, case_id, fkey, "MISSING_EVIDENCE",
            f"Missing record types ({len(missing_items)} gap(s) identified)",
            " ".join(missing_items),
            status="MISSING", severity="AMBER", citations=[], needed_info=missing_items,
        )

    # 6. Cross-case entity links (FR-2.4)
    recompute_cross_case_links(conn, case_row["owner_user_id"])

    return get_case_findings(conn, case_id)


def recompute_cross_case_links(conn: Any, owner_user_id: int) -> list[dict[str, Any]]:
    """Find common phone, IMEI, bank account, name, or IP across the IO's cases (FR-2.4)."""
    with conn.cursor() as cur:
        cur.execute("SELECT id, crime_number FROM cases WHERE owner_user_id = %s ORDER BY id", (owner_user_id,))
        cases = cur.fetchall()
        if len(cases) < 2:
            return []

        case_map = {c["id"]: c["crime_number"] for c in cases}
        cids = list(case_map.keys())
        # Index entity -> {case_id: first_citation}
        entities: dict[tuple[str, str], dict[int, dict[str, Any]]] = defaultdict(dict)

        def add(etype: str, val: str | None, cid: int, fid: int, sf: str, sref: str, rtype: str, excerpt: str, rid: int):
            if not val:
                return
            v = str(val).strip()
            if len(v) < 4:
                return
            if cid not in entities[(etype, v)]:
                entities[(etype, v)][cid] = _cit(cid, case_map[cid], fid, sf, sref, rtype, excerpt, rid)

        cur.execute("SELECT * FROM cdr_records WHERE case_id = ANY(%s)", (cids,))
        for r in cur.fetchall():
            add("PHONE", r["calling_number"], r["case_id"], r["file_id"], r["source_file"], r["source_ref"], "CDR", f"Calling {r['calling_number']} at {_to_ist_str(r['call_datetime'])}", r["id"])
            add("PHONE", r["called_number"], r["case_id"], r["file_id"], r["source_file"], r["source_ref"], "CDR", f"Called {r['called_number']} at {_to_ist_str(r['call_datetime'])}", r["id"])
            add("IMEI", r["imei"], r["case_id"], r["file_id"], r["source_file"], r["source_ref"], "CDR", f"IMEI {r['imei']}", r["id"])

        cur.execute("SELECT * FROM caf_records WHERE case_id = ANY(%s)", (cids,))
        for r in cur.fetchall():
            add("PHONE", r["phone_number"], r["case_id"], r["file_id"], r["source_file"], r["source_ref"], "CAF", f"CAF {r['subscriber_name']} ({r['phone_number']})", r["id"])
            add("IMEI", r["imei_activation"], r["case_id"], r["file_id"], r["source_file"], r["source_ref"], "CAF", f"CAF IMEI {r['imei_activation']}", r["id"])
            add("NAME", (r["subscriber_name"] or "").upper(), r["case_id"], r["file_id"], r["source_file"], r["source_ref"], "CAF", f"Subscriber {r['subscriber_name']}", r["id"])

        cur.execute("SELECT * FROM bank_transactions WHERE case_id = ANY(%s)", (cids,))
        for r in cur.fetchall():
            add("ACCOUNT", r["account_number"], r["case_id"], r["file_id"], r["source_file"], r["source_ref"], "BANK", f"Acct {r['account_number']} ({r['bank_name']})", r["id"])
            add("ACCOUNT", r["counterparty"], r["case_id"], r["file_id"], r["source_file"], r["source_ref"], "BANK", f"Counterparty {r['counterparty']}", r["id"])

        cur.execute("SELECT * FROM ipdr_records WHERE case_id = ANY(%s)", (cids,))
        for r in cur.fetchall():
            add("IP", r["public_ip"], r["case_id"], r["file_id"], r["source_file"], r["source_ref"], "IPDR", f"Public IP {r['public_ip']}", r["id"])
            add("IP", r["source_ip"], r["case_id"], r["file_id"], r["source_file"], r["source_ref"], "IPDR", f"Source IP {r['source_ip']}", r["id"])

        cur.execute("DELETE FROM cross_case_links WHERE case_a_id = ANY(%s) OR case_b_id = ANY(%s)", (cids, cids))
        inserted = []
        for (etype, val), cmap in entities.items():
            if len(cmap) < 2:
                continue
            matched_ids = sorted(cmap.keys())
            for i in range(len(matched_ids)):
                for j in range(i + 1, len(matched_ids)):
                    ca, cb = matched_ids[i], matched_ids[j]
                    cur.execute(
                        """
                        INSERT INTO cross_case_links
                            (case_a_id, case_b_id, entity_type, entity_value, case_a_citation_json, case_b_citation_json)
                        VALUES (%s,%s,%s,%s,%s,%s)
                        ON CONFLICT DO NOTHING
                        """,
                        (ca, cb, etype, val, json.dumps(cmap[ca], ensure_ascii=False), json.dumps(cmap[cb], ensure_ascii=False)),
                    )
                    inserted.append({"case_a_id": ca, "case_b_id": cb, "entity_type": etype, "entity_value": val})
        return inserted


def annotate_and_sort_findings(case_row: dict[str, Any] | None, findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deterministically identify the case's primary matched transaction finding by EXACT
    direction (DEBIT/CREDIT) + reported_amount_inr + distinct reference identity.
    NEVER silently picks the first bank row, nearest timestamp, or unrelated credit!
    If multiple distinct references match direction + amount, explicitly flags match ambiguity."""
    if not findings:
        return findings
    rep_amt = float((case_row or {}).get("reported_amount_inr") or 0.0)
    desc_low = f"{(case_row or {}).get('description', '')} {(case_row or {}).get('complaint_excerpt_en', '')}".lower()
    expects_debit = any(k in desc_low for k in ("debit", "transferred", "transfer", "paid", "sent", "approved", "upi"))
    expected_dir = "DEBIT" if expects_debit else None

    exact_matches: list[dict[str, Any]] = []
    for f in findings:
        f["is_primary"] = False
        f["match_status"] = "UNMATCHED"
        if f.get("category") != "CORRELATION":
            continue
        bank_cits = [c for c in f.get("citations", []) if c.get("record_type") == "BANK"]
        if not bank_cits:
            continue
        # Match ONLY when direction & exact amount agree with reported complaint (if reported_amount_inr > 0)
        if rep_amt > 0:
            amt_ok = all(
                c.get("amount_inr") is not None and abs(float(c["amount_inr"]) - rep_amt) < 0.01
                for c in bank_cits
            )
            dir_ok = (expected_dir is None) or all(
                (c.get("direction") or "").upper() == expected_dir for c in bank_cits
            )
            if amt_ok and dir_ok:
                exact_matches.append(f)
        else:
            exact_matches.append(f)

    if len(exact_matches) == 1:
        hit = exact_matches[0]
        hit["is_primary"] = True
        hit["match_status"] = "EXACT_MATCH"
        sm = dict(hit.get("status_meta") or {})
        sm["match_status"] = "EXACT_MATCH"
        sm["match_ambiguity"] = False
        hit["status_meta"] = sm
    elif len(exact_matches) > 1:
        refs = [
            next((c.get("transaction_ref") for c in f.get("citations", []) if c.get("record_type") == "BANK"), f["finding_key"])
            for f in exact_matches
        ]
        # Prefer any disputed match first, otherwise deterministic key sort — AND explicitly warn officer!
        exact_matches.sort(key=lambda x: (0 if x["status"] == "DISPUTED" else 1, x["finding_key"]))
        for idx, hit in enumerate(exact_matches):
            hit["is_primary"] = (idx == 0)
            hit["match_status"] = "AMBIGUOUS"
            sm = dict(hit.get("status_meta") or {})
            sm["match_status"] = "AMBIGUOUS"
            sm["match_ambiguity"] = True
            sm["ambiguous_refs"] = refs
            sm["ambiguity_warning"] = (
                f"Multiple {expected_dir or 'payment'} records match ₹{rep_amt:,.2f} with different references "
                f"({', '.join(str(r) for r in refs)}). Confirm which transaction reference is under complaint."
            )
            hit["status_meta"] = sm

    findings.sort(
        key=lambda f: (
            0 if f.get("is_primary") else 1,
            0 if f.get("status") == "DISPUTED" else (1 if f.get("status") == "MISSING" else 2),
            0 if f.get("category") == "CORRELATION" else 1,
            str(f.get("finding_key") or ""),
        )
    )
    return findings


def select_primary_correlation_finding(case_row: dict[str, Any] | None, findings: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return the exact matched correlation finding (never an unrelated credit or wrong row!)."""
    if not findings:
        return None
    for f in findings:
        if f.get("is_primary"):
            return f
    annotated = annotate_and_sort_findings(case_row, [dict(x) for x in findings])
    return next((f for f in annotated if f.get("is_primary")), None) or next((f for f in annotated if f.get("category") == "CORRELATION"), None) or annotated[0]


def get_case_findings(conn: Any, case_id: int) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM cases WHERE id = %s", (case_id,))
        case_row = cur.fetchone()
        cur.execute(
            "SELECT * FROM findings WHERE case_id = %s ORDER BY CASE status WHEN 'DISPUTED' THEN 0 WHEN 'MISSING' THEN 1 ELSE 2 END, updated_at DESC, id ASC",
            (case_id,),
        )
        rows = cur.fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["citations"] = json.loads(d.pop("citations_json") or "[]")
        d["sequences"] = json.loads(d.pop("sequences_json") or "[]")
        d["needed_info"] = json.loads(d.pop("needed_info_json") or "[]")
        d["status_meta"] = json.loads(d.pop("status_meta_json", None) or "{}")
        out.append(d)
    return annotate_and_sort_findings(dict(case_row) if case_row else None, out)


def get_finding_what_changed(conn: Any, case_id: int) -> list[dict[str, Any]]:
    """Return version diffs for findings that have >1 version (Signature Demo 'What changed?' view)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, finding_key, title, status, current_version FROM findings WHERE case_id = %s AND current_version > 1 ORDER BY updated_at DESC",
            (case_id,),
        )
        changed = cur.fetchall()
        results = []
        for f in changed:
            cur.execute("SELECT * FROM finding_versions WHERE finding_id = %s ORDER BY version_num DESC", (f["id"],))
            vers = []
            for v in cur.fetchall():
                vd = dict(v)
                vd["citations"] = json.loads(vd.pop("citations_json") or "[]")
                vd["sequences"] = json.loads(vd.pop("sequences_json") or "[]")
                vd["needed_info"] = json.loads(vd.pop("needed_info_json") or "[]")
                vd["status_meta"] = json.loads(vd.pop("status_meta_json", None) or "{}")
                vers.append(vd)
            results.append({
                "finding_id": f["id"],
                "finding_key": f["finding_key"],
                "current_title": f["title"],
                "current_status": f["status"],
                "current_version": f["current_version"],
                "latest": vers[0] if vers else None,
                "previous": vers[1] if len(vers) > 1 else None,
                "all_versions": vers,
            })
    return results


def get_suspect_profile(conn: Any, case_id: int, phone_or_query: str) -> dict[str, Any]:
    """FR-8.1: Complete suspect/number profile across CDR, IPDR, CAF, and bank links."""
    q = phone_or_query.strip()
    digits = "".join(ch for ch in q if ch.isdigit())
    with conn.cursor() as cur:
        cur.execute("SELECT crime_number FROM cases WHERE id = %s", (case_id,))
        c_row = cur.fetchone()
        crime_no = c_row["crime_number"] if c_row else ""

        cur.execute(
            """
            SELECT * FROM cdr_records
            WHERE case_id = %s AND (calling_number = %s OR called_number = %s OR imei = %s)
            ORDER BY call_datetime NULLS LAST
            """,
            (case_id, digits or q, digits or q, digits or q),
        )
        cdrs = cur.fetchall()

        cur.execute("SELECT * FROM caf_records WHERE case_id = %s AND (phone_number = %s OR imei_activation = %s OR subscriber_name ILIKE %s)",
                    (case_id, digits or q, digits or q, f"%{q}%"))
        cafs = cur.fetchall()

        cur.execute("SELECT * FROM ipdr_records WHERE case_id = %s AND (subscriber_number = %s OR source_ip = %s OR public_ip = %s)",
                    (case_id, digits or q, q, q))
        ipdrs = cur.fetchall()

        cur.execute("SELECT * FROM bank_transactions WHERE case_id = %s AND (narration ILIKE %s OR counterparty ILIKE %s OR account_number = %s)",
                    (case_id, f"%{q}%", f"%{q}%", digits or q))
        banks = cur.fetchall()

    return {
        "query": q,
        "case_id": case_id,
        "crime_number": crime_no,
        "cdr_count": len(cdrs),
        "total_duration_seconds": sum(r["duration_seconds"] for r in cdrs),
        "unique_imeis": sorted({r["imei"] for r in cdrs if r["imei"]}),
        "caf_records": [
            {
                "subscriber_name": r["subscriber_name"],
                "phone_number": r["phone_number"],
                "operator": r["operator"],
                "circle": r["circle"],
                "address": r["address"],
                "imei_activation": r["imei_activation"],
                "citation": _cit(case_id, crime_no, r["file_id"], r["source_file"], r["source_ref"], "CAF",
                                 f"{r['subscriber_name']} ({r['phone_number']})", r["id"]),
            }
            for r in cafs
        ],
        "ipdr_count": len(ipdrs),
        "bank_links_count": len(banks),
        "sample_cdr_citations": [
            _cit(case_id, crime_no, r["file_id"], r["source_file"], r["source_ref"], "CDR",
                 f"{r['calling_number']}→{r['called_number']} at {_to_ist_str(r['call_datetime'])} ({r['duration_seconds']}s)", r["id"])
            for r in cdrs[:8]
        ],
        "sample_bank_citations": [
            _cit(case_id, crime_no, r["file_id"], r["source_file"], r["source_ref"], "BANK",
                 f"{r['bank_name']} {r['upi_reference'] or ''} Dr:{r['debit']} Cr:{r['credit']}", r["id"])
            for r in banks[:6]
        ],
    }


def get_frequency_ranking(
    conn: Any, case_id: int, start_hour: int | None = None, end_hour: int | None = None
) -> dict[str, Any]:
    """FR-8.2: Top contacts, busiest days, window filter (e.g. 2–4 AM), first/last calls, unique vs repeat."""
    with conn.cursor() as cur:
        cur.execute("SELECT crime_number FROM cases WHERE id = %s", (case_id,))
        c_row = cur.fetchone()
        crime_no = c_row["crime_number"] if c_row else ""
        cur.execute("SELECT * FROM cdr_records WHERE case_id = %s ORDER BY call_datetime NULLS LAST", (case_id,))
        cdrs = cur.fetchall()

    contacts: Counter[str] = Counter()
    days: Counter[str] = Counter()
    first_last: dict[str, dict[str, Any]] = {}
    window_calls: list[dict[str, Any]] = []

    for r in cdrs:
        for num in (r["calling_number"], r["called_number"]):
            if num:
                contacts[num] += 1
        if r["call_datetime"]:
            dt_ist = r["call_datetime"].astimezone(IST)
            dstr = dt_ist.strftime("%Y-%m-%d")
            days[dstr] += 1
            if dstr not in first_last:
                first_last[dstr] = {
                    "first": _to_ist_str(dt_ist),
                    "first_ref": f"{r['source_file']} · {r['source_ref']}",
                    "last": _to_ist_str(dt_ist),
                    "last_ref": f"{r['source_file']} · {r['source_ref']}",
                }
            else:
                first_last[dstr]["last"] = _to_ist_str(dt_ist)
                first_last[dstr]["last_ref"] = f"{r['source_file']} · {r['source_ref']}"
            if start_hour is not None and end_hour is not None:
                h = dt_ist.hour
                in_win = (start_hour <= h < end_hour) if start_hour <= end_hour else (h >= start_hour or h < end_hour)
                if in_win:
                    window_calls.append(
                        _cit(case_id, crime_no, r["file_id"], r["source_file"], r["source_ref"], "CDR",
                             f"{r['calling_number']}→{r['called_number']} at {_to_ist_str(dt_ist)}", r["id"])
                    )

    unique_contacts = sum(1 for _, cnt in contacts.items() if cnt == 1)
    repeat_contacts = sum(1 for _, cnt in contacts.items() if cnt > 1)
    return {
        "total_calls": len(cdrs),
        "top_contacts": [{"number": n, "count": c} for n, c in contacts.most_common(10)],
        "busiest_days": [{"date": d, "count": c} for d, c in days.most_common(10)],
        "unique_contacts": unique_contacts,
        "repeat_contacts": repeat_contacts,
        "first_last_by_day": first_last,
        "window_filter": f"{start_hour}:00–{end_hour}:00" if start_hour is not None else None,
        "window_calls": window_calls[:15],
    }


def get_case_timeline(conn: Any, case_id: int) -> list[dict[str, Any]]:
    """Unified chronological timeline across CDR, Bank, and IPDR with exact citations."""
    events: list[dict[str, Any]] = []
    with conn.cursor() as cur:
        cur.execute("SELECT crime_number FROM cases WHERE id = %s", (case_id,))
        c_row = cur.fetchone()
        crime_no = c_row["crime_number"] if c_row else ""

        cur.execute("SELECT * FROM cdr_records WHERE case_id = %s", (case_id,))
        for r in cur.fetchall():
            if not r["call_datetime"]:
                continue
            dt_ist = r["call_datetime"].astimezone(IST)
            events.append({
                "timestamp_iso": dt_ist.isoformat(),
                "display_time": dt_ist.strftime("%d %b %Y, %I:%M %p IST"),
                "event_type": "CDR",
                "title": f"Call: {r['calling_number']} → {r['called_number']} ({r['call_type']})",
                "detail": f"Duration {r['duration_seconds']}s · Tower: {r['tower_location'] or 'N/A'} · IMEI: {r['imei'] or 'N/A'}",
                "disputed": False,
                "citation": _cit(case_id, crime_no, r["file_id"], r["source_file"], r["source_ref"], "CDR",
                                 f"{r['calling_number']}→{r['called_number']} at {dt_ist.strftime('%I:%M %p IST')}", r["id"]),
            })

        # Detect disputed refs
        cur.execute(
            """
            SELECT upi_reference, COUNT(DISTINCT tx_datetime) AS dt_cnt
            FROM bank_transactions WHERE case_id = %s AND upi_reference IS NOT NULL
            GROUP BY upi_reference HAVING COUNT(DISTINCT tx_datetime) > 1
            """,
            (case_id,),
        )
        disputed_refs = {r["upi_reference"] for r in cur.fetchall()}

        cur.execute("SELECT * FROM bank_transactions WHERE case_id = %s", (case_id,))
        for r in cur.fetchall():
            if not r["tx_datetime"]:
                continue
            dt_ist = r["tx_datetime"].astimezone(IST)
            amt = float(r["debit"]) if r["debit"] > 0 else float(r["credit"])
            drcr = "Debit" if r["debit"] > 0 else "Credit"
            ref = r["upi_reference"] or ""
            events.append({
                "timestamp_iso": dt_ist.isoformat(),
                "display_time": dt_ist.strftime("%d %b %Y, %I:%M %p IST"),
                "event_type": "BANK",
                "title": f"{drcr} ₹{amt:,.2f} ({r['mode']} · {ref or 'N/A'})",
                "detail": f"{r['bank_name']} · {r['narration']}",
                "disputed": ref in disputed_refs,
                "citation": _cit(case_id, crime_no, r["file_id"], r["source_file"], r["source_ref"], "BANK",
                                 f"{r['bank_name']} {drcr} ₹{amt:,.2f} {ref} at {dt_ist.strftime('%I:%M %p IST')}", r["id"]),
            })

        cur.execute("SELECT * FROM ipdr_records WHERE case_id = %s", (case_id,))
        for r in cur.fetchall():
            if not r["session_start"]:
                continue
            dt_ist = r["session_start"].astimezone(IST)
            events.append({
                "timestamp_iso": dt_ist.isoformat(),
                "display_time": dt_ist.strftime("%d %b %Y, %I:%M %p IST"),
                "event_type": "IPDR",
                "title": f"IP Session: {r['source_ip']} → {r['destination_ip']}:{r['destination_port']}",
                "detail": f"Public/NAT: {r['public_ip'] or 'N/A'} · Data: {r['data_volume_bytes']:,} bytes",
                "disputed": False,
                "citation": _cit(case_id, crime_no, r["file_id"], r["source_file"], r["source_ref"], "IPDR",
                                 f"{r['source_ip']}→{r['destination_ip']} ({r['public_ip']})", r["id"]),
            })

    events.sort(key=lambda e: e["timestamp_iso"])
    return events


def build_what_next_guidance(conn: Any, case_id: int) -> list[dict[str, Any]]:
    """FR-9.1, FR-9.2: Suggest grounded investigative steps with triggering finding & source record."""
    findings = get_case_findings(conn, case_id)
    freq = get_frequency_ranking(conn, case_id)
    steps: list[dict[str, Any]] = []

    for f in findings:
        if f["status"] == "DISPUTED":
            steps.append({
                "step": f"Resolve timestamp conflict for {f['title']} by requesting NPCI settlement logs and core-banking UTC/IST logs.",
                "triggering_finding": f["title"],
                "citations": f["citations"],
                "priority": "HIGH",
            })
        elif f["status"] == "MISSING":
            for item in f["needed_info"]:
                steps.append({
                    "step": item,
                    "triggering_finding": f["title"],
                    "citations": f["citations"],
                    "priority": "HIGH",
                })
        elif f["category"] == "FINANCIAL":
            steps.append({
                "step": f"Trace counterparty KYC & beneficiary bank statement for: {f['title']}.",
                "triggering_finding": f["title"],
                "citations": f["citations"][:2],
                "priority": "MEDIUM",
            })

    if freq["top_contacts"]:
        top = freq["top_contacts"][0]
        steps.append({
            "step": f"Verify CAF & request upstream CDR for top recurring contact {top['number']} ({top['count']} call(s)).",
            "triggering_finding": f"Top contact frequency rank #1: {top['number']}",
            "citations": [],
            "priority": "MEDIUM",
        })

    if not steps:
        steps.append({
            "step": "Assign and parse evidence files (CDR, IPDR, CAF, Bank Statement) before generating investigative leads.",
            "triggering_finding": "No parsed evidence records yet",
            "citations": [],
            "priority": "INFO",
        })
    return steps


def build_structured_case_summary(conn: Any, case_id: int) -> dict[str, Any]:
    """FR-9.3: Structured summary of all evidence gathered so far."""
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM cases WHERE id = %s", (case_id,))
        case_row = cur.fetchone()
        cur.execute("SELECT COUNT(*) AS n FROM evidence_files WHERE case_id = %s", (case_id,))
        total_files = cur.fetchone()["n"]
        cur.execute("SELECT COUNT(*) AS n FROM evidence_files WHERE case_id = %s AND status IN ('PARSED','PARTIAL')", (case_id,))
        parsed_files = cur.fetchone()["n"]
        cur.execute("SELECT COUNT(*) AS n FROM rejected_rows WHERE case_id = %s", (case_id,))
        rejected = cur.fetchone()["n"]
        counts = {}
        for tbl in ("cdr_records", "ipdr_records", "caf_records", "bank_transactions", "generic_documents"):
            cur.execute(f"SELECT COUNT(*) AS n FROM {tbl} WHERE case_id = %s", (case_id,))
            counts[tbl] = cur.fetchone()["n"]
        cur.execute("SELECT * FROM cross_case_links WHERE case_a_id = %s OR case_b_id = %s", (case_id, case_id))
        links = cur.fetchall()
    findings = get_case_findings(conn, case_id)
    return {
        "case": dict(case_row) if case_row else None,
        "evidence_files_total": total_files,
        "evidence_files_parsed": parsed_files,
        "rejected_rows": rejected,
        "record_counts": counts,
        "disputed_findings_count": sum(1 for f in findings if f["status"] == "DISPUTED"),
        "findings": findings,
        "cross_case_links_count": len(links),
        "next_steps": build_what_next_guidance(conn, case_id),
    }
