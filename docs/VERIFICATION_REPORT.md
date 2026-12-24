# CaseLens — Final Verification Report

Project: **`C:\catalyst\caselens`** · Live loopback server: **`http://127.0.0.1:8765`**  
*(Prototype with synthetic data only — no official NCRP/1930 portal connection, no police seals, and no real victim identifiers.)*

## 1. Latest Upgrade Verification (`scripts/verify_final_upgrade.py`)
Executed directly against the running loopback server (`http://127.0.0.1:8765`), embedded PostgreSQL 16.2 (`pgserver`), and local Ollama (`qwen2.5:3b` on `127.0.0.1:11434`):

| Check | Result | Notes |
|---|---|---|
| `case_header_fields` | **PASS** | Channel `NCRP / 1930 (Synthetic Demo)`, masked `NCRP-2026-****-4821`, unit `Cybercrime Unit — Chennai (Synthetic Demo)`, blank CSR rendered as *Not recorded*. |
| `baseline_activity_awaited` | **PASS** | Case Activity timeline populated from real events; `Bank Export B` shown as `AWAITED` until imported. |
| `conflicting_records` | **PASS** | Importing `10:01 AM` vs `10:04 AM` (`TRANSACTION_TIME`) splits the Incident Timeline and sets `new_source_ref` to `bank_export_2_icici.csv`. |
| `repeated_import_no_change` | **PASS** | Re-importing identical `10:01 AM` CSV returns `finding_changed: false` (`"No change to finding."`). |
| `different_event_types` | **PASS** | `INITIATION_TIME` vs `SETTLEMENT` classified as `DIFFERENT_EVENTS` rather than a false dispute. |
| `agreeing_records` | **PASS** | Matching `10:04 AM` export classified as `AGREES`. |
| `archived_citation_and_missing_tz` | **PASS** | Earlier `bank_export_1_hdfc.csv` citation reopens with matching immutable SHA-256 hash; missing timezone explicitly flagged (`Not specified`). |
| `tamil_chat` | **PASS** | Exact Tamil prompt (`அழைப்புக்குப் பிறகுதான் பணம் செலுத்தப்பட்டதா? எந்தப் பதிவைச் சரிபார்க்க வேண்டும்?`) ran via `ollama-tool-select`, `fallback_reason=None`, **8** source citations. |
| `one_page_draft_note` | **PASS** | Exported **1-page DRAFT `Case Review Note` PDF (`v3`)** (+ DOCX) with source versions, dispute summary, and disclaimer. |
| **UI Console Errors (`1280×720`)** | **0 errors** | Screenshot: [final_baseline_1280x720.png](file:///C:/catalyst/caselens/docs/qa_screenshots/final_baseline_1280x720.png) |
| **UI Console Errors (`1440×900`)** | **0 errors** | Screenshot: [final_disputed_1440x900.png](file:///C:/catalyst/caselens/docs/qa_screenshots/final_disputed_1440x900.png) |

## 2. Frontend Build & Identifier Masking
- **Frontend build (`npm run build`):** `tsc && vite build` passed cleanly (**0 errors**, `dist/assets/index-BzCQhlHl.js`, 4.84s).
- **Default ID masking:** Masked account numbers, phone numbers, IMEI/IMSI, UPI references, **and inline `UPI`/`UTR`/long digit sequences inside narration and raw row previews** by default in [EvidenceInspector.tsx](file:///C:/catalyst/caselens/frontend/src/components/EvidenceInspector.tsx) with an explicit `Reveal IDs` toggle.
- **Judge-facing case list:** Strictly `['SYN-2026-001', 'SYN-2026-002']` (post-verification state reset cleanly to baseline).

## 3. Prior Milestone Evidence (Retained)
- **Pytest suite:** `tests/test_versioning_and_tools.py` + `tests/test_caselens_e2e.py` → **9/9 passed** (16.18s).
- **3-trial 90-second rehearsal (`scripts/rehearse_90s.py`):** **3/3 PASS** (8.31s–9.92s, `ollama-tool-select`, `fallback=None`, [rehearsal_3x_results.json](file:///C:/catalyst/caselens/docs/rehearsal_3x_results.json)).
- **Model vs Fallback eval (`scripts/eval_model_vs_fallback.py`):** Fallback **7/7** (0.07s); Model-ON `qwen2.5:3b` GPU **7/7** (16.67s, 0 fallbacks).
- **Performance benchmark (`scripts/perf_bench.py`):** 100k-row CDR parsed in **11.20s** (8,925 rows/s); top-10 SQL rank **92.4 ms**.

## 4. Honest Limitations & Unverified Items
- **Standalone offline wheelhouse:** `offline_bundle/requirements.lock.txt` (22 pinned packages) and hardened `offline_bundle/install_offline.bat` (verified exit code `1` on empty wheelhouse) are present, but **`offline_bundle/wheels/` is currently unpopulated** (`0` files).
- **Clean blank Windows VM install (networking disabled):** **UNVERIFIED** (no fresh VM available in this session).
- **Physical NIC/Wi-Fi disconnect test:** **UNVERIFIED** on this session (all tests ran strictly against loopback `127.0.0.1:8765` and `127.0.0.1:11434` with zero external calls).
- **Optional OCR (`FR-6.2`–`6.5`):** Local Tesseract binary is absent (`FR-6.1` `NEEDS_OCR` flagging works).
- **Model redistribution license:** Active `qwen2.5:3b` is under the **Qwen Research License Agreement (Sep 19, 2024) — non-commercial research/evaluation only**. (`qwen2.5-coder:7b` on disk is **Apache License 2.0**.)
