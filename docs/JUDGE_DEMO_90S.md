# CaseLens — 90-Second Single-Screen Judge Demo Script

> **Pre-flight:** Launch `desktop\Start_CaseLens.bat` (or confirm `http://127.0.0.1:8765`). Sign in as `io_officer` / `CaseLens@IO2026`. You land directly on **Challenge Demo** (`SYN-2026-001`, sized for **1280×720**).

| Time | Action on Single Screen | What the Judge Sees & Hears |
|---|---|---|
| **0:00 – 0:15** | Point to **Step 1: Current Finding** (`SYN-2026-001`). Click `cdr_airtel_alpha.csv · Row 5` and `bank_export_1_hdfc.csv · Row 3`. | *"Everything runs offline on local PostgreSQL + Ollama. Here, Bank Export #1 records ₹48,000 at **10:04 AM**, 2 minutes after the **10:02 AM** call. Clicking either citation opens the exact immutable row and SHA-256 hash beside it."* |
| **0:15 – 0:35** | Click **`Conflict (10:01 · TXN)`** in **Step 2**. | *"Now we import a second synthetic bank CSV through the **real intake path** — scanned, hashed, archived in the immutable vault as a new version, parsed, and recalculated. Notice the badge flips to **DISPUTED · CONFLICT**."* |
| **0:35 – 0:55** | Point to **Step 3: Side-by-Side Candidate Sequences** and **Step 4: What Changed?**. Click **`bank_export_2_icici.csv vN · Row 2`**. | *"Both candidate sequences appear side by side with **amount (₹48,000.00)**, **ref (`UPI987654321001`)**, **timestamp type (`TRANSACTION_TIME`)**, and clickable rows. Below, **What Changed?** shows `INDICATOR → DISPUTED` plus the exact resolution records needed (NPCI settlement timestamp, UTC/IST server log, MSC offset, Sec. 63 BSA cert)."* |
| **0:55 – 1:10** | Click **`Init vs Settle (10:01)`**, then **`Agree (10:04 · TXN)`**. | *"Watch how CaseLens separates **conflicts** from **different events** (`INITIATION_TIME` vs `SETTLEMENT_TIME` = NOT a conflict) and **agreements** — every import preserves prior versions & raw bytes in the vault."* |
| **1:10 – 1:25** | Point to **Step 5: Updated Report Draft Preview** and click **`Save Report vN`**. | *"Saving generates a **new versioned PDF + DOCX** with source SHA-256 hashes and exact disclaimer — earlier report versions are never overwritten."* |
| **1:25 – 1:30** | Click **`Reset Demo`** (isolated synthetic mode only). | *"One click resets the synthetic case cleanly for the next judge — demo controls are strictly blocked on real cases."* |

*(Keyboard shortcuts: `Tab` moves logically across presets, citations & actions; `Enter`/`Space` activates; `Esc` closes the Evidence Inspector.)*
