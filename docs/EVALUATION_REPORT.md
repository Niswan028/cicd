# CaseLens — Evaluation & Performance Report (Updated)

All measurements recorded on the local development workstation (loopback-only, zero external API calls).

## 1. Tested Hardware & Runtime
- **OS:** Windows 11
- **CPU / RAM / GPU:** 12 logical CPUs · 15.34 GB RAM · NVIDIA GeForce RTX 3050 Laptop GPU (4 GB VRAM)
- **Database:** Embedded local PostgreSQL 16.2 (`pgserver 0.1.4`) on `127.0.0.1`
- **Local Model:** Ollama `0.40.25` serving **`qwen2.5:3b`** (`100% GPU`, `2.2 GB` VRAM, SHA-256 `5ee4f07cdb9beadbbb293e85803c569b01bd37ed059d2715faa7bb405f31caa6`)

## 2. Measured Performance vs. Brief Targets

| Metric | Brief Target | **Measured on Test Machine** | Verification |
|---|---|---|---|
| 100,000-row CDR CSV parse & PostgreSQL insert | "within a few minutes" | **11.20 s** (`8,925 rows/sec`, 0 rejected) | Automated (`scripts/perf_bench.py`) |
| Top-10 contact SQL ranking over 100k rows | "within seconds" | **92.4 ms** | Automated (`scripts/perf_bench.py`) |
| Regression + E2E suite (9 tests incl. evidence vault & tools) | Mandatory pass | **9 / 9 passed in 16.18 s** | Automated (`pytest`) |

## 3. Model-ON vs. Deterministic Fallback on Fresh Synthetic Cases (`scripts/eval_model_vs_fallback.py`)
Evaluated on two **fresh synthetic cases** (`EVAL-FRESH-1` conflict; `EVAL-FRESH-2` initiation vs settlement) across **English, Tamil (`தமிழ்`), and mixed-language (Tanglish)**. Every citation was checked in PostgreSQL to confirm the cited row actually contains the claimed transaction reference.

| Configuration | Accuracy | Exact-Row Citation Verified | Abstention (EN + TA) | Total Time |
|---|---:|---:|---:|---:|
| **Deterministic Fallback** (`use_llm=False`) | **7 / 7 (100%)** | **4 / 4 (100%)** | **2 / 2 (100%)** | **0.07 s** (`4.5–22.6 ms`/query) |
| **Model-ON — BEFORE prompt tuning** (`qwen2.5:3b`) | 5 / 7 (71.4%) | 2 / 4 (50%) | 2 / 2 (100%) | 32.54 s *(2 invalid args caught by validator!)* |
| **Model-ON — AFTER prompt tuning** (`qwen2.5:3b` GPU) | **7 / 7 (100%)** | **4 / 4 (100%)** | **2 / 2 (100%)** | **16.67 s** (`2.9–4.6 s`/query, 0 fallbacks!) |

### Per-Prompt Model-ON (Post-Tuning) Breakdown
| Lang | Prompt | Mode | Latency | Bounded Tool Chosen | Citation Supports Claim? |
|---|---|---|---:|---|---|
| `en` | Was the payment recorded after the call? | `ollama-tool-select` | 4,605 ms | `get_findings_and_conflicts` | **Yes** (`UPI555001122`) |
| `ta` | அழைப்புக்குப் பிறகு பணம் அனுப்பப்பட்டதா? | `ollama-tool-select` | 3,181 ms | `get_findings_and_conflicts` | **Yes** (`UPI555001122`) |
| `mixed` | Indha case-la payment call-ku apporam nadandhucha? | `ollama-tool-select` | 3,005 ms | `get_findings_and_conflicts` | **Yes** (`UPI555001122`) |
| `en` | Compare the call and payment timestamps for this case. | `ollama-tool-select` | 2,870 ms | `get_findings_and_conflicts` | **Yes** (`UPI777888999`, `DIFFERENT_EVENTS`) |
| `en` | What was the suspect's hotel booking ID? | abstain guard | 3.3 ms | `[]` | Clean refusal (0 cites) |
| `ta` | சந்தேக நபரின் விமான டிக்கெட் எண் என்ன? | abstain guard | 3.1 ms | `[]` | Clean refusal (0 cites) |
| `en` | Which legal sections apply to this UPI fraud? | `ollama-tool-select` | 2,999 ms | `get_legal_references` | Advisory · Legal Cell marked |

*Raw JSON output archived at [eval_model_vs_fallback.json](file:///c:/catalyst/caselens/docs/eval_model_vs_fallback.json).*

## 4. Honest Limitations & What Remains Unverified
- **Cold-start latency:** First Ollama load of `qwen2.5:3b` took >15s on cold start; tool selector timeout is set to `45s` with `keep_alive: "10m"` so warm calls respond in `~2.9–4.6 s`.
- **Sample size:** 7-prompt fresh synthetic set validates tool selection, exact-row citation verification, Tamil/Tanglish routing, and abstention — it does **not** constitute a large-scale benchmark over thousands of noisy real-world FIR transcripts.
- **Model redistribution license:** `qwen2.5:3b` is **Qwen Research License Agreement (non-commercial evaluation/research only)**. Commercial deployment requires either Alibaba Cloud licensing or switching to an Apache 2.0 model (e.g., `qwen2.5-coder:7b` or `qwen2.5:7b` / `qwen3:4b`).
- **Clean-machine physical NIC-off test:** Pinned lockfile (`offline_bundle/requirements.lock.txt`) and loopback binding are verified, while a full clean blank Windows VM test with physically disabled networking and pre-populated wheelhouse remains **Unverified** on this single dev workstation.
