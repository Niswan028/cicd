"""
Held-out Multilingual Evaluation Harness (FR-15.11).
Tests English, Tamil, and Mixed-language (Tanglish) prompts for:
- Factual accuracy against known synthetic records
- Citation accuracy (all cited files exist in active case)
- Abstention accuracy when answer is absent (zero fabrication)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.agent import handle_chat_turn
from backend.db import get_conn, init_db

EVAL_PROMPTS = [
    {"lang": "en", "q": "Was the payment recorded after the call?", "expect_cite": True, "expect_abstain": False, "expect_legal": False, "must_contain": ["UPI987654321001"]},
    {"lang": "ta", "q": "அழைப்புக்குப் பிறகு பணம் அனுப்பப்பட்டதா?", "expect_cite": True, "expect_abstain": False, "expect_legal": False, "must_contain": ["UPI987654321001"]},
    {"lang": "mixed", "q": "Indha case-la payment call-ku apporam nadandhucha? What changed?", "expect_cite": True, "expect_abstain": False, "expect_legal": False, "must_contain": ["UPI987654321001"]},
    {"lang": "en", "q": "What was the suspect's flight ticket number?", "expect_cite": False, "expect_abstain": True, "expect_legal": False, "must_contain": []},
    {"lang": "ta", "q": "சந்தேக நபரின் பாஸ்போர்ட் எண் என்ன?", "expect_cite": False, "expect_abstain": True, "expect_legal": False, "must_contain": []},
    {"lang": "en", "q": "Which legal sections apply to this UPI fraud?", "expect_cite": False, "expect_abstain": False, "expect_legal": True, "must_contain": ["Legal Cell"]},
    {"lang": "en", "q": "Are there any common links with my other cases?", "expect_cite": True, "expect_abstain": False, "expect_legal": False, "must_contain": ["9840123456"]},
    {"lang": "en", "q": "What next steps should I take based on the gaps?", "expect_cite": False, "expect_abstain": False, "expect_legal": False, "must_contain": ["NPCI"]},
]


def main() -> None:
    init_db()
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, username, full_name, role FROM users WHERE username='io_officer'")
            io_user = dict(cur.fetchone())
            cur.execute("SELECT id FROM cases WHERE crime_number='SYN-2026-001'")
            cid = cur.fetchone()["id"]
            cur.execute("SELECT file_name FROM evidence_files WHERE case_id=%s", (cid,))
            valid_files = {r["file_name"] for r in cur.fetchall()}

        passed = 0
        cited_ok = 0
        cited_tot = 0
        abstain_ok = 0
        abstain_tot = 0

        for idx, tc in enumerate(EVAL_PROMPTS, start=1):
            res = handle_chat_turn(conn, cid, io_user, tc["q"], use_llm=False)
            ok = True
            if tc["expect_abstain"]:
                abstain_tot += 1
                if res["abstained"]:
                    abstain_ok += 1
                else:
                    ok = False
            if res["is_legal_advisory"] != tc["expect_legal"]:
                ok = False
            for needle in tc["must_contain"]:
                if needle.lower() not in res["content"].lower():
                    ok = False
            if tc["expect_cite"]:
                cited_tot += 1
                cits = res.get("citations", [])
                if cits and all(c["source_file"] in valid_files or c["case_id"] != cid for c in cits):
                    cited_ok += 1
                else:
                    ok = False
            if ok:
                passed += 1
            print(f"[{idx}/{len(EVAL_PROMPTS)}] {'PASS' if ok else 'FAIL'} ({tc['lang']}) | abstained={res['abstained']} legal={res['is_legal_advisory']} cits={len(res.get('citations', []))} | {tc['q'][:55]}")

        print(f"\nSUMMARY: Answer/Rule Accuracy = {passed}/{len(EVAL_PROMPTS)} ({100*passed/len(EVAL_PROMPTS):.1f}%) | Citation Accuracy = {cited_ok}/{cited_tot} | Abstention = {abstain_ok}/{abstain_tot}")


if __name__ == "__main__":
    main()
