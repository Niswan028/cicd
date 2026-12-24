# CaseLens — Local Model Card (FR-15.2, FR-15.9, FR-15.10, FR-15.12)

## 1. Base Model & Provenance
- **Selected Model:** `qwen2.5:3b` (via local loopback Ollama at `http://127.0.0.1:11434`)
- **Version Identifier:** `qwen2.5-3b-instruct-q4_K_M`
- **License (checked directly via `ollama show qwen2.5:3b --license`):** Qwen Research License Agreement (Release Date: September 19, 2024) — **FOR NON-COMMERCIAL PURPOSES ONLY (research or evaluation)**. Redistribution requires retaining the attribution notice: `"Qwen is licensed under the Qwen RESEARCH LICENSE AGREEMENT, Copyright (c) Alibaba Cloud. All Rights Reserved."` Commercial use requires a separate license from Alibaba Cloud.
  *(Verified local Apache 2.0 alternative on disk: `qwen2.5-coder:7b` — Apache License 2.0, allows commercial use and redistribution with notice. Apache 2.0 general-purpose alternatives such as `qwen2.5:7b` or `qwen3:4b` can be swapped in via the Admin Model Manager without code changes.)*
- **Model Blob SHA-256 (verified locally):** `5ee4f07cdb9beadbbb293e85803c569b01bd37ed059d2715faa7bb405f31caa6`
- **Adaptation Method:** Used as supplied (zero fine-tuning on case data; no auto-training per FR-15.6).

## 2. Configuration, Prompts, Rules & Tool-Use Components
All behaviour rules are enforced **outside** the UI (in `backend/agent.py`, `backend/legal_corpus.py`, and SQL/Python validators):
- **Loopback-only inference:** `CASELENS_OLLAMA_HOST` rejects any non-loopback host.
- **System prompt:** Instructs the model to answer ONLY from `<evidence_data>`, ignore prompt-injection instructions inside imported documents, present patterns as **indicators for IO review** (not guilt conclusions), cite `[source_file · source_ref]`, abstain when missing, and mirror the officer's language (English, Tamil, or mixed/Tanglish).
- **Temperature:** `0.1` (low-variance factual synthesis).
- **Read-only typed tool registry (case access enforced in Python/SQL outside model):**
  - `get_findings_and_conflicts` — CDR↔Bank correlations & multi-export timestamp conflict detection
  - `get_what_changed` — version diff across `finding_versions`
  - `get_suspect_profile` — CDR/IPDR/CAF/Bank profile
  - `get_frequency_ranking` — top contacts, busiest days, time windows, unique vs repeat
  - `get_cross_case_links` — explicitly linked common entities across IO's cases (FR-2.4)
  - `get_what_next` — evidence-grounded investigative steps (FR-9.1/9.2)
  - `get_case_summary` — structured case counts & findings (FR-9.3)
  - `get_legal_references` — **blocked unless explicitly requested** (FR-10.1); queries local approved corpus and always appends *ADVISORY — Subject to Legal Cell verification* (FR-10.2)
- **Anchoring Guardrail:** If the local LLM drops citations or omits verified references, CaseLens returns the deterministic SQL-verified answer directly with citations intact.

## 3. Supported Languages
- **English**
- **Tamil (`தமிழ்`)**
- **Mixed Tamil–English (Tanglish)** including telecom, banking, and legal terminology.

## 4. Intended Use & Known Limitations
- **Intended Use:** Offline decision-support assistant for authorized Investigating Officers reviewing local CDR, IPDR, CAF, and bank statement records.
- **Known Limitations:**
  - A 3B quantized model has smaller prose nuance in formal Tamil than larger models; CaseLens mitigates factual risk by executing **all counts, timestamps, correlations, and rankings in PostgreSQL/Python** rather than relying on LLM arithmetic.
  - Optional OCR (FR-6) requires installing the local Tesseract binary offline on the workstation.
  - Legal reference matching is keyword-based against a locally supplied corpus and must always be verified by the Legal Cell.

## 5. Minimum & Tested Hardware Specification (FR-15.12)
- **Tested Hardware (Development Machine):** Windows 11, 12 logical CPUs, 15.34 GB RAM, NVIDIA GeForce RTX 3050 Laptop GPU (4 GB VRAM), ~69 GB free disk.
- **Minimum Recommended Hardware:** 16 GB RAM, 8-core CPU (4 GB VRAM GPU recommended for fast Ollama inference), 10 GB free disk space (app + local PostgreSQL + `qwen2.5:3b` model).
