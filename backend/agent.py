"""
Bounded Local Agentic AI Orchestrator (Deliverable 3; FR-7, FR-8.6, FR-9, FR-10, FR-11, FR-12.1, FR-15).

Key guarantees enforced in APPLICATION CODE (outside the LLM):
1. Small allowlist of typed, read-only case tools (Pydantic-validated parameters).
2. Local Ollama (127.0.0.1:11434) proposes the next tool check; app validates allowlist,
   parameter types, active case_id scope, and FR-10.1 legal-only-when-asked gate.
3. Up to 2 bounded hops so the model chooses its next check based on the result it receives.
4. ALL timestamp comparisons, counts, and factual claims come from verified SQL/Python tool outputs.
5. Every returned citation is verified against PostgreSQL at the exact source_file + source_ref
   (and evidence_version_id when versioned).
6. Clearly labeled deterministic fallback whenever Ollama is off, unavailable, or proposes an invalid tool call.
7. Supports English, Tamil (தமிழ்), and mixed Tamil-English (Tanglish).
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError

from backend.analysis import (
    build_structured_case_summary,
    build_what_next_guidance,
    get_case_findings,
    get_finding_what_changed,
    get_frequency_ranking,
    get_suspect_profile,
)
from backend import config as app_config
from backend.config import CHAT_SUMMARY_THRESHOLD_MESSAGES, DEFAULT_MODEL_NAME, OLLAMA_HOST
from backend.legal_corpus import is_legal_request, match_legal_provisions

ALLOWED_TOOL_NAMES = (
    "get_findings_and_conflicts",
    "get_what_changed",
    "get_suspect_profile",
    "get_frequency_ranking",
    "get_cross_case_links",
    "get_what_next",
    "get_case_summary",
    "get_legal_references",
)


class EmptyArgs(BaseModel):
    pass


class ProfileArgs(BaseModel):
    phone_or_query: str = Field(min_length=4, max_length=40)


class FrequencyArgs(BaseModel):
    start_hour: int | None = Field(default=None, ge=0, le=23)
    end_hour: int | None = Field(default=None, ge=0, le=23)


class LegalArgs(BaseModel):
    topic: str = Field(default="", max_length=120)


class ToolProposal(BaseModel):
    action: Literal[
        "get_findings_and_conflicts",
        "get_what_changed",
        "get_suspect_profile",
        "get_frequency_ranking",
        "get_cross_case_links",
        "get_what_next",
        "get_case_summary",
        "get_legal_references",
        "FINAL",
    ]
    args: dict[str, Any] = Field(default_factory=dict)
    why: str = Field(default="", max_length=240)


TOOL_ARG_SCHEMAS: dict[str, type[BaseModel]] = {
    "get_findings_and_conflicts": EmptyArgs,
    "get_what_changed": EmptyArgs,
    "get_suspect_profile": ProfileArgs,
    "get_frequency_ranking": FrequencyArgs,
    "get_cross_case_links": EmptyArgs,
    "get_what_next": EmptyArgs,
    "get_case_summary": EmptyArgs,
    "get_legal_references": LegalArgs,
}

TOOL_SELECTOR_SYSTEM = """You are the bounded read-only tool selector for CaseLens (offline cybercrime investigation).
Choose ONE next read-only tool from the allowlist based on the officer's question and prior tool results.
Return STRICT JSON ONLY:
{"action": "<tool_name or FINAL>", "args": {}, "why": "<short reason>"}

Allowlist (copy exact tool name and exact args shape):
- get_findings_and_conflicts (args: {}) -> Use for ANY question about call vs payment timing, "after/before the call", Tamil "அழைப்புக்குப் பிறகு பணம்" or "அழைப்புக்குப் பிறகுதான் பணம் செலுத்தப்பட்டதா", Tanglish "payment call-ku apporam", UPI/transaction conflicts, agree vs different events, timestamps.
- get_what_changed (args: {}) -> Use ONLY when asked "what changed", diff, or earlier finding version.
- get_suspect_profile (args: {"phone_or_query": "<10-digit phone or IMEI>"}) -> Profile for a specific phone/IMEI/name.
- get_frequency_ranking (args: {"start_hour": null, "end_hour": null}) -> Use ONLY for top contacts, busiest days, night calls, call spikes. start_hour/end_hour must be integer 0-23 or null (NEVER strings).
- get_cross_case_links (args: {}) -> Shared phone/IMEI/account/IP across other cases.
- get_what_next (args: {}) -> Suggested next investigative steps / gaps.
- get_case_summary (args: {}) -> Overall case record counts & summary.
- get_legal_references (args: {"topic": "brief topic"}) -> ONLY if officer explicitly asks for legal sections/laws.
- FINAL (args: {}) -> Stop when the needed tool has already returned its result.

