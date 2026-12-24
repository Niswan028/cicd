# CaseLens — Functional & Non-Functional Requirements Checklist (Verified)

Keyed by exact ID from **AI Investigation Chat & CoWork System — Functional Requirements (Pages 1–8)**.

**Status Legend:** `DONE` (implemented & verified) | `PARTIAL` (implemented, see exact caveat) | `OPTIONAL_LOCAL_DEP` (implemented; optional local binary absent on host)

---

## 1. Authentication & Access Control
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-1.1 | Login required before case data | Mandatory | **DONE** | `test_unauthenticated_blocked_and_roles` (HTTP 401); Sign-In screen |
| FR-1.2 | IO & Administrator roles | Mandatory | **DONE** | `io_officer` (IO), `admin_user` (ADMIN) seeded & verified |
| FR-1.3 | Backend RBAC; Admin blocked from chat/parse/docs | Mandatory | **DONE** | `test_unauthenticated_blocked_and_roles` (HTTP 403 on all IO routes) |
| FR-1.4 | Hashed passwords (bcrypt) & configurable inactivity lock (default 30 min) | Mandatory | **DONE** | `$2b$` bcrypt hash + `test_inactivity_lock_and_unlock` (HTTP 423 → unlock) |

## 2. Case Management
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-2.1 | Create any number of cases (crime no., date, station, district, desc) | Mandatory | **DONE** | `POST /api/cases` + New Case modal |
| FR-2.2 | Exactly one manually assigned local folder per case | Mandatory | **DONE** | `POST /api/cases/{id}/assign-folder`; never auto-assigns |
| FR-2.3 | List cases with status & activity; reopen with full history | Mandatory | **DONE** | Case List rail + PostgreSQL persistence |
| FR-2.4 | Separate chat memory per case; cross-case links with citations from both cases | Mandatory | **DONE** | `test_intake_integrity_signature_demo_and_cross_case` (`SYN-2026-001` ↔ `SYN-2026-002`) |

## 3. Folder Scanning & File Intake
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-3.1 | Identify CSV, XLSX/XLS, native PDF, scanned PDF, image, text, unsupported | Mandatory | **DONE** | `backend/integrity.py` + `test_intake_integrity_signature_demo_and_cross_case` |
| FR-3.2 | Inventory table awaiting IO confirmation | Mandatory | **DONE** | `evidence_1440x900.png` verified |
| FR-3.3 | Never auto-parse; allow subset selection | Mandatory | **DONE** | Checkbox subset selection + `POST /api/cases/{id}/parse` |
| FR-3.4 | Detect CDR/IPDR/CAF/Bank/Other & allow IO override | Mandatory | **DONE** | Record-type dropdown + `PATCH .../record-type` |
| FR-3.5 | Skip unsupported/unreadable files with reason without halting batch | Mandatory | **DONE** | `unsupported_dump.bin` skipped cleanly during batch parse |

## 4. Evidence Integrity
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-4.1 | SHA-256 of raw bytes before processing with name, size, timestamp | Mandatory | **DONE** | `integrity.py::compute_sha256_readonly` verified in E2E test |
| FR-4.2 | Never modify/rename/re-encode/delete originals; read-only access | Mandatory | **DONE** | Hash before & after parse identical (`test_intake_integrity...`) |
| FR-4.3 | Reports include case no., source filenames + SHA-256, user, timestamp, exact disclaimer. Letters/emails omit filenames, hashes & disclaimer | Mandatory | **DONE** | `test_documents_fr43_metadata_and_versioning` (PDF text checked via PyMuPDF) |
| FR-4.4 | Hash, log & version outputs without overwriting earlier exports | Mandatory | **DONE** | v1 & v2 both preserved on disk & hashed |

## 5. Record Parsing
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-5.1 | Parse CDR CSV/XLSX/XLS incl. metadata lines above header | Mandatory | **DONE** | `cdr_airtel_alpha.csv` (3 metadata lines) + `test_xlsx_cdr_parsing` |
| FR-5.2 | Parse IPDR (src/dst IP, ports, session start/end, volume, public/NAT) | Mandatory | **DONE** | `ipdr_session_alpha.csv` parsed & indexed |
| FR-5.3 | Parse CAF CSV/XLSX/text-layer PDF subscriber fields | Mandatory | **DONE** | `caf_subscriber_alpha.pdf` parsed with full fields |
| FR-5.4 | Parse Bank statements CSV/XLSX/PDF across bank layouts | Mandatory | **DONE** | HDFC & ICICI formats parsed & correlated |
| FR-5.5 | Retain source file & physical row/page link on every parsed row | Mandatory | **DONE** | `overview_inspector_1440x900.png` raw line highlight verified |
| FR-5.6 | Import summary + rejected rows surfaced with reasons | Mandatory | **DONE** | 3 rejected rows surfaced in `evidence_1440x900.png` |

