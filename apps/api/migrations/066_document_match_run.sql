-- 066_document_match_run.sql
--
-- Persistiert echte Matching-Laeufe fuer die Belege-Zentrale. Die Tabellen
-- speichern nur Vorschlaege aus vorhandenen Bankbewegungen, Receipts und
-- importiertem Payment-/Order-Kontext. Es wird nichts automatisch verknuepft.

CREATE TABLE IF NOT EXISTS document_match_run (
    id TEXT PRIMARY KEY,
    scope_year INTEGER CHECK (scope_year IS NULL OR scope_year BETWEEN 2000 AND 2100),
    status TEXT NOT NULL CHECK (status IN ('running', 'success', 'noop', 'partial', 'error')),
    bookings_scanned INTEGER NOT NULL DEFAULT 0 CHECK (bookings_scanned >= 0),
    suggestions_active INTEGER NOT NULL DEFAULT 0 CHECK (suggestions_active >= 0),
    suggestions_created INTEGER NOT NULL DEFAULT 0 CHECK (suggestions_created >= 0),
    suggestions_updated INTEGER NOT NULL DEFAULT 0 CHECK (suggestions_updated >= 0),
    suggestions_stale INTEGER NOT NULL DEFAULT 0 CHECK (suggestions_stale >= 0),
    error_count INTEGER NOT NULL DEFAULT 0 CHECK (error_count >= 0),
    message TEXT,
    started_at TEXT NOT NULL DEFAULT (datetime('now')),
    completed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_document_match_run_scope_time
    ON document_match_run(scope_year, started_at);

CREATE TABLE IF NOT EXISTS document_match_suggestion (
    id TEXT PRIMARY KEY,
    run_id TEXT REFERENCES document_match_run(id) ON DELETE SET NULL,
    bank_transaction_id TEXT NOT NULL REFERENCES bank_transaction(id) ON DELETE CASCADE,
    suggestion_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'stale')),
    suggestion_kind TEXT NOT NULL CHECK (suggestion_kind IN ('payment_context', 'receipt_candidate', 'order_context')),
    suggestion_source TEXT NOT NULL CHECK (suggestion_source IN ('paypal', 'stripe', 'receipt', 'woocommerce')),
    confidence INTEGER NOT NULL CHECK (confidence BETWEEN 0 AND 100),
    label TEXT NOT NULL,
    detail TEXT NOT NULL,
    amount_delta REAL,
    payment_source TEXT CHECK (payment_source IS NULL OR payment_source IN ('paypal', 'stripe')),
    payment_external_id TEXT,
    payment_occurred_at TEXT,
    payment_gross_amount REAL,
    payment_fee_amount REAL,
    payment_net_amount REAL,
    receipt_id TEXT REFERENCES receipt(id),
    receipt_invoice_number TEXT,
    receipt_document_date TEXT,
    receipt_gross_amount REAL,
    receipt_file_path TEXT,
    actionable INTEGER NOT NULL DEFAULT 0 CHECK (actionable IN (0, 1)),
    order_id TEXT,
    order_external_id TEXT,
    order_number TEXT,
    order_date TEXT,
    order_status TEXT,
    order_total_brutto REAL,
    order_currency TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(bank_transaction_id, suggestion_id)
);

CREATE INDEX IF NOT EXISTS idx_document_match_suggestion_bank_status
    ON document_match_suggestion(bank_transaction_id, status);

CREATE INDEX IF NOT EXISTS idx_document_match_suggestion_run
    ON document_match_suggestion(run_id);
