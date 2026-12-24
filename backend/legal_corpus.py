"""
Locally approved legal reference corpus (FR-10.1, FR-10.2).
Advisory ONLY — invoked ONLY when the Investigating Officer explicitly asks for legal guidance.
Every suggestion is marked for Legal Cell review and tied to cited case facts.
"""

from __future__ import annotations

import json
from typing import Any

APPROVED_LEGAL_CORPUS: list[dict[str, Any]] = [
    {
        "act_name": "Bharatiya Nyaya Sanhita, 2023 (BNS) / IPC",
        "section_code": "Sec. 318(4) BNS (prev. Sec. 420 IPC)",
        "title": "Cheating and dishonestly inducing delivery of property",
        "summary": "Applicable where deception induces a victim to transfer money/UPI funds or valuable property.",
        "keywords": ["upi", "fraud", "transfer", "payment", "deception", "cheating", "money", "account", "bank"],
        "approved_source": "Local Approved Reference Corpus v1.0 (Gazette of India / BNS 2023)",
    },
    {
        "act_name": "Bharatiya Nyaya Sanhita, 2023 (BNS) / IPC",
        "section_code": "Sec. 319(2) BNS (prev. Sec. 419 IPC)",
        "title": "Cheating by personation",
        "summary": "Relevant when an actor impersonates a bank official, relative, KYC agent, or legitimate entity over calls/messages.",
        "keywords": ["impersonat", "call", "kyc", "sim", "caf", "fake", "phone"],
        "approved_source": "Local Approved Reference Corpus v1.0 (BNS 2023)",
    },
    {
        "act_name": "Information Technology Act, 2000",
        "section_code": "Sec. 66D IT Act",
        "title": "Cheating by personation by using computer resource",
        "summary": "Covers cheating by personation using mobile phones, UPI apps, websites, or internet/IP resources.",
        "keywords": ["ipdr", "ip", "online", "upi", "cyber", "phone", "call", "computer", "session"],
        "approved_source": "Local Approved Reference Corpus v1.0 (IT Act 2000)",
    },
    {
        "act_name": "Information Technology Act, 2000",
        "section_code": "Sec. 66C IT Act",
        "title": "Identity theft",
        "summary": "Relevant where stolen credentials, SIM/KYC identity documents, or forged CAF details are used.",
        "keywords": ["identity", "caf", "sim", "aadhaar", "iccid", "imei", "stolen", "kyc"],
        "approved_source": "Local Approved Reference Corpus v1.0 (IT Act 2000)",
    },
    {
        "act_name": "Bharatiya Sakshya Adhiniyam, 2023 (BSA)",
        "section_code": "Sec. 63 BSA (prev. Sec. 65B IEA)",
        "title": "Admissibility of electronic records",
        "summary": "Electronic extracts (CDR, IPDR, bank CSV/PDFs) require hash verification and certificate from custodian for court admissibility.",
        "keywords": ["cdr", "ipdr", "bank", "hash", "sha", "certificate", "extract", "electronic", "evidence"],
        "approved_source": "Local Approved Reference Corpus v1.0 (BSA 2023)",
    },
    {
        "act_name": "Bharatiya Nagarik Suraksha Sanhita, 2023 (BNSS)",
        "section_code": "Sec. 94 BNSS (prev. Sec. 91 CrPC)",
        "title": "Summons to produce document or other thing",
        "summary": "Used by IO to issue formal notices to Telecom Service Providers (TSPs) or banks for CDR, IPDR, CAF, KYC, or timestamp logs.",
        "keywords": ["notice", "summons", "tsp", "airtel", "jio", "bank", "caf", "cdr", "ipdr", "records"],
        "approved_source": "Local Approved Reference Corpus v1.0 (BNSS 2023)",
    },
    {
        "act_name": "Prevention of Money Laundering Act, 2002 (PMLA)",
        "section_code": "Sec. 3 PMLA",
        "title": "Offence of money laundering (layering indicators)",
        "summary": "Relevant only where proceeds of scheduled offence show structured layering, mule accounts, or rapid credit-then-debit flows.",
        "keywords": ["rapid", "credit", "debit", "layering", "mule", "round", "amount", "launder"],
        "approved_source": "Local Approved Reference Corpus v1.0 (PMLA 2002)",
    },
    {
        "act_name": "TRAI Rules / Telecom Regulatory Framework",
        "section_code": "TCCCPR 2018 (Unsolicited Commercial Comm.)",
        "title": "Telecom spam/spoofing and SIM allocation checks",
        "summary": "Advisory reference when repeated bulk calls, forwarding, or suspicious SIM activations appear in CDR/CAF records.",
        "keywords": ["forwarding", "bulk", "spam", "sim", "operator", "circle", "spike", "night"],
        "approved_source": "Local Approved Reference Corpus v1.0 (TRAI TCCCPR 2018)",
    },
]


def seed_legal_corpus(conn: Any) -> None:
    with conn.cursor() as cur:
        for item in APPROVED_LEGAL_CORPUS:
            cur.execute(
                """
                INSERT INTO legal_corpus (act_name, section_code, title, summary, keywords_json, approved_source)
                VALUES (%s,%s,%s,%s,%s,%s)
                ON CONFLICT (act_name, section_code) DO NOTHING
                """,
                (
                    item["act_name"],
                    item["section_code"],
                    item["title"],
                    item["summary"],
                    json.dumps(item["keywords"]),
                    item["approved_source"],
                ),
            )


def is_legal_request(query: str) -> bool:
    """Strictly detect when the IO explicitly asks for legal guidance (FR-10.1)."""
    q = query.lower()
    triggers = [
        "legal", "section", "sections", "bns", "ipc", "it act", "pmla", "trai", "bsa", "bnss",
        "crpc", "65b", "66d", "66c", "420", "318", "offence", "act apply", "law", "applicable act",
        "சட்டம்", "பிரிவு", "பிரிவுகள்", "சட்டப்பிரிவு", "வழக்குப் பிரிவு", "legal cell",
    ]
    return any(t in q for t in triggers)


def match_legal_provisions(conn: Any, case_text_context: str, query: str) -> list[dict[str, Any]]:
    combined = (case_text_context + " " + query).lower()
    with conn.cursor() as cur:
        cur.execute("SELECT act_name, section_code, title, summary, keywords_json, approved_source FROM legal_corpus ORDER BY id")
        rows = cur.fetchall()
    scored = []
    for r in rows:
        kws = json.loads(r["keywords_json"])
        hits = [kw for kw in kws if kw in combined]
        if hits:
            scored.append(
                {
                    "act_name": r["act_name"],
                    "section_code": r["section_code"],
                    "title": r["title"],
                    "summary": r["summary"],
                    "matched_keywords": hits,
                    "approved_source": r["approved_source"],
                    "advisory_label": "ADVISORY — Subject to Legal Cell verification",
                }
            )
    scored.sort(key=lambda x: len(x["matched_keywords"]), reverse=True)
    return scored[:5]