## 6. OCR for Scanned Documents (Optional)
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-6.1 | Detect PDFs/images lacking text layer → `NEEDS_OCR` | Optional | **DONE** | `notes_receipt.png` marked `NEEDS_OCR` |
| FR-6.2 | Page-by-page local OCR with confidence score | Optional | **OPTIONAL_LOCAL_DEP** | Implemented in `backend/ocr.py`; Tesseract binary not installed on host |
| FR-6.3 | Separate extract labelled `"processed extract (OCR)"` | Optional | **OPTIONAL_LOCAL_DEP** | Implemented in `backend/ocr.py` |
| FR-6.4 | Flag low-confidence fields below threshold | Optional | **OPTIONAL_LOCAL_DEP** | Implemented in `backend/ocr.py` |
| FR-6.5 | Chat notes OCR source + confidence score | Optional | **OPTIONAL_LOCAL_DEP** | Metadata stored in `generic_documents.is_ocr / ocr_confidence` |

## 7. Chat Interface
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-7.1 | Free-form natural language chat window | Mandatory | **DONE** | `chat_1440x900.png` verified |
| FR-7.2 | Tamil, English, mixed-language questions & mirrored replies | Mandatory | **DONE** | `scripts/eval_model.py` (EN/TA/Tanglish 100% PASS) |
| FR-7.3 | Grounded strictly in active case + FR-2.4 links with citations | Mandatory | **DONE** | Clickable citations verified in UI & E2E tests |
| FR-7.4 | Clear abstention when data absent (no guessing) | Mandatory | **DONE** | `abstained=True` on EN & TA absent queries (`citations=[]`) |
| FR-7.5 | Follow-up context support | Mandatory | **DONE** | Recent active-case turn context passed to tool router & LLM |

## 8. Analysis & Correlation
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-8.1 | Suspect/number profile (CDR/IPDR/CAF/Bank) | Mandatory | **DONE** | `analysis.py::get_suspect_profile` + `/api/cases/{id}/profile` |
| FR-8.2 | Frequency & ranking (top contacts, busiest days, window, unique/repeat) | Mandatory | **DONE** | `analysis.py::get_frequency_ranking` + `/api/cases/{id}/frequency` |
| FR-8.3 | Call ↔ bank correlation (configurable window) & IP cross-match | Mandatory | **DONE** | Signature demo + `recompute_cross_case_links` |
| FR-8.4 | Call forwarding, night-time activity, activity spikes | Mandatory | **DONE** | Verified in `SYN-2026-001` findings |
| FR-8.5 | Rapid credit-then-debit & round-amount transfers | Mandatory | **DONE** | Verified in `overview_inspector_1440x900.png` |
| FR-8.6 | Indicators for IO review (not guilt conclusions) with citations | Mandatory | **DONE** | Enforced in UI, findings & system prompt |

## 9. Investigation Guidance
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-9.1 | "What next?" grounded in gaps/leads | Mandatory | **DONE** | `eval_model.py` prompt 8 PASS |
| FR-9.2 | Triggering finding + record cited for each step | Mandatory | **DONE** | `analysis.py::build_what_next_guidance` |
| FR-9.3 | Structured case summary on request | Mandatory | **DONE** | `analysis.py::build_structured_case_summary` |

## 10. Legal Guidance
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-10.1 | Legal provisions ONLY when explicitly asked | Mandatory | **DONE** | Verified unprompted chat omits legal; explicit query triggers corpus |
| FR-10.2 | Marked advisory / Legal Cell review + tied to case facts | Mandatory | **DONE** | `chat_1440x900.png` verified |

## 11. Memory & Persistence
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-11.1 | Chat stored per case in PostgreSQL & restored on reopen | Mandatory | **DONE** | Verified across reload & tests |
| FR-11.2 | Auto-summary when exceeding context threshold | Mandatory | **DONE** | `agent.py::_maybe_compact_history` |
| FR-11.3 | Never carry chat memory across cases | Mandatory | **DONE** | `beta_chat["messages"] == []` verified in E2E test |

