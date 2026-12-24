"""Regression tests for exact transaction matching (amount + direction + ref + row order + ambiguity)."""
from __future__ import annotations

from backend.analysis import annotate_and_sort_findings


def _make_finding(fkey: str, direction: str, amount: float, ref: str, time_short: str, row_ref: str) -> dict:
    return {
        "id": 1,
        "finding_key": fkey,
        "category": "CORRELATION",
        "status": "INDICATOR",
        "title": f"Payment ({time_short}) — {ref}",
        "summary": "",
        "status_meta": {},
        "citations": [
            {
                "record_type": "CDR",
                "source_file": "cdr.csv",
                "source_ref": "Row 5",
                "timestamp_short": "10:02 AM",
            },
            {
                "record_type": "BANK",
                "source_file": "bank_export_1_hdfc.csv",
                "source_ref": row_ref,
                "direction": direction,
                "amount_inr": amount,
                "transaction_ref": ref,
                "timestamp_short": time_short,
            },
        ],
    }


def test_ignores_earlier_imps_credit_picks_exact_upi_debit() -> None:
    case_row = {
        "reported_amount_inr": 48000.0,
        "description": "Reported ₹48,000 UPI debit transfer after impersonation call.",
    }
    f_imps = _make_finding("CALL_BANK_UTR202612100001", "CREDIT", 50000.0, "UTR202612100001", "9:50 AM", "Row 2")
    f_upi = _make_finding("CALL_BANK_UPI987654321001", "DEBIT", 48000.0, "UPI987654321001", "10:04 AM", "Row 3")

    # Original order (credit first, debit second)
    out1 = annotate_and_sort_findings(case_row, [dict(f_imps), dict(f_upi)])
    assert out1[0]["finding_key"] == "CALL_BANK_UPI987654321001"
    assert out1[0]["is_primary"] is True
    assert out1[0]["match_status"] == "EXACT_MATCH"
    assert out1[1]["is_primary"] is False

    # Reversed CSV / query order (debit first, credit second) — result MUST be identical!
    out2 = annotate_and_sort_findings(case_row, [dict(f_upi), dict(f_imps)])
    assert out2[0]["finding_key"] == "CALL_BANK_UPI987654321001"
    assert out2[0]["is_primary"] is True
    assert out2[0]["match_status"] == "EXACT_MATCH"


def test_flags_ambiguity_when_two_debits_share_amount_different_refs() -> None:
    case_row = {
        "reported_amount_inr": 48000.0,
        "description": "Reported ₹48,000 UPI debit after call.",
    }
    f_a = _make_finding("CALL_BANK_UPI987654321001", "DEBIT", 48000.0, "UPI987654321001", "10:04 AM", "Row 3")
    f_b = _make_finding("CALL_BANK_UPI_OTHER_999", "DEBIT", 48000.0, "UPI_OTHER_999", "10:05 AM", "Row 4")
    out = annotate_and_sort_findings(case_row, [f_a, f_b])
    assert out[0]["match_status"] == "AMBIGUOUS"
    assert out[1]["match_status"] == "AMBIGUOUS"
    assert out[0]["status_meta"]["match_ambiguity"] is True
    assert "UPI_OTHER_999" in out[0]["status_meta"]["ambiguity_warning"]
    assert "UPI987654321001" in out[0]["status_meta"]["ambiguity_warning"]


def test_never_substitutes_same_amount_credit_for_debit_complaint() -> None:
    case_row = {
        "reported_amount_inr": 48000.0,
        "description": "Transferred ₹48,000 via UPI after call.",
    }
    f_credit = _make_finding("CALL_BANK_CR_48K", "CREDIT", 48000.0, "UTR_CR_48K", "9:55 AM", "Row 2")
    out = annotate_and_sort_findings(case_row, [f_credit])
    assert out[0]["is_primary"] is False
    assert out[0]["match_status"] == "UNMATCHED"
