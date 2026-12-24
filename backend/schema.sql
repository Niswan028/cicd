-- CaseLens PostgreSQL Schema (FR-1.1 through FR-15.12 & Section 16)
-- All data stored locally on investigator's machine in PostgreSQL.

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('IO', 'ADMIN')),
    password_hash TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    inactivity_lock_minutes INTEGER NOT NULL DEFAULT 30,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_login_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    is_locked BOOLEAN NOT NULL DEFAULT FALSE,
    last_activity_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    computer_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cases (
    id SERIAL PRIMARY KEY,
    crime_number TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    incident_date TEXT NOT NULL,
    station TEXT NOT NULL,
    district TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'UNDER_REVIEW', 'CLOSED')),
    evidence_folder TEXT,
    output_folder TEXT NOT NULL,
    owner_user_id INTEGER NOT NULL REFERENCES users(id),
    is_synthetic BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS evidence_files (
    id SERIAL PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    relative_path TEXT NOT NULL,
    file_name TEXT NOT NULL,
    file_ext TEXT NOT NULL,
    file_format TEXT NOT NULL, -- CSV, XLSX, XLS, PDF_NATIVE, PDF_SCANNED, IMAGE, TEXT, UNSUPPORTED
    detected_record_type TEXT NOT NULL DEFAULT 'OTHER', -- CDR, IPDR, CAF, BANK, OTHER
    assigned_record_type TEXT NOT NULL DEFAULT 'OTHER',
    file_size_bytes BIGINT NOT NULL,
    sha256_hash TEXT NOT NULL,
    file_mtime_utc TEXT,
    first_read_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    status TEXT NOT NULL, -- READY, NEEDS_OCR, UNSUPPORTED, PARSING, PARSED, PARTIAL, ERROR, SKIPPED
    status_reason TEXT,
    selected_for_parse BOOLEAN NOT NULL DEFAULT FALSE,
    rows_read INTEGER NOT NULL DEFAULT 0,
    rows_accepted INTEGER NOT NULL DEFAULT 0,
    rows_rejected INTEGER NOT NULL DEFAULT 0,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    current_version_num INTEGER NOT NULL DEFAULT 0,
    UNIQUE(case_id, relative_path)
);

-- Immutable raw-byte archive per imported version (Deliverable 2: preserve evidence across revisions!)
CREATE TABLE IF NOT EXISTS evidence_file_versions (
    id SERIAL PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES evidence_files(id) ON DELETE CASCADE,
    version_num INTEGER NOT NULL,
    file_name TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    assigned_record_type TEXT NOT NULL,
    file_size_bytes BIGINT NOT NULL,
    sha256_hash TEXT NOT NULL,
    vault_path TEXT NOT NULL, -- Read-only immutable raw byte copy
    rows_read INTEGER NOT NULL DEFAULT 0,
    rows_accepted INTEGER NOT NULL DEFAULT 0,
    rows_rejected INTEGER NOT NULL DEFAULT 0,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(file_id, version_num)
);

CREATE INDEX IF NOT EXISTS idx_efv_file ON evidence_file_versions(file_id);
CREATE INDEX IF NOT EXISTS idx_efv_hash ON evidence_file_versions(sha256_hash);