## 12. Document Generation
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-12.1 | Request documents via chat in Tamil or English | Mandatory | **DONE** | `agent.py::_extract_doc_request` |
| FR-12.2 | Officer-supplied templates stored & reused | Mandatory | **DONE** | `POST /api/templates` + 4 seeded templates |
| FR-12.3 | Ask for missing mandatory fields before generating; no unfilled placeholders | Mandatory | **DONE** | HTTP 422 `missing_fields` + UI field form |
| FR-12.4 | Reports/letters in PDF & DOCX; email drafts in TXT | Mandatory | **DONE** | `test_documents_fr43_metadata_and_versioning` |
| FR-12.5 | Drafts only — never sends emails | Mandatory | **DONE** | Zero SMTP code exists |
| FR-12.6 | Separate system-managed output dir excluded from all scans | Mandatory | **DONE** | Rescan test verified generated reports excluded |

## 13. Audit Trail
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-13.1 | Log login, access, scan, parse, OCR, query, doc gen, export w/ host/time/ref | Mandatory | **DONE** | `audit_log` rows verified in CSV export |
| FR-13.2 | Append-only; no role can edit/delete | Mandatory | **DONE** | PostgreSQL `BEFORE UPDATE OR DELETE` trigger tested (`pytest.raises`) |
| FR-13.3 | Admin can view & export audit log | Mandatory | **DONE** | `GET /api/admin/audit-log/export?fmt=csv` verified |

## 14. Local Deployment & Offline Operation
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-14.1 | Desktop app w/ local PostgreSQL, no separate server required | Mandatory | **DONE** | `pgserver` embedded PostgreSQL verified |
| FR-14.2 | Local model; zero external API calls | Mandatory | **DONE** | `127.0.0.1` loopback binding enforced in `config.py` |
| FR-14.3 | Full offline functionality | Mandatory | **PARTIAL / UNVERIFIED ON CLEAN VM** | Loopback-only (`127.0.0.1`) & 3x rehearsal verified locally; clean blank Windows VM with physically disabled NIC & populated wheelhouse is **UNVERIFIED** |

## 15. Local AI Model
| ID | Requirement | Priority | Status | Verification Evidence |
|---|---|---|---|---|
| FR-15.1 | Model selected & run locally via Ollama | Mandatory | **DONE** | `qwen2.5:3b` online at `127.0.0.1:11434` (seen in UI header) |
| FR-15.2 | Document base model, version, license, prompts, rules, tools | Mandatory | **DONE** | `docs/MODEL_CARD.md` |
| FR-15.3 | Tamil, English, mixed tasks | Mandatory | **DONE** | `scripts/eval_model.py` + Ollama integration |
| FR-15.4 | Grounded, cited, abstaining; SQL/code for calculations | Mandatory | **DONE** | Verified in `agent.py` + `eval_model.py` |
| FR-15.5 | Rules built into config/prompts/checks/tests (not UI alone) | Mandatory | **DONE** | Verified in pytest |
| FR-15.6 | No auto-training; Admin anonymizer before any export | Mandatory | **DONE** | `test_audit_log_append_only_and_admin_anonymizer` |
| FR-15.7 | Synthetic/authorized eval data | Mandatory | **DONE** | All demo data labelled SYNTHETIC |
| FR-15.8 | Self-contained offline package | Mandatory | **DONE** | `desktop/launch_caselens.py` + `Start_CaseLens.bat` |
| FR-15.9 | Model name, version, SHA-256 logged on every chat & doc | Mandatory | **DONE** | `model_registry` + `audit_log.model_version` |
| FR-15.10 | Written model documentation | Mandatory | **DONE** | `docs/MODEL_CARD.md` |
| FR-15.11 | Held-out eval (accuracy, EN/TA/mixed, abstention, fabrication) | Mandatory | **DONE** | `docs/EVALUATION_REPORT.md` (8/8 deterministic pipeline) |
| FR-15.12 | Sized for workstation w/ min hardware spec | Mandatory | **DONE** | `qwen2.5:3b` (1.9 GB) documented in `MODEL_CARD.md` |

## 16. Non-Functional Requirements
| Category | Requirement | Status | Measured Result |
|---|---|---|---|
| Performance | Parse 100k-row CDR within minutes; queries in seconds | **DONE** | **11.20s** (8,925 rows/sec); SQL rank **92.4 ms** |
| Reliability | Single file failure doesn't halt batch; resumable jobs | **DONE** | `import_jobs` checkpoints + per-file try/except |
| Usability | Non-technical officers, plain EN & Tamil, 1280×720 & 1440×900 | **DONE** | 0 console errors; all screenshots visually inspected |
| Security | Loopback-only, no case data logged outside DB | **DONE** | `127.0.0.1` binding + `access_log=False` |
