# CaseLens — Clean-Machine Offline Setup & Operations Guide

## 1. Offline Architecture (Zero External Calls)
- **Desktop Shell:** `pywebview` native window (falls back cleanly to default local browser)
- **Backend API:** FastAPI bound strictly to `127.0.0.1:8765`
- **Database:** Embedded local **PostgreSQL** via `pgserver` stored in `local_data/postgres/` (no separate PostgreSQL service install required; optional external local `DATABASE_URL` also supported)
- **Local AI Model:** Ollama bound to `127.0.0.1:11434` serving `qwen2.5:3b`
- **Output Isolation:** Generated documents saved strictly under `local_data/outputs/<CRIME_NO>/` and excluded from all evidence scans (FR-12.6).

## 2. Clean-Machine Installation
1. **Prerequisites (install once offline using bundled installers):**
   - Python **3.12+**
   - Node.js **20+** *(only needed if rebuilding the UI; pre-built `frontend/dist` is already included)*
   - Ollama for Windows (local binary) + pre-pulled `qwen2.5:3b` blob
2. **Install Python dependencies (from offline wheel cache or setup phase):**
   ```powershell
   python -m pip install fastapi uvicorn pydantic bcrypt psycopg[binary] sqlalchemy openpyxl xlrd pypdf pdfplumber pymupdf python-docx reportlab pillow pytesseract pywebview httpx pytest pandas pgserver
   ```
3. **Verify frontend build (already built at `frontend/dist`):**
   ```powershell
   cd frontend
   npm install
   npm run build
   ```
4. **Launch CaseLens Desktop (completely offline — networking can be disabled):**
   Double-click **`desktop\Start_CaseLens.bat`** or run:
   ```powershell
   python desktop\launch_caselens.py
   ```

## 3. Demo Credentials (Synthetic Seeded Accounts)
| Role | Username | Password | Permissions |
|---|---|---|---|
| **Investigating Officer (IO)** | `io_officer` | `CaseLens@IO2026` | Cases, scan/parse evidence, timeline, chat, documents |
| **Administrator** | `admin_user` | `CaseLens@Admin2026` | Users, append-only audit log view/export, model registry, anonymizer (**blocked** from chat/parse/docs per FR-1.3) |

## 4. Demo Data
Synthetic fixtures are automatically generated into `demo_data/`:
- `demo_data/case_alpha_signature/` — `SYN-2026-001` (CDR w/ metadata rows & rejected rows, Bank Export #1 at 10:04 AM, IPDR, CAF PDF, `notes_receipt.png`, `unsupported_dump.bin`)
- `demo_data/staging_bank_export_2/bank_export_2_icici.csv` — Conflicting Bank Export #2 at **10:01 AM** for the signature demo
- `demo_data/case_beta_linked/` — `SYN-2026-002` (linked phone, IMEI, public IP for FR-2.4)

## 5. Offline Installer & Clean-Machine Verification Status
- **Pinned lockfile:** `offline_bundle/requirements.lock.txt` (22 exact installed versions).
- **Hardened offline installer:** `offline_bundle/install_offline.bat` (exits non-zero on missing lockfile, empty wheelhouse, missing Python, failed `pip install`, or missing `frontend/dist/index.html`; verified exit code `1` when wheelhouse is empty).
- **Wheelhouse & Clean Windows VM Status (HONEST):**
  - `offline_bundle/wheels/` is **not yet populated** (`pip download` stalled during dependency resolution on `pywebview`/`proxy_tools`). To populate a full wheelhouse on a connected build machine before air-gapped transfer, run `python -m pip download -r offline_bundle\requirements.lock.txt -d offline_bundle\wheels`.
  - **Clean blank Windows VM install with networking disabled:** **UNVERIFIED** (no separate clean Windows VM available in this session).

## 6. Updating the Local Model (Administrator)
1. Copy the new openly licensed model into local Ollama offline (`ollama create <name> -f Modelfile` or import blob).
2. Compute its SHA-256 hash: `Get-FileHash <blob> -Algorithm SHA256`.
3. Sign in as `admin_user` → **Model Manager** → register name, version, license, SHA-256, min hardware, and set active (all future chats & documents log the new version per FR-15.9).