CREATE TABLE IF NOT EXISTS import_jobs (
    id SERIAL PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    started_by INTEGER NOT NULL REFERENCES users(id),
    status TEXT NOT NULL, -- RUNNING, PAUSED, COMPLETED, COMPLETED_WITH_ERRORS
    total_files INTEGER NOT NULL DEFAULT 0,
    completed_files INTEGER NOT NULL DEFAULT 0,
    file_ids_json TEXT NOT NULL DEFAULT '[]',
    last_completed_file_id INTEGER,
    summary_json TEXT NOT NULL DEFAULT '{}',
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS rejected_rows (
    id SERIAL PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES evidence_files(id) ON DELETE CASCADE,
    physical_ref TEXT NOT NULL, -- e.g. "Row 14" or "Page 2"
    raw_snippet TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS cdr_records (
    id SERIAL PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES evidence_files(id) ON DELETE CASCADE,
    source_file TEXT NOT NULL,
    source_ref TEXT NOT NULL, -- e.g. "Row 7"
    calling_number TEXT,
    called_number TEXT,
    call_datetime TIMESTAMPTZ,
    call_datetime_raw TEXT,
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    call_type TEXT,
    imei TEXT,
    imsi TEXT,
    cell_id TEXT,
    tower_location TEXT,
    raw_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_cdr_case ON cdr_records(case_id);
CREATE INDEX IF NOT EXISTS idx_cdr_calling ON cdr_records(calling_number);
CREATE INDEX IF NOT EXISTS idx_cdr_called ON cdr_records(called_number);
CREATE INDEX IF NOT EXISTS idx_cdr_imei ON cdr_records(imei);
CREATE INDEX IF NOT EXISTS idx_cdr_dt ON cdr_records(call_datetime);

CREATE TABLE IF NOT EXISTS ipdr_records (
    id SERIAL PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES evidence_files(id) ON DELETE CASCADE,
    source_file TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    subscriber_number TEXT,
    source_ip TEXT,
    source_port INTEGER,
    destination_ip TEXT,
    destination_port INTEGER,
    session_start TIMESTAMPTZ,
    session_end TIMESTAMPTZ,
    session_raw TEXT,
    data_volume_bytes BIGINT NOT NULL DEFAULT 0,
    public_ip TEXT,
    nat_port INTEGER,
    protocol TEXT,
    raw_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_ipdr_case ON ipdr_records(case_id);
CREATE INDEX IF NOT EXISTS idx_ipdr_src_ip ON ipdr_records(source_ip);
CREATE INDEX IF NOT EXISTS idx_ipdr_pub_ip ON ipdr_records(public_ip);
CREATE INDEX IF NOT EXISTS idx_ipdr_dst_ip ON ipdr_records(destination_ip);

CREATE TABLE IF NOT EXISTS caf_records (
    id SERIAL PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES evidence_files(id) ON DELETE CASCADE,
    source_file TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    phone_number TEXT,
    subscriber_name TEXT,
    father_spouse_name TEXT,
    dob TEXT,
    address TEXT,
    id_type TEXT,
    id_number TEXT,
    sim_iccid TEXT,
    imei_activation TEXT,
    activation_date TEXT,
    operator TEXT,
    circle TEXT,
    raw_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_caf_case ON caf_records(case_id);
CREATE INDEX IF NOT EXISTS idx_caf_phone ON caf_records(phone_number);
CREATE INDEX IF NOT EXISTS idx_caf_imei ON caf_records(imei_activation);
CREATE INDEX IF NOT EXISTS idx_caf_name ON caf_records(subscriber_name);

CREATE TABLE IF NOT EXISTS bank_transactions (
    id SERIAL PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES evidence_files(id) ON DELETE CASCADE,
    source_file TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    bank_name TEXT,
    account_number TEXT,
    account_holder TEXT,
    tx_datetime TIMESTAMPTZ,
    tx_datetime_raw TEXT,
    narration TEXT,
    debit NUMERIC(14,2) NOT NULL DEFAULT 0,
    credit NUMERIC(14,2) NOT NULL DEFAULT 0,
    balance NUMERIC(14,2),
    mode TEXT,
    counterparty TEXT,
    upi_reference TEXT,
    timezone_note TEXT,
    raw_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_bank_case ON bank_transactions(case_id);
CREATE INDEX IF NOT EXISTS idx_bank_upi ON bank_transactions(upi_reference);
CREATE INDEX IF NOT EXISTS idx_bank_acct ON bank_transactions(account_number);
CREATE INDEX IF NOT EXISTS idx_bank_dt ON bank_transactions(tx_datetime);

CREATE TABLE IF NOT EXISTS generic_documents (
    id SERIAL PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES evidence_files(id) ON DELETE CASCADE,
    source_file TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    content_text TEXT NOT NULL,
    is_ocr BOOLEAN NOT NULL DEFAULT FALSE,
    ocr_confidence REAL
);

CREATE TABLE IF NOT EXISTS ocr_pages (
    id SERIAL PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES evidence_files(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    extracted_text TEXT NOT NULL,
    confidence_score REAL NOT NULL,
    flagged_low_confidence BOOLEAN NOT NULL DEFAULT FALSE,
    extract_file_path TEXT NOT NULL,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(file_id, page_number)
);

CREATE TABLE IF NOT EXISTS findings (
    id SERIAL PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    finding_key TEXT NOT NULL,
    category TEXT NOT NULL, -- CORRELATION, PATTERN, FINANCIAL, MISSING_EVIDENCE, CROSS_CASE
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'INDICATOR', -- INDICATOR, DISPUTED, VERIFIED, RESOLVED, MISSING
    severity TEXT NOT NULL DEFAULT 'INFO',    -- INFO, AMBER, HIGH
    citations_json TEXT NOT NULL DEFAULT '[]',
    sequences_json TEXT NOT NULL DEFAULT '[]',
    needed_info_json TEXT NOT NULL DEFAULT '[]',
    current_version INTEGER NOT NULL DEFAULT 1,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(case_id, finding_key)
);

CREATE TABLE IF NOT EXISTS finding_versions (
    id SERIAL PRIMARY KEY,
    finding_id INTEGER NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    version_num INTEGER NOT NULL,
    status TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    citations_json TEXT NOT NULL DEFAULT '[]',
    sequences_json TEXT NOT NULL DEFAULT '[]',
    needed_info_json TEXT NOT NULL DEFAULT '[]',
    change_reason TEXT NOT NULL,
    new_source_ref TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS cross_case_links (
    id SERIAL PRIMARY KEY,
    case_a_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    case_b_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    entity_type TEXT NOT NULL, -- PHONE, IMEI, ACCOUNT, NAME, IP
    entity_value TEXT NOT NULL,
    case_a_citation_json TEXT NOT NULL,
    case_b_citation_json TEXT NOT NULL,
    discovered_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(case_a_id, case_b_id, entity_type, entity_value)
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id SERIAL PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id),
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    language TEXT NOT NULL DEFAULT 'en',
    content TEXT NOT NULL,
    citations_json TEXT NOT NULL DEFAULT '[]',
    tool_trace_json TEXT NOT NULL DEFAULT '[]',
    model_version TEXT,
    abstained BOOLEAN NOT NULL DEFAULT FALSE,
    is_legal_advisory BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_chat_case ON chat_messages(case_id, id);

CREATE TABLE IF NOT EXISTS chat_summaries (
    id SERIAL PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    up_to_message_id INTEGER NOT NULL,
    summary_text TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS templates (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    doc_type TEXT NOT NULL CHECK (doc_type IN ('REPORT', 'LETTER', 'EMAIL')),
    description TEXT NOT NULL DEFAULT '',
    body_text TEXT NOT NULL,
    required_fields_json TEXT NOT NULL DEFAULT '[]',
    uploaded_by INTEGER REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS generated_documents (
    id SERIAL PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    template_id INTEGER REFERENCES templates(id),
    doc_type TEXT NOT NULL CHECK (doc_type IN ('REPORT', 'LETTER', 'EMAIL')),
    title TEXT NOT NULL,
    version_num INTEGER NOT NULL,
    format TEXT NOT NULL, -- PDF, DOCX, TXT
    file_path TEXT NOT NULL,
    file_name TEXT NOT NULL,
    sha256_hash TEXT NOT NULL,
    source_files_json TEXT NOT NULL DEFAULT '[]', -- Stored for audit; rendered ONLY in REPORTS per FR-4.3
    generated_by INTEGER NOT NULL REFERENCES users(id),
    model_version TEXT,
    disclaimer_included BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS model_registry (
    id SERIAL PRIMARY KEY,
    model_name TEXT NOT NULL,
    version TEXT NOT NULL,
    license TEXT NOT NULL,
    sha256_hash TEXT NOT NULL,
    min_hardware TEXT NOT NULL,
    supported_languages TEXT NOT NULL,
    configuration_json TEXT NOT NULL DEFAULT '{}',
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    installed_by INTEGER REFERENCES users(id),
    installed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(model_name, version)
);

CREATE TABLE IF NOT EXISTS legal_corpus (
    id SERIAL PRIMARY KEY,
    act_name TEXT NOT NULL,
    section_code TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    keywords_json TEXT NOT NULL DEFAULT '[]',
    approved_source TEXT NOT NULL,
    UNIQUE(act_name, section_code)
);

-- Append-Only Audit Log (FR-13.1, FR-13.2)
CREATE TABLE IF NOT EXISTS audit_log (
    id BIGSERIAL PRIMARY KEY,
    event_time TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    username TEXT,
    user_role TEXT,
    computer_name TEXT NOT NULL,
    action TEXT NOT NULL,
    case_id INTEGER,
    crime_number TEXT,
    source_file_ref TEXT,
    model_version TEXT,
    details_json TEXT NOT NULL DEFAULT '{}'
);

CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'Audit log is append-only (FR-13.2). Updates and deletions are forbidden.';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audit_log_no_update ON audit_log;
CREATE TRIGGER trg_audit_log_no_update
BEFORE UPDATE OR DELETE ON audit_log
FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation();
