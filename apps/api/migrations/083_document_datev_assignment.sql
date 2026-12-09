-- 083_document_datev_assignment.sql
--
-- DATEV-Zuordnung als reine Arbeitsliste unter Belege.
-- Additiv, idempotent und bewusst isoliert: Diese Tabellen erzeugen keine
-- Buchungen, keine Receipts, keine Steuer-Kennziffern und keinen DATEV-Upload.

CREATE TABLE IF NOT EXISTS document_datev_assignment_run (
    id TEXT PRIMARY KEY,
    title TEXT,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'ready', 'error', 'archived')),
    period_start TEXT,
    period_end TEXT,
    note TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_document_datev_assignment_run_status_time
    ON document_datev_assignment_run(status, created_at);

CREATE TABLE IF NOT EXISTS document_datev_assignment_source_file (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES document_datev_assignment_run(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('bank', 'receipts')),
    filename TEXT NOT NULL,
    file_sha256 TEXT CHECK (
        file_sha256 IS NULL OR (
            length(file_sha256) = 64
            AND lower(file_sha256) = file_sha256
        )
    ),
    size_bytes INTEGER CHECK (size_bytes IS NULL OR size_bytes >= 0),
    row_count INTEGER NOT NULL DEFAULT 0 CHECK (row_count >= 0),
    status TEXT NOT NULL DEFAULT 'registered'
        CHECK (status IN ('registered', 'parsed', 'invalid')),
    error_message TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(run_id, role)
);

CREATE INDEX IF NOT EXISTS idx_document_datev_assignment_source_file_run
    ON document_datev_assignment_source_file(run_id, role);

CREATE TABLE IF NOT EXISTS document_datev_assignment_bank_row (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES document_datev_assignment_run(id) ON DELETE CASCADE,
    source_file_id TEXT REFERENCES document_datev_assignment_source_file(id) ON DELETE SET NULL,
    row_no INTEGER NOT NULL CHECK (row_no > 0),
    booking_date TEXT,
    amount REAL,
    currency TEXT NOT NULL DEFAULT 'EUR',
    counterparty TEXT,
    purpose TEXT,
    datev_document_count INTEGER CHECK (datev_document_count IS NULL OR datev_document_count >= 0),
    datev_checked INTEGER CHECK (datev_checked IS NULL OR datev_checked IN (0, 1)),
    row_key TEXT NOT NULL,
    raw_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(run_id, row_key)
);

CREATE INDEX IF NOT EXISTS idx_document_datev_assignment_bank_row_run
    ON document_datev_assignment_bank_row(run_id, booking_date);

CREATE TABLE IF NOT EXISTS document_datev_assignment_receipt_row (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES document_datev_assignment_run(id) ON DELETE CASCADE,
    source_file_id TEXT REFERENCES document_datev_assignment_source_file(id) ON DELETE SET NULL,
    row_no INTEGER NOT NULL CHECK (row_no > 0),
    document_date TEXT,
    gross_amount REAL,
    currency TEXT NOT NULL DEFAULT 'EUR',
    document_type TEXT,
    vendor_name TEXT,
    invoice_number TEXT,
    datev_document_id TEXT,
    row_key TEXT NOT NULL,
    raw_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(run_id, row_key)
);

CREATE INDEX IF NOT EXISTS idx_document_datev_assignment_receipt_row_run
    ON document_datev_assignment_receipt_row(run_id, document_date);

CREATE TABLE IF NOT EXISTS document_datev_assignment_work_item (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES document_datev_assignment_run(id) ON DELETE CASCADE,
    bank_row_id TEXT REFERENCES document_datev_assignment_bank_row(id) ON DELETE CASCADE,
    receipt_row_id TEXT REFERENCES document_datev_assignment_receipt_row(id) ON DELETE SET NULL,
    status TEXT NOT NULL CHECK (
        status IN ('zuordnen', 'pruefen', 'fehlt', 'erledigt', 'privat', 'einnahme', 'intern')
    ),
    confidence INTEGER CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 100),
    provider_name TEXT,
    datev_search_term TEXT,
    amount_delta REAL,
    note TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_document_datev_assignment_work_item_run_status
    ON document_datev_assignment_work_item(run_id, status);

CREATE TABLE IF NOT EXISTS document_datev_assignment_feedback (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES document_datev_assignment_run(id) ON DELETE CASCADE,
    work_item_id TEXT NOT NULL REFERENCES document_datev_assignment_work_item(id) ON DELETE CASCADE,
    feedback_status TEXT NOT NULL CHECK (
        feedback_status IN (
            'offen',
            'erledigt',
            'belegnummer_stimmt',
            'belegnummer_falsch',
            'beleg_vorhanden',
            'beleg_fehlt'
        )
    ),
    corrected_invoice_number TEXT,
    note TEXT,
    actor TEXT NOT NULL DEFAULT 'user',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_document_datev_assignment_feedback_work_item
    ON document_datev_assignment_feedback(work_item_id, updated_at);
