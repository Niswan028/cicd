# CaseLens — 3-Minute Judge Demo Script ("Challenge the Finding")

> **Note:** Disable Wi-Fi / networking before starting to prove 100% offline operation (FR-14.3).

### Step 1 — Sign In & Backend RBAC (20s)
1. Launch `desktop\Start_CaseLens.bat` (starts local PostgreSQL + `127.0.0.1:8765` API + desktop window).
2. Point out the **Offline · Local PostgreSQL** badge and **EN / தமிழ்** toggle.
3. Sign in as **`io_officer` / `CaseLens@IO2026`**. *(Mention: `admin_user` is strictly blocked with HTTP 403 from chat, parsing, and document generation.)*

### Step 2 — Evidence Intake, Hashing & Rejected Rows (35s)
1. Open **Evidence** for **`SYN-2026-001`** (Synthetic UPI Fraud).
2. Click **Scan Folder**. Show the inventory table **before parsing**:
   - `cdr_airtel_alpha.csv` → detected **CDR** (SHA-256 computed on raw bytes!)
   - `caf_subscriber_alpha.pdf` → detected **CAF**
   - `notes_receipt.png` → **NEEDS_OCR**
   - `unsupported_dump.bin` → **UNSUPPORTED** (skipped without interrupting batch!)
3. Click **Parse Selected**. Point out **Rejected Rows** surfaced transparently with exact physical row numbers and reasons — never silently dropped.

### Step 3 — Ask & Click Citations (30s)
1. Open **Chat** and ask:
   > `Was the payment recorded after the call?`
2. Show the answer: Payment **10:04 AM** recorded **after** Call **10:02 AM** (2.0 min gap).
3. **Click both citations** (`cdr_airtel_alpha.csv · Row 5` and `bank_export_1_hdfc.csv · Row 3`) → right-side **Evidence Inspector** opens the exact row, SHA-256 hash, and raw file context.
4. Expand **Agent Activity** to show read-only tool trace (`get_findings_and_conflicts`).

### Step 4 — Signature Demo: Challenge the Finding (45s)
1. Open **Overview** and click **`Import 2nd Bank Export (10:01 AM)`**.
2. CaseLens copies `bank_export_2_icici.csv`, hashes it, parses it, and **recalculates in real time**.
3. The finding flips to amber **`DISPUTED`** — showing **Sequence A** (Call 10:02 → Payment 10:04), **Sequence B** (Payment 10:01 → Call 10:02), and the exact info needed (NPCI settlement timestamp, UTC/IST server log, MSC clock offset).
4. Click **`What changed?`** to compare **v1 (`INDICATOR`)** vs **v2 (`DISPUTED`)** with the new source row.
5. Click **`Edit Timestamp Fixture`**, change `10:01:00` → `10:04:00`, click **Save & Recalculate** to prove live fixture recalculation! (Set back to `10:01:00` afterwards.)

### Step 5 — Tamil & Mixed-Language + Legal Advisory & Abstention (25s)
1. Switch back to **Chat** and click:
   - **`தமிழ் (பணம்/அழைப்பு)`** → `அழைப்புக்குப் பிறகு பணம் அனுப்பப்பட்டதா?`
   - **`Tanglish`** → `Indha case-la payment call-ku apporam nadandhucha? What changed?`
   - **`Abstain test`** → `What was the suspect flight ticket number?` (clean refusal, zero fabrication!)
   - **`Legal provisions (asked)`** → advisory only, marked **Legal Cell Review Required**!

### Step 6 — Versioned Report vs Email Draft & Audit Trail (25s)
1. Open **Documents**, fill missing mandatory fields, generate **Standard Investigation Report v1** (contains source filenames, SHA-256 hashes, and exact disclaimer). Regenerate → **v2** created without overwriting v1!
2. Generate **Official Notice Email Draft** → plain-text `.txt`, omits file names/hashes/disclaimer (FR-4.3), never sent!
3. Sign out → sign in as **`admin_user` / `CaseLens@Admin2026`** → show **Append-Only Audit Log** CSV export & **Anonymize Export** (redacts names, phones, IMEI, IP).
