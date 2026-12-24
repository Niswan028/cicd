"""
Synthetic demo data generator & initial database seeder for CaseLens.
ALL DATA IS CLEARLY LABELLED SYNTHETIC (FR-15.7).

Signature Demo ("Challenge the Finding"):
- Case Alpha (SYN-2026-001): CDR call at 10:02 AM, Bank Export #1 UPI payment at 10:04 AM.
- Staging folder `staging_bank_export_2/bank_export_2_icici.csv`: Same UPI ref, timestamp 10:01 AM!
  Judge can import it (or edit its timestamp) and watch the finding flip to DISPUTED + "What changed?".
- Case Beta (SYN-2026-002): Linked synthetic case sharing phone, IMEI, and public IP (FR-2.4).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from backend.config import BOOTSTRAP_ADMIN_PASSWORD, DEFAULT_MODEL_NAME, DEMO_DATA_DIR, DEMO_MODE, OUTPUT_ROOT_DIR
from backend.documents import seed_default_templates
from backend.legal_corpus import seed_legal_corpus
from backend.security import hash_password


def _write_caf_pdf(path: Path, info: dict[str, str]) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(50, 790, "CUSTOMER ACQUISITION FORM (SYNTHETIC TEST FIXTURE)")
    c.setFont("Helvetica", 11)
    y = 755
    for k, v in info.items():
        c.drawString(50, y, f"{k}: {v}")
        y -= 24
    c.save()


def _write_scanned_note_png(path: Path) -> None:
    img = Image.new("RGB", (600, 220), color=(248, 250, 252))
    draw = ImageDraw.Draw(img)
    draw.rectangle([16, 16, 584, 204], outline=(100, 116, 139), width=2)
    draw.text((34, 42), "SYNTHETIC SCANNED RECEIPT (NO TEXT LAYER)", fill=(15, 23, 42))
    draw.text((34, 82), "Ref: UPI987654321001 | Rs. 48,000 | Branch: Chennai Anna Nagar", fill=(51, 65, 85))
    draw.text((34, 120), "Marked 'needs OCR' by CaseLens scanner (optional FR-6.1).", fill=(100, 116, 139))
    img.save(path)


def generate_synthetic_demo_files() -> dict[str, Path]:
    alpha = DEMO_DATA_DIR / "case_alpha_signature"
    staging = DEMO_DATA_DIR / "staging_bank_export_2"
    beta = DEMO_DATA_DIR / "case_beta_linked"
    gamma = DEMO_DATA_DIR / "case_gamma_practice"
    for d in (alpha, staging, beta, gamma):
        d.mkdir(parents=True, exist_ok=True)

    # Case Alpha Complaint Statement (Complainant's account — fictional synthetic fixture)
    (alpha / "complaint_statement_syn.txt").write_text(
        "COMPLAINT REFERENCE: COMP-TN-SYN-2026-0418 (FICTIONAL SYNTHETIC DEMO)\n"
        "LABEL: Complainant's account\n"
        "DATE: 2026-12-10\n"
        "REPORTED AMOUNT: INR 48,000.00\n\n"
        "ENGLISH:\n"
        "I received a call from someone claiming to be from my bank. I transferred ₹48,000 after the call.\n\n"
        "TAMIL:\n"
        "என் வங்கியில் இருந்து பேசுவதாகச் சொல்லி ஒருவர் அழைத்தார். அந்த அழைப்பிற்குப் பிறகு நான் ₹48,000 அனுப்பினேன்.\n",
        encoding="utf-8",
    )

    # Case Alpha CDR (includes 3 metadata lines above header per FR-5.1 + 1 bad row per FR-5.6!)
    (alpha / "cdr_airtel_alpha.csv").write_text(
        "OPERATOR: AIRTEL-TN (SYNTHETIC DEMO DATA)\n"
        "GENERATED FOR: CRIME NO SYN-2026-001\n"
        "TIMEZONE: IST (+05:30)\n"
        "Calling Number,Called Number,Date Time,Duration,Call Type,IMEI,IMSI,Cell ID,Tower Location\n"
        "9840123456,9176543210,2026-12-10 10:02:00,145,OUT,356938035643809,404450123456789,404-45-1021,Anna Nagar West Chennai\n"
        "9840123456,9444001122,2026-12-10 02:18:00,92,OUT,356938035643809,404450123456789,404-45-1021,Anna Nagar West Chennai\n"
        "9840123456,9444001122,2026-12-10 03:05:00,64,IN,356938035643809,404450123456789,404-45-1021,Anna Nagar West Chennai\n"
        "9840123456,9962003344,2026-12-10 03:41:00,38,CALL_FWD,356938035643809,404450123456789,404-45-1022,T Nagar Chennai\n"
        "9840123456,9176543210,2026-12-10 14:22:00,210,OUT,356938035643809,404450123456789,404-45-1021,Anna Nagar West Chennai\n"
        "9840123456,9176543210,2026-12-10 16:40:00,115,IN,356938035643809,404450123456789,404-45-1021,Anna Nagar West Chennai\n"
        "9840123456,9176543210,2026-12-10 19:15:00,88,OUT,356938035643809,404450123456789,404-45-1021,Anna Nagar West Chennai\n"
        "9840123456,9962003344,2026-12-10 21:05:00,52,OUT,356938035643809,404450123456789,404-45-1021,Anna Nagar West Chennai\n"
        "9840123456,9962003344,2026-12-11 09:30:00,45,OUT,356938035643809,404450123456789,404-45-1022,T Nagar Chennai\n"
        ",,BAD_DATE,10,OUT,356938035643809,404450123456789,404-45-1021,Corrupt Test Row\n"
        "9840123456,9444001122,2026-12-11 11:00:NOT_A_TIME,30,OUT,356938035643809,404450123456789,404-45-1021,Bad Timestamp Row\n",
        encoding="utf-8",
    )

    # Case Alpha Bank Export #1 — Payment recorded at 10:04 AM (AFTER 10:02 AM call!)
    (alpha / "bank_export_1_hdfc.csv").write_text(
        "Bank Name,Account Number,Account Holder,Txn DateTime,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
        "HDFC Bank,50100456789012,Arun Kumar (Synthetic),2026-12-10 09:50:00,IMPS CREDIT FROM UNKNOWN SENDER,0.00,50000.00,55000.00,IMPS,MulePoolAcct991,UTR202612100001\n"
        "HDFC Bank,50100456789012,Arun Kumar (Synthetic),2026-12-10 10:04:00,UPI TRANSFER TO VERIFY-ACCT REF UPI987654321001,48000.00,0.00,7000.00,UPI,KarthikTrading9988,UPI987654321001\n"
        "HDFC Bank,50100456789012,Arun Kumar (Synthetic),2026-12-10 18:30:00,ROUND TRANSFER NEFT,10000.00,0.00,15000.00,NEFT,CashOutNode44,UTR202612100009\n"
        "HDFC Bank,50100456789012,Arun Kumar (Synthetic),INVALID_DATE,CORRUPT BANK ROW TEST,0.00,0.00,15000.00,UPI,,BADREF\n",
        encoding="utf-8",
    )

    # Case Alpha IPDR (public IP 103.21.125.44 links to Case Beta!)
    (alpha / "ipdr_session_alpha.csv").write_text(
        "Subscriber Number,Source IP,Source Port,Destination IP,Destination Port,Session Start,Session End,Data Volume Bytes,Public IP,NAT Port,Protocol\n"
        "9840123456,10.14.22.8,51234,142.250.183.46,443,2026-12-10 10:00:00,2026-12-10 10:15:00,4520192,103.21.125.44,41022,TCP\n"
        "9840123456,10.14.22.8,51289,172.217.160.142,443,2026-12-10 02:15:00,2026-12-10 02:40:00,1830440,103.21.125.44,41118,TCP\n",
        encoding="utf-8",
    )

    # Case Alpha CAF (text-layer PDF per FR-5.3)
    _write_caf_pdf(
        alpha / "caf_subscriber_alpha.pdf",
        {
            "Mobile Number": "9840123456",
            "Subscriber Name": "Arun Kumar (Synthetic)",
            "Father/Spouse Name": "S. Kumar (Synthetic)",
            "DOB": "1994-05-14",
            "Address": "14 Second Avenue, Anna Nagar, Chennai 600040",
            "ID Type": "Aadhaar (Masked Synthetic)",
            "ID Number": "XXXX-XXXX-4821",
            "SIM/ICCID": "8991450000123456789",
            "IMEI at Activation": "356938035643809",
            "Activation Date": "2024-02-18",
            "Operator": "Airtel",
            "Circle": "Tamil Nadu",
        },
    )

    # Scanned image needing OCR (optional FR-6.1)
    _write_scanned_note_png(alpha / "notes_receipt.png")

    # Unsupported binary file to prove skip-without-halt (FR-3.5)
    (alpha / "unsupported_dump.bin").write_bytes(b"\x00\x01\x02CASELENS_UNSUPPORTED_TEST\xff")

    # STAGING: Bank Export #2 — SAME UPI reference UPI987654321001, timestamp 10:01 AM (CONFLICT!)
    (staging / "bank_export_2_icici.csv").write_text(
        "Bank Name,Account Number,Account Holder,Txn DateTime,Timestamp Type,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
        "ICICI Bank (Settlement Mirror),50100456789012,Arun Kumar (Synthetic),2026-12-10 10:01:00,TRANSACTION_TIME,UPI SETTLEMENT MIRROR REF UPI987654321001,48000.00,0.00,7000.00,UPI,KarthikTrading9988,UPI987654321001\n",
        encoding="utf-8",
    )

    # Case Beta (linked synthetic case sharing phone, IMEI, and public IP per FR-2.4!)
    (beta / "cdr_beta_linked.csv").write_text(
        "Calling Number,Called Number,Date Time,Duration,Call Type,IMEI,IMSI,Cell ID,Tower Location\n"
        "9840123456,9003112233,2026-12-12 11:20:00,98,OUT,356938035643809,404450123456789,404-45-2041,Tambaram Chennai\n",
        encoding="utf-8",
    )
    (beta / "ipdr_beta_linked.csv").write_text(
        "Subscriber Number,Source IP,Source Port,Destination IP,Destination Port,Session Start,Session End,Data Volume Bytes,Public IP,NAT Port,Protocol\n"
        "9840123456,10.14.99.2,52010,142.250.183.46,443,2026-12-12 11:22:00,2026-12-12 11:30:00,980000,103.21.125.44,44500,TCP\n",
        encoding="utf-8",
    )

    # Case Gamma (Independent Practice Case — ₹18,750 courier support impersonation)
    # Complaint, CDR, and Bank Statement load initially.
    # payment_app_receipt_pending.csv sits READY ("Records received · Awaiting review") for the officer to inspect & import!
    (gamma / "complaint_courier_syn.txt").write_text(
        "COMPLAINT REFERENCE: COMP-TN-SYN-2026-0719 (FICTIONAL PRACTICE CASE)\n"
        "LABEL: Complainant's account\n"
        "DATE: 2026-12-14\n"
        "REPORTED AMOUNT: INR 18,750.00\n\n"
        "TAMIL:\n"
        "கூரியர் ஆதரவு பிரிவிலிருந்து பேசுவதாக ஒருவர் அழைத்தார். அந்த அழைப்பிற்குப் பிறகு நான் ₹18,750 பணப்பரிவர்த்தனைக்கு ஒப்புதல் அளித்ததாக நினைவுகூர்கிறேன்.\n\n"
        "ENGLISH:\n"
        "Someone called claiming to be from courier support. I recall approving the ₹18,750 payment after the call.\n",
        encoding="utf-8",
    )
    (gamma / "cdr_courier_practice.csv").write_text(
        "OPERATOR: JIO-TN (SYNTHETIC PRACTICE DATA)\n"
        "TIMEZONE: IST (+05:30)\n"
        "Calling Number,Called Number,Date Time,Duration,Call Type,IMEI,IMSI,Cell ID,Tower Location\n"
        "9840998877,8870112233,2026-12-14 14:17:00 IST,118,OUT,359011223344556,405840112233445,405-84-3012,Adyar Chennai\n",
        encoding="utf-8",
    )
    (gamma / "bank_statement_posting.csv").write_text(
        "Bank Name,Account Number,Account Holder,Txn DateTime,Timezone,Timestamp Type,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
        "State Bank (Synthetic),30200998877665,Meera N (Synthetic),2026-12-14 14:19:08 IST,IST (+05:30),LEDGER_POSTING,UPI POSTING REF UPI774411229903 COURIER-PARCEL-HOLD,18750.00,0.00,41250.00,UPI,QuickParcelDesk77,UPI774411229903\n",
        encoding="utf-8",
    )
    (gamma / "payment_app_receipt_pending.csv").write_text(
        "Bank Name,Account Number,Account Holder,Txn DateTime,Timezone,Timestamp Type,Narration,Debit,Credit,Balance,Mode,Counterparty,UPI Reference\n"
        "PayApp Receipt (Synthetic),30200998877665,Meera N (Synthetic),2026-12-14 14:16:42 IST,IST (+05:30),INITIATION_TIME,UPI APP INITIATION REF UPI774411229903 COURIER-PARCEL-HOLD,18750.00,0.00,41250.00,UPI,QuickParcelDesk77,UPI774411229903\n",
        encoding="utf-8",
    )

    return {"alpha": alpha, "staging": staging, "beta": beta, "gamma": gamma}


def seed_database(conn: Any) -> dict[str, Any]:
    """Seed legal corpus, templates, model registry. Demo creds & synthetic cases ONLY in DEMO_MODE!"""
    seed_legal_corpus(conn)
    seed_default_templates(conn)

    if not DEMO_MODE:
        # Production mode: NEVER create hardcoded demo passwords or demo cases!
        if BOOTSTRAP_ADMIN_PASSWORD:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO users (username, full_name, role, password_hash, inactivity_lock_minutes)
                    VALUES ('admin', 'System Administrator', 'ADMIN', %s, 30)
                    ON CONFLICT (username) DO NOTHING
                    """,
                    (hash_password(BOOTSTRAP_ADMIN_PASSWORD),),
                )
        return {"demo_mode": False, "seeded_demo_credentials": False}

    paths = generate_synthetic_demo_files()

    # Demo-only accounts (FR-1.2, FR-1.4 bcrypt hashed) — confined to DEMO_MODE=true!
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO users (username, full_name, role, password_hash, inactivity_lock_minutes)
            VALUES (%s,%s,'IO',%s,30)
            ON CONFLICT (username) DO NOTHING
            """,
            ("io_officer", "Inspector K. Ramanathan (Demo IO)", hash_password("CaseLens@IO2026")),
        )
        cur.execute(
            """
            INSERT INTO users (username, full_name, role, password_hash, inactivity_lock_minutes)
            VALUES (%s,%s,'ADMIN',%s,30)
            ON CONFLICT (username) DO NOTHING
            """,
            ("admin_user", "System Administrator (Demo)", hash_password("CaseLens@Admin2026")),
        )
        cur.execute("SELECT id FROM users WHERE username = 'io_officer'")
        io_id = cur.fetchone()["id"]
        cur.execute("SELECT id FROM users WHERE username = 'admin_user'")
        admin_id = cur.fetchone()["id"]

        # Model registry (FR-15.2, FR-15.9)
        cur.execute(
            """
            INSERT INTO model_registry
                (model_name, version, license, sha256_hash, min_hardware, supported_languages, configuration_json, is_active, installed_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s,TRUE,%s)
            ON CONFLICT (model_name, version) DO NOTHING
            """,
            (
                DEFAULT_MODEL_NAME,
                "qwen2.5-3b-instruct-q4_K_M",
                "Qwen Research License Agreement (Sep 19, 2024)",
                "5ee4f07cdb9beadbbb293e85803c569b01bd37ed059d2715faa7bb405f31caa6",
                "16 GB RAM, 4 GB VRAM GPU (or 8-core CPU fallback), 4 GB free disk",
                "English, Tamil (தமிழ்), Mixed/Tanglish",
                json.dumps({"ollama_host": "http://127.0.0.1:11434", "temperature": 0.1, "tool_use": "read-only deterministic SQL registry"}),
                admin_id,
            ),
        )

        # Demo Case Alpha (Signature Demo) — folder linked manually by IO (pre-linked ONLY for demo convenience)
        alpha_out = OUTPUT_ROOT_DIR / "SYN-2026-001"
        alpha_out.mkdir(parents=True, exist_ok=True)
        cur.execute(
            """
            INSERT INTO cases (crime_number, title, incident_date, station, district, description,
                               status, evidence_folder, output_folder, owner_user_id, is_synthetic,
                               complaint_ref, reported_amount_inr, complaint_excerpt_en, complaint_excerpt_ta,
                               reporting_channel, ncrp_ack_masked, reported_at_display, csr_number)
            VALUES (%s,%s,%s,%s,%s,%s,'ACTIVE',%s,%s,%s,TRUE,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (crime_number) DO UPDATE
            SET title = EXCLUDED.title,
                station = EXCLUDED.station,
                complaint_ref = EXCLUDED.complaint_ref,
                reported_amount_inr = EXCLUDED.reported_amount_inr,
                complaint_excerpt_en = EXCLUDED.complaint_excerpt_en,
                complaint_excerpt_ta = EXCLUDED.complaint_excerpt_ta,
                reporting_channel = EXCLUDED.reporting_channel,
                ncrp_ack_masked = EXCLUDED.ncrp_ack_masked,
                reported_at_display = EXCLUDED.reported_at_display,
                csr_number = EXCLUDED.csr_number
            """,
            (
                "SYN-2026-001",
                "Bank-support impersonation complaint",
                "2026-12-10",
                "Cybercrime Unit — Chennai (Synthetic Demo)",
                "Chennai",
                "Fictional synthetic UPI fraud complaint for officer review: complainant reports a bank-support impersonation call and a ₹48,000 UPI debit.",
                str(paths["alpha"]),
                str(alpha_out),
                io_id,
                "COMP-TN-SYN-2026-0418",
                48000.00,
                "I received a call from someone claiming to be from my bank. I transferred ₹48,000 after the call.",
                "என் வங்கியில் இருந்து பேசுவதாகச் சொல்லி ஒருவர் அழைத்தார். அந்த அழைப்பிற்குப் பிறகு நான் ₹48,000 அனுப்பினேன்.",
                "NCRP / 1930 (Synthetic Demo)",
                "NCRP-2026-****-4821",
                "10 Dec 2026, 11:30 AM IST",
                "",  # Intentionally blank -> UI displays "Not recorded"
            ),
        )

        beta_out = OUTPUT_ROOT_DIR / "SYN-2026-002"
        beta_out.mkdir(parents=True, exist_ok=True)
        cur.execute(
            """
            INSERT INTO cases (crime_number, title, incident_date, station, district, description,
                               status, evidence_folder, output_folder, owner_user_id, is_synthetic)
            VALUES (%s,%s,%s,%s,%s,%s,'ACTIVE',%s,%s,%s,TRUE)
            ON CONFLICT (crime_number) DO NOTHING
            """,
            (
                "SYN-2026-002",
                "Synthetic Linked Complaint — Tambaram",
                "2026-12-12",
                "Cyber Crime Police Station (Demo)",
                "Chengalpattu",
                "SYNTHETIC LINKED CASE sharing phone 9840123456, IMEI 356938035643809, and public IP 103.21.125.44 with SYN-2026-001 (FR-2.4 cross-case demonstration).",
                str(paths["beta"]),
                str(beta_out),
                io_id,
            ),
        )

        gamma_out = OUTPUT_ROOT_DIR / "SYN-2026-003"
        gamma_out.mkdir(parents=True, exist_ok=True)
        cur.execute(
            """
            INSERT INTO cases (crime_number, title, incident_date, station, district, description,
                               status, evidence_folder, output_folder, owner_user_id, is_synthetic, is_practice,
                               complaint_ref, reported_amount_inr, complaint_excerpt_en, complaint_excerpt_ta,
                               reporting_channel, ncrp_ack_masked, reported_at_display, csr_number)
            VALUES (%s,%s,%s,%s,%s,%s,'ACTIVE',%s,%s,%s,TRUE,TRUE,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (crime_number) DO UPDATE
            SET title = EXCLUDED.title,
                station = EXCLUDED.station,
                is_practice = TRUE,
                complaint_ref = EXCLUDED.complaint_ref,
                reported_amount_inr = EXCLUDED.reported_amount_inr,
                complaint_excerpt_en = EXCLUDED.complaint_excerpt_en,
                complaint_excerpt_ta = EXCLUDED.complaint_excerpt_ta,
                reporting_channel = EXCLUDED.reporting_channel,
                ncrp_ack_masked = EXCLUDED.ncrp_ack_masked,
                reported_at_display = EXCLUDED.reported_at_display,
                csr_number = EXCLUDED.csr_number
            """,
            (
                "SYN-2026-003",
                "Courier support impersonation complaint (Practice)",
                "2026-12-14",
                "Cybercrime Unit — Adyar (Synthetic Practice)",
                "Chennai",
                "Fictional independent practice complaint involving a ₹18,750 UPI transfer after an alleged courier-support call.",
                str(paths["gamma"]),
                str(gamma_out),
                io_id,
                "COMP-TN-SYN-2026-0719",
                18750.00,
                "Someone called claiming to be from courier support. I recall approving the ₹18,750 payment after the call.",
                "கூரியர் ஆதரவு பிரிவிலிருந்து பேசுவதாக ஒருவர் அழைத்தார். அந்த அழைப்பிற்குப் பிறகு நான் ₹18,750 பணப்பரிவர்த்தனைக்கு ஒப்புதல் அளித்ததாக நினைவுகூர்கிறேன்.",
                "NCRP / 1930 (Synthetic Practice)",
                "NCRP-2026-****-7190",
                "14 Dec 2026, 03:05 PM IST",
                "",
            ),
        )

    return {"io_id": io_id, "admin_id": admin_id, "demo_paths": {k: str(v) for k, v in paths.items()}}