Output JSON only. Never invent tool names. Never include case_id."""


def detect_language(text: str) -> str:
    has_tamil_script = bool(re.search(r"[\u0B80-\u0BFF]", text))
    has_latin = bool(re.search(r"[A-Za-z]{2,}", text))
    tanglish_markers = (
        "enna", "evlo", "eppo", "epadi", "sollu", "irukka", "panna", "anuppu",
        "vachirukka", "vandhucha", "nadandhucha", "apporam", "indha", "case-la", "kudu", "kaattu",
    )
    is_tanglish = any(w in text.lower() for w in tanglish_markers)
    if has_tamil_script and has_latin:
        return "mixed"
    if has_tamil_script:
        return "ta"
    if is_tanglish:
        return "mixed"
    return "en"


def get_active_model_info(conn: Any) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute("SELECT model_name, version, license, sha256_hash FROM model_registry WHERE is_active = TRUE ORDER BY id DESC LIMIT 1")
        row = cur.fetchone()
    if row:
        return dict(row)
    return {
        "model_name": DEFAULT_MODEL_NAME,
        "version": f"{DEFAULT_MODEL_NAME}@local",
        "license": "Qwen Research License Agreement (Sep 19, 2024)",
        "sha256_hash": "unknown",
    }


def check_ollama_available(model_name: str = DEFAULT_MODEL_NAME) -> tuple[bool, list[str]]:
    try:
        r = httpx.get(f"{OLLAMA_HOST}/api/tags", timeout=2.0)
        if r.status_code == 200:
            models = [m.get("name", "") for m in r.json().get("models", [])]
            return any(model_name in m or m.startswith(model_name.split(":")[0]) for m in models), models
    except Exception:
        pass
    return False, []


def _extract_doc_request(query: str) -> str | None:
    q = query.lower()
    if any(k in q for k in ("generate notice", "draft notice", "notice to", "generate letter", "generate report", "email draft", "draft email", "நோட்டீஸ்", "கடிதம்", "அறிக்கை", "மின்னஞ்சல்")):
        if any(k in q for k in ("email", "மின்னஞ்சல்")):
            return "EMAIL"
        if any(k in q for k in ("report", "அறிக்கை")):
            return "REPORT"
        return "LETTER"
    return None


def _is_unanswerable_query(conn: Any, case_id: int, query: str) -> bool:
    q = query.lower()
    markers = (
        "flight", "hotel", "passport", "crypto wallet", "bitcoin", "cctv", "whatsapp message",
        "instagram", "facebook", "weather", "stock", "cricket", "visa", "airline", "flight ticket",
        "பாஸ்போர்ட்", "விமானம்", "ஹோட்டல்", "சிசிடிவி", "வாட்ஸ்அப் செய்தி", "பறவை", "டிக்கெட்",
    )
    if any(m in q for m in markers):
        with conn.cursor() as cur:
            token = query.split()[0] if query.split() else ""
            cur.execute("SELECT COUNT(*) AS n FROM generic_documents WHERE case_id = %s AND content_text ILIKE %s",
                        (case_id, f"%{token}%"))
            if cur.fetchone()["n"] == 0:
                return True
    return False


def _execute_validated_tool(
    conn: Any, case_id: int, query: str, action: str, raw_args: dict[str, Any],
    why: str, selection_mode: str, prompted_by: str,
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """Validate tool name, Pydantic args, case scope, and FR-10.1 legal gate before execution."""
    if action not in ALLOWED_TOOL_NAMES:
        raise ValueError(f"Disallowed tool '{action}' rejected by application allowlist.")
    if action == "get_legal_references" and not is_legal_request(query):
        raise ValueError("Blocked get_legal_references: officer did not explicitly ask for legal provisions (FR-10.1).")

    schema_cls = TOOL_ARG_SCHEMAS[action]
    validated_args = schema_cls(**raw_args)  # Strict Pydantic type validation

    cits: list[dict[str, Any]] = []
    ev_ver_ids: set[int] = set()
    is_legal = False

    if action == "get_findings_and_conflicts":
        findings = get_case_findings(conn, case_id)
        primary = next((f for f in findings if f.get("is_primary")), None)
        if primary:
            cits.extend(primary["citations"])
            preview = f"[PRIMARY/{primary['status']}/{primary.get('relationship_type','?')}] {primary['title']}"
        else:
            corr = [f for f in findings if f["category"] in ("CORRELATION", "FINANCIAL")]
            for f in corr[:2]:
                cits.extend(f["citations"])
            preview = "; ".join(f"[{f['status']}/{f.get('relationship_type','?')}] {f['title']}" for f in corr[:3]) or "No correlations yet"
        records_used = len(cits)

    elif action == "get_what_changed":
        changed = get_finding_what_changed(conn, case_id)
        for ch in changed:
            if ch.get("latest"):
                cits.extend(ch["latest"]["citations"])
        preview = "; ".join(f"{c['finding_key']} v{c['current_version']} ({c['current_status']})" for c in changed[:3]) or "No revised findings yet"
        records_used = len(changed)

    elif action == "get_suspect_profile":
        args = validated_args  # type: ignore[assignment]
        prof = get_suspect_profile(conn, case_id, args.phone_or_query)
        cits.extend(prof["sample_cdr_citations"] + [r["citation"] for r in prof["caf_records"]] + prof["sample_bank_citations"])
        preview = f"CDR={prof['cdr_count']}, CAF={len(prof['caf_records'])}, IPDR={prof['ipdr_count']}, Bank={prof['bank_links_count']}"
        records_used = prof["cdr_count"] + len(prof["caf_records"]) + prof["ipdr_count"] + prof["bank_links_count"]

    elif action == "get_frequency_ranking":
        args = validated_args  # type: ignore[assignment]
        freq = get_frequency_ranking(conn, case_id, args.start_hour, args.end_hour)
        cits.extend(freq["window_calls"])
        preview = f"Calls={freq['total_calls']}, unique={freq['unique_contacts']}, repeat={freq['repeat_contacts']}"
        records_used = freq["total_calls"]

    elif action == "get_cross_case_links":
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM cross_case_links WHERE case_a_id = %s OR case_b_id = %s", (case_id, case_id))
            links = cur.fetchall()
        for lnk in links:
            cits.extend([json.loads(lnk["case_a_citation_json"]), json.loads(lnk["case_b_citation_json"])])
        preview = "; ".join(f"{l['entity_type']}={l['entity_value']}" for l in links[:4]) or "No cross-case matches"
        records_used = len(links)

    elif action == "get_what_next":
        steps = build_what_next_guidance(conn, case_id)
        for s in steps:
            cits.extend(s["citations"])
        preview = f"{len(steps)} grounded step(s) identified"
        records_used = len(steps)

    elif action == "get_case_summary":
        summ = build_structured_case_summary(conn, case_id)
        for f in summ["findings"]:
            cits.extend(f["citations"][:3])
        preview = str(summ["record_counts"])
        records_used = sum(summ["record_counts"].values())

    else:  # get_legal_references
        is_legal = True
        findings = get_case_findings(conn, case_id)
        ctx_text = " ".join(f["title"] + " " + f["summary"] for f in findings)
        legal_hits = match_legal_provisions(conn, ctx_text, query)
        preview = ", ".join(l["section_code"] for l in legal_hits) or "No legal corpus match"
        records_used = len(legal_hits)

    for c in cits:
        if c.get("evidence_version_id"):
            ev_ver_ids.add(int(c["evidence_version_id"]))

    step = {
        "tool": action,
        "selection_mode": selection_mode,
        "validation_status": "ALLOWED_VALIDATED",
        "prompted_by_result": prompted_by,
        "reason": why,
        "args_validated": validated_args.model_dump(),
        "case_scope_enforced": case_id,
        "records_used": records_used,
        "evidence_version_ids": sorted(ev_ver_ids),
        "result_preview": preview,
    }
    return step, cits, is_legal


def _propose_tool_with_groq(query: str, prior_steps: list[dict[str, Any]]) -> tuple[ToolProposal | None, str | None]:
    """
    Hosted-mode bounded tool selector via Groq (server-side ONLY).
    HARD-BLOCKED in offline runtime mode even if GROQ_API_KEY is present!
    Sends minimal context only (question + compact tool previews; never secrets or raw dumps).
    """
    if app_config.RUNTIME_MODE != "hosted":
        return None, "groq-blocked-offline-mode"
    api_key = app_config.GROQ_API_KEY
    if not api_key:
        return None, "groq-key-missing"

    prior_txt = "\n".join(
        f"- Ran {s['tool']}({s['args_validated']}) -> {s['result_preview'][:120]}" for s in prior_steps
    ) or "None yet."
    user_prompt = f"Officer question: {query[:500]}\nPrior tool results:\n{prior_txt}\nChoose the next single tool (or FINAL)."
    request_options = {"max_completion_tokens": 140}
    if app_config.GROQ_MODEL.startswith("openai/gpt-oss-"):
        # In JSON mode, GPT-OSS requires a non-raw reasoning format.
        # The completion budget includes reasoning tokens as well as the JSON.
        request_options = {
            "reasoning_format": "hidden",
            "reasoning_effort": "low",
            "max_completion_tokens": 512,
        }
    try:
        r = httpx.post(
            app_config.GROQ_API_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": app_config.GROQ_MODEL,
                "messages": [
                    {"role": "system", "content": TOOL_SELECTOR_SYSTEM},
                    {"role": "user", "content": user_prompt},
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0.0,
                **request_options,
            },
            timeout=15.0,
        )
        if r.status_code == 429:
            return None, "groq-rate-limited"
        if r.status_code != 200:
            return None, f"groq-http-{r.status_code}"
        raw = r.json()["choices"][0]["message"]["content"].strip()
        data = json.loads(raw)
        proposal = ToolProposal(**data)
        return proposal, None
    except httpx.TimeoutException:
        return None, "groq-timeout"
    except (json.JSONDecodeError, ValidationError, KeyError, IndexError):
        return None, "groq-invalid-json"
    except Exception:
        return None, "groq-unreachable"


def _propose_tool_with_ollama(model_name: str, query: str, prior_steps: list[dict[str, Any]]) -> tuple[ToolProposal | None, str | None]:
    """Ask local Ollama to choose ONE next read-only tool from the allowlist (strict JSON)."""
    prior_txt = "\n".join(
        f"- Ran {s['tool']}({s['args_validated']}) -> {s['result_preview']}" for s in prior_steps
    ) or "None yet."
    user_prompt = f"Officer question: {query}\nPrior tool results:\n{prior_txt}\nChoose the next single tool (or FINAL)."
    try:
        r = httpx.post(
            f"{OLLAMA_HOST}/api/chat",
            json={
                "model": model_name,
                "messages": [
                    {"role": "system", "content": TOOL_SELECTOR_SYSTEM},
                    {"role": "user", "content": user_prompt},
                ],
                "format": "json",
                "stream": False,
                "keep_alive": "10m",
                "options": {"temperature": 0.0, "num_predict": 140},
            },
            timeout=45.0,
        )
        if r.status_code != 200:
            return None, f"Ollama HTTP {r.status_code}"
        raw = r.json().get("message", {}).get("content", "").strip()
        data = json.loads(raw)
        proposal = ToolProposal(**data)
        return proposal, None
    except (json.JSONDecodeError, ValidationError) as e:
        return None, f"Invalid tool JSON from model: {e}"
    except Exception as e:
        return None, f"Ollama unreachable: {e}"


def _deterministic_tool_plan(query: str, history: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any], str]]:
    """Bounded deterministic fallback router when Ollama is off, unavailable, or invalid."""
    q = query.lower()
    prev_user = [m["content"] for m in history[-4:] if m["role"] == "user"]
    full_q = " ".join(prev_user[-1:] + [query]).lower()

    plan: list[tuple[str, dict[str, Any], str]] = []
    if any(k in full_q for k in ("payment", "call", "after", "before", "10:02", "10:04", "10:01", "disput", "conflict", "upi", "transaction", "bank", "panam", "பணம்", "பணப்பரிவர்த்தனை", "அழைப்பு", "பிறகு", "பிறகுதான்", "செலுத்த", "முன்பு", "முரண்பாடு", "sequence", "timestamp")):
        plan.append(("get_findings_and_conflicts", {}, "Checked call and bank records for timing order and conflicts"))
    if any(k in q for k in ("what changed", "changed", "earlier version", "diff", "மாறியது", "முந்தைய")):
        plan.append(("get_what_changed", {}, "Compared previous and latest finding versions"))
    m_phone = re.search(r"\b[6-9]\d{9}\b", query) or (
        re.search(r"\b[6-9]\d{9}\b", " ".join(prev_user)) if any(k in q for k in ("same number", "that number", "அதே எண்")) else None
    )
    if m_phone:
        plan.append(("get_suspect_profile", {"phone_or_query": m_phone.group(0)}, f"Built record profile for {m_phone.group(0)}"))
    if any(k in full_q for k in ("top", "busiest", "night", "2 am", "4 am", "spike", "forward", "repeat", "unique", "rank", "frequency", "அதிகம்", "இரவு")):
        sh, eh = (0, 5) if ("night" in q or "இரவு" in q) else (None, None)
        plan.append(("get_frequency_ranking", {"start_hour": sh, "end_hour": eh}, "Calculated call frequency and time windows"))
    if any(k in q for k in ("other case", "cross", "linked", "common", "மற்ற வழக்கு", "இணைப்பு")):
        plan.append(("get_cross_case_links", {}, "Checked shared identifiers across linked cases"))
    if any(k in q for k in ("what next", "next step", "verify next", "should i verify", "guidance", "suggest", "அடுத்து", "சரிபார்க்க", "வழிகாட்டுதல்")):
        plan.append(("get_what_next", {}, "Identified records to verify next based on gaps and conflicts"))
    if any(k in q for k in ("summary", "summarize", "summarise", "all evidence", "overview", "சுருக்கம்", "அனைத்து")):
        plan.append(("get_case_summary", {}, "Deterministic check: structured case evidence summary"))
    if is_legal_request(query):
        plan.append(("get_legal_references", {"topic": query[:80]}, "Explicitly requested by officer (FR-10.1); local approved corpus"))
    if not plan:
        plan.append(("get_findings_and_conflicts", {}, "Default deterministic check: active case correlations & conflicts"))
    return plan


def _verify_citations_in_db(conn: Any, active_case_id: int, owner_user_id: int, citations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Verify every citation actually exists in PostgreSQL within authorized IO cases."""
    verified: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM cases WHERE owner_user_id = %s", (owner_user_id,))
        allowed_cases = {r["id"] for r in cur.fetchall()}

        for c in citations:
            cid = int(c.get("case_id") or active_case_id)
            if cid not in allowed_cases:
                continue
            sf = str(c.get("source_file") or "")
            sref = str(c.get("source_ref") or "")
            ev_vid = c.get("evidence_version_id")
            key = (cid, sf, sref, ev_vid)
            if key in seen:
                continue
            seen.add(key)

            tbl_map = {
                "CDR": "cdr_records",
                "IPDR": "ipdr_records",
                "CAF": "caf_records",
                "BANK": "bank_transactions",
                "OTHER": "generic_documents",
            }
            tbl = tbl_map.get(str(c.get("record_type") or "").upper())
            if not tbl:
                continue
            if ev_vid:
                cur.execute(
                    f"SELECT 1 FROM {tbl} WHERE case_id=%s AND source_file=%s AND source_ref=%s AND evidence_version_id=%s LIMIT 1",
                    (cid, sf, sref, ev_vid),
                )
            else:
                cur.execute(
                    f"SELECT 1 FROM {tbl} WHERE case_id=%s AND source_file=%s AND source_ref=%s LIMIT 1",
                    (cid, sf, sref),
                )
            if cur.fetchone():
                verified.append(c)
    return verified


def _build_verified_answer(
    conn: Any, case_id: int, query: str, lang: str,
    tool_trace: list[dict[str, Any]], abstained: bool, is_legal: bool, doc_req: str | None,
    selection_mode: str, fallback_reason: str | None,
) -> str:
    """Construct factual claims & timestamp comparisons STRICTLY from verified SQL/Python tool results."""
    if abstained:
        if lang == "ta":
            return "தற்போது சேமிக்கப்பட்டுள்ள வழக்கு ஆவணங்களில் இந்தக் கேள்விக்கான பதில் இல்லை. CaseLens தகவல்களை ஊகிக்கவோ புனையவோ செய்யாது (FR-7.4)."
        return "The stored records for this active case do not contain information to answer this question. CaseLens does not guess or fabricate records, names, numbers, or dates (FR-7.4)."

    if doc_req:
        label = {"REPORT": "Report", "LETTER": "Official Letter", "EMAIL": "Email Draft"}.get(doc_req, "Document")
        if lang == "ta":
            return f"{label} உருவாக்கும் கோரிக்கை பெறப்பட்டது. Documents பகுதியைத் திறந்து வார்ப்புருவை (template) தேர்ந்தெடுத்து, விடுபட்ட கட்டாய விவரங்களை பூர்த்தி செய்யவும். Reports-க்கு மட்டுமே source file SHA-256 & disclaimer சேர்க்கப்படும் (FR-4.3)."
        return f"I recognized your request to generate a **{label}**. Open **Documents** (or **Challenge Demo** for an updated report preview) to select a stored template and supply any missing mandatory fields (FR-12.2, FR-12.3). Emails remain drafts inside CaseLens and are never sent (FR-12.5)."

    findings = get_case_findings(conn, case_id)
    changed = get_finding_what_changed(conn, case_id)
    tools_used = {t["tool"] for t in tool_trace}

    mode_badge = (
        "Groq bounded tool selection (hosted)" if selection_mode == "groq-tool-select"
        else "Ollama bounded tool selection (local)" if selection_mode == "ollama-tool-select"
        else f"Deterministic fallback ({fallback_reason or 'model off'})"
    )
    if lang == "ta":
        parts = [f"ஆவணங்களின் அடிப்படையில் சரிபார்க்கப்பட்ட விவரம் (*{mode_badge}* · குற்றத் தீர்ப்பு அல்ல):"]
    elif lang == "mixed":
        parts = [f"Case records-la irundhu verified findings (*{mode_badge}* · IO review indicator mattum):"]
    else:
        parts = [f"**Verified findings from local case records** *({mode_badge} · Indicators for IO review, not conclusions of guilt)*:"]

    if "get_findings_and_conflicts" in tools_used or "get_what_changed" in tools_used:
        disputed = [f for f in findings if f["status"] == "DISPUTED"]
        diff_ev = [f for f in findings if f.get("relationship_type") == "DIFFERENT_EVENTS"]
        corr = [f for f in findings if f["category"] in ("CORRELATION", "FINANCIAL")]

        if disputed:
            for d in disputed:
                cit_s = " | ".join(f"[{c['source_file']} v{c.get('version_num') or 1} · {c['source_ref']}]" for c in d["citations"])
                if lang == "ta":
                    parts.append(f"\n⚠️ **முரண்பாடு (DISPUTED) — {d['title']}** *(v{d['current_version']})*\n{d['summary']}\nஆதாரங்கள்: {cit_s}")
                else:
                    parts.append(f"\n⚠️ **DISPUTED — {d['title']}** *(v{d['current_version']})*\n{d['summary']}\nCitations: {cit_s}")
                for s in d["sequences"]:
                    parts.append(f"- **{s['label']}:** {s.get('order', '')} — {s['detail']}")
                if d["needed_info"]:
                    parts.append("Needed to resolve:")
                    for n in d["needed_info"]:
                        parts.append(f"- {n}")
        elif diff_ev:
            for f in diff_ev:
                cit_s = " | ".join(f"[{c['source_file']} v{c.get('version_num') or 1} · {c['source_ref']}]" for c in f["citations"])
                parts.append(f"\nℹ️ **DIFFERENT EVENTS (Not a conflict) — {f['title']}**\n{f['summary']}\nCitations: {cit_s}")
        elif corr:
            # Always lead with the EXACT matched primary transaction (direction + amount + ref), never an unrelated credit!
            ordered_corr = sorted(corr, key=lambda x: (0 if x.get("is_primary") else 1, 0 if x.get("category") == "CORRELATION" else 1))
            for f in ordered_corr[:2]:
                cit_s = " | ".join(
                    f"[{c['source_file']} v{c.get('version_num') or 1} · {c['source_ref']}"
                    f"{' · ' + c['direction'] if c.get('direction') else ''}"
                    f"{' · ₹' + format(float(c['amount_inr']), ',.2f') if c.get('amount_inr') is not None else ''}]"
                    for c in f["citations"][:4]
                )
                tag = " [Matched Complaint Transaction]" if f.get("is_primary") else " [Other Correlated Record]"
                if lang == "ta":
                    parts.append(f"\n- **{f['title']}**{tag} — {f['summary']}\n  ஆதாரங்கள்: {cit_s}")
                else:
                    parts.append(f"\n- **[{f['status']}/{f.get('relationship_type','AGREES')}]{tag} {f['title']}**\n  {f['summary']}\n  Citations: {cit_s}")
        else:
            parts.append("\nNo call-to-payment correlations or conflicting records are currently parsed in this case.")

    if "get_what_changed" in tools_used and changed:
        parts.append("\n**What changed?**")
        for ch in changed:
            prev_s = ch["previous"]["status"] if ch["previous"] else "None"
            lat = ch["latest"]
            parts.append(f"- `{ch['finding_key']}` changed from **{prev_s}** → **{ch['current_status']}** (v{ch['current_version']}). Trigger: {lat['change_reason']} (New source: {lat['new_source_ref'] or 'N/A'}).")

    if "get_cross_case_links" in tools_used:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM cross_case_links WHERE case_a_id = %s OR case_b_id = %s", (case_id, case_id))
            links = cur.fetchall()
        if links:
            parts.append("\n**Linked cross-case matches (FR-2.4):**")
            for l in links:
                ca = json.loads(l["case_a_citation_json"])
                cb = json.loads(l["case_b_citation_json"])
                parts.append(
                    f"- **{l['entity_type']}: `{l['entity_value']}`** — "
                    f"Case `{ca['crime_number']}` [{ca['source_file']} · {ca['source_ref']}] ↔ "
                    f"Case `{cb['crime_number']}` [{cb['source_file']} · {cb['source_ref']}]"
                )
        else:
            parts.append("\nNo common entities found across other cases owned by this officer.")

    if "get_frequency_ranking" in tools_used:
        freq = get_frequency_ranking(conn, case_id)
        top = ", ".join(f"{t['number']} ({t['count']})" for t in freq["top_contacts"][:5]) or "None"
        parts.append(
            f"\n**Frequency & Ranking (SQL/Python):** Total calls: {freq['total_calls']} | "
            f"Unique contacts: {freq['unique_contacts']} | Repeat contacts: {freq['repeat_contacts']}\nTop contacts: {top}"
        )

    if "get_suspect_profile" in tools_used:
        m = re.search(r"\b[6-9]\d{9}\b", query)
        if m:
            prof = get_suspect_profile(conn, case_id, m.group(0))
            parts.append(
                f"\n**Suspect / Number Profile (`{prof['query']}`):** "
                f"CDR calls: {prof['cdr_count']} ({prof['total_duration_seconds']}s), "
                f"IMEIs: {', '.join(prof['unique_imeis']) or 'N/A'}, "
                f"CAF matches: {len(prof['caf_records'])}, IPDR sessions: {prof['ipdr_count']}, Bank links: {prof['bank_links_count']}."
            )

    if "get_what_next" in tools_used:
        steps = build_what_next_guidance(conn, case_id)
        parts.append("\n**Suggested Next Investigative Steps (FR-9.1, FR-9.2):**")
        for i, st in enumerate(steps[:6], start=1):
            parts.append(f"{i}. **[{st['priority']}]** {st['step']} *(Triggered by: {st['triggering_finding']})*")

    if "get_case_summary" in tools_used:
        summ = build_structured_case_summary(conn, case_id)
        rc = summ["record_counts"]
        parts.append(
            f"\n**Structured Case Summary (FR-9.3):** "
            f"Files parsed: {summ['evidence_files_parsed']}/{summ['evidence_files_total']} "
            f"(Rejected rows: {summ['rejected_rows']}) | "
            f"CDR: {rc['cdr_records']}, IPDR: {rc['ipdr_records']}, CAF: {rc['caf_records']}, "
            f"Bank: {rc['bank_transactions']} | Disputed findings: {summ['disputed_findings_count']} | "
            f"Cross-case links: {summ['cross_case_links_count']}."
        )

    if is_legal:
        ctx_text = " ".join(f["title"] + " " + f["summary"] for f in findings)
        legal_hits = match_legal_provisions(conn, ctx_text, query)
        parts.append("\n**⚖️ ADVISORY Legal Provisions — Subject to Legal Cell Verification (FR-10.2):**")
        for lh in legal_hits:
            parts.append(f"- **{lh['section_code']}** (*{lh['act_name']}*): {lh['title']} — {lh['summary']} *[Matched: {', '.join(lh['matched_keywords'])}]*")
        if not legal_hits:
            parts.append("- No specific sections matched from the local approved corpus for current case facts.")

    return "\n".join(parts)


def _maybe_compact_history(conn: Any, case_id: int) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT id, role, content FROM chat_messages WHERE case_id = %s ORDER BY id", (case_id,))
        msgs = cur.fetchall()
        if len(msgs) <= CHAT_SUMMARY_THRESHOLD_MESSAGES:
            return
        cur.execute("SELECT COALESCE(MAX(up_to_message_id), 0) AS last_id FROM chat_summaries WHERE case_id = %s", (case_id,))
        last_id = int(cur.fetchone()["last_id"])
        older = [m for m in msgs[:-6] if m["id"] > last_id]
        if not older:
            return
        summary_lines = [f"- {m['role']}: {m['content'][:120].replace(chr(10), ' ')}" for m in older[-10:]]
        summary_text = f"Summary of {len(older)} earlier turn(s) in this case:\n" + "\n".join(summary_lines)
        cur.execute(
            "INSERT INTO chat_summaries (case_id, up_to_message_id, summary_text) VALUES (%s,%s,%s)",
            (case_id, older[-1]["id"], summary_text),
        )


def handle_chat_turn(conn: Any, case_id: int, user: dict[str, Any], query: str, use_llm: bool = True) -> dict[str, Any]:
    """Execute one bounded, validated, cited, audited chat turn isolated to the active case."""
    lang = detect_language(query)
    model_info = get_active_model_info(conn)

    with conn.cursor() as cur:
        cur.execute("SELECT id, role, content FROM chat_messages WHERE case_id = %s ORDER BY id DESC LIMIT 12", (case_id,))
        history = list(reversed(cur.fetchall()))
        cur.execute(
            "INSERT INTO chat_messages (case_id, user_id, role, language, content) VALUES (%s,%s,'user',%s,%s) RETURNING id",
            (case_id, user["id"], lang, query),
        )

    doc_req = _extract_doc_request(query)
    abstained = False if doc_req else _is_unanswerable_query(conn, case_id, query)

    tool_trace: list[dict[str, Any]] = []
    raw_citations: list[dict[str, Any]] = []
    is_legal = False
    selection_mode = "deterministic-fallback"
    provider_used = "fallback"
    runtime_mode = app_config.RUNTIME_MODE
    fallback_reason: str | None = "model-off" if not use_llm else None

    if not abstained and not doc_req and use_llm:
        if runtime_mode == "hosted":
            # HOSTED mode: Groq server-side ONLY; NEVER call developer localhost Ollama!
            chosen_any = False
            ran_tools: set[str] = set()
            for hop in range(2):
                prompted_by = "Officer question" if hop == 0 else f"Result of {tool_trace[-1]['tool']}: {tool_trace[-1]['result_preview'][:90]}"
                proposal, err = _propose_tool_with_groq(query, tool_trace)
                if err or proposal is None:
                    if not chosen_any:
                        fallback_reason = err or "groq-invalid-proposal"
                    break
                if proposal.action == "FINAL" or proposal.action in ran_tools:
                    break
                try:
                    step, cits, leg = _execute_validated_tool(
                        conn, case_id, query, proposal.action, proposal.args,
                        proposal.why or "Selected by Groq within allowlist",
                        "groq-tool-select", prompted_by,
                    )
                    tool_trace.append(step)
                    raw_citations.extend(cits)
                    is_legal = is_legal or leg
                    ran_tools.add(proposal.action)
                    chosen_any = True
                    selection_mode = "groq-tool-select"
                    provider_used = "groq"
                    fallback_reason = None
                except (ValueError, ValidationError) as verr:
                    tool_trace.append({
                        "tool": proposal.action,
                        "selection_mode": "groq-tool-select",
                        "validation_status": f"REJECTED: {verr}",
                        "prompted_by_result": prompted_by,
                        "reason": proposal.why,
                        "args_validated": {},
                        "case_scope_enforced": case_id,
                        "records_used": 0,
                        "evidence_version_ids": [],
                        "result_preview": "Blocked by application validator",
                    })
                    if not chosen_any:
                        fallback_reason = "validation-rejected"
                    break
        else:
            # OFFLINE mode: Local Ollama ONLY; Groq is HARD-BLOCKED even if GROQ_API_KEY is set!
            ollama_ok, _ = check_ollama_available(model_info["model_name"])
            if not ollama_ok:
                fallback_reason = "ollama-offline"
            else:
                chosen_any = False
                ran_tools = set()
                for hop in range(2):
                    prompted_by = "Officer question" if hop == 0 else f"Result of {tool_trace[-1]['tool']}: {tool_trace[-1]['result_preview'][:90]}"
                    proposal, err = _propose_tool_with_ollama(model_info["model_name"], query, tool_trace)
                    if err or proposal is None:
                        if not chosen_any:
                            fallback_reason = err or "invalid-proposal"
                        break
                    if proposal.action == "FINAL" or proposal.action in ran_tools:
                        break
                    try:
                        step, cits, leg = _execute_validated_tool(
                            conn, case_id, query, proposal.action, proposal.args,
                            proposal.why or "Selected by local Ollama within allowlist",
                            "ollama-tool-select", prompted_by,
                        )
                        tool_trace.append(step)
                        raw_citations.extend(cits)
                        is_legal = is_legal or leg
                        ran_tools.add(proposal.action)
                        chosen_any = True
                        selection_mode = "ollama-tool-select"
                        provider_used = "ollama"
                        fallback_reason = None
                    except (ValueError, ValidationError) as verr:
                        tool_trace.append({
                            "tool": proposal.action,
                            "selection_mode": "ollama-tool-select",
                            "validation_status": f"REJECTED: {verr}",
                            "prompted_by_result": prompted_by,
                            "reason": proposal.why,
                            "args_validated": {},
                            "case_scope_enforced": case_id,
                            "records_used": 0,
                            "evidence_version_ids": [],
                            "result_preview": "Blocked by application validator",
                        })
                        if not chosen_any:
                            fallback_reason = "validation-rejected"
                        break

        if selection_mode in ("groq-tool-select", "ollama-tool-select"):
            if is_legal_request(query) and "get_legal_references" not in ran_tools:
                step, cits, leg = _execute_validated_tool(
                    conn, case_id, query, "get_legal_references", {"topic": query[:80]},
                    "App rule: officer explicitly asked for legal provisions (FR-10.1)",
                    "app-policy-supplement", "Explicit legal keyword in query",
                )
                tool_trace.append(step)
                raw_citations.extend(cits)
                is_legal = is_legal or leg
            if any(k in query.lower() for k in ("what changed", "மாறியது")) and "get_what_changed" not in ran_tools:
                step, cits, _ = _execute_validated_tool(
                    conn, case_id, query, "get_what_changed", {},
                    "App rule: officer asked for version diff ('What changed?')",
                    "app-policy-supplement", "Prior finding version history check",
                )
                tool_trace.append(step)
                raw_citations.extend(cits)

    if not abstained and not doc_req and selection_mode not in ("groq-tool-select", "ollama-tool-select"):
        plan = _deterministic_tool_plan(query, history)
        for idx, (act, args, why) in enumerate(plan):
            prompted_by = "Officer question (fallback router)" if idx == 0 else f"Paired check after {plan[idx-1][0]}"
            step, cits, leg = _execute_validated_tool(
                conn, case_id, query, act, args, why,
                "deterministic-fallback", prompted_by,
            )
            tool_trace.append(step)
            raw_citations.extend(cits)
            is_legal = is_legal or leg

    # Strict DB citation verification — strip anything unverified!
    verified_citations = [] if abstained else _verify_citations_in_db(conn, case_id, user["id"], raw_citations)

    final_answer = _build_verified_answer(
        conn, case_id, query, lang, tool_trace, abstained, is_legal, doc_req,
        selection_mode, fallback_reason,
    )
    if is_legal and "Legal Cell" not in final_answer:
        final_answer += "\n\n*ADVISORY — Subject to verification by the Legal Cell.*"

    model_tag = (
        f"{app_config.GROQ_MODEL} ({selection_mode})" if provider_used == "groq"
        else f"{model_info['version']} ({selection_mode})"
    )
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO chat_messages
                (case_id, user_id, role, language, content, citations_json, tool_trace_json,
                 model_version, abstained, is_legal_advisory)
            VALUES (%s,%s,'assistant',%s,%s,%s,%s,%s,%s,%s)
            RETURNING *
            """,
            (
                case_id,
                user["id"],
                lang,
                final_answer,
                json.dumps(verified_citations, ensure_ascii=False),
                json.dumps(tool_trace, ensure_ascii=False),
                model_tag,
                abstained,
                is_legal,
            ),
        )
        msg = dict(cur.fetchone())
        cur.execute("UPDATE cases SET updated_at = NOW(), last_activity_at = NOW() WHERE id = %s", (case_id,))

    _maybe_compact_history(conn, case_id)

    msg["citations"] = verified_citations
    msg["tool_trace"] = tool_trace
    msg["selection_mode"] = selection_mode
    msg["provider_used"] = provider_used
    msg["runtime_mode"] = runtime_mode
    msg["fallback_reason"] = fallback_reason
    return msg
