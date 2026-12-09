-- 051_document_source_sync.sql
--
-- Echte Quellen-Synchronisation fuer die Belege-Zentrale:
-- getrennte Sync-/Import-Ereignisse pro Quelle plus read-only Matching-Kontext
-- fuer externe Zahlungsprovider. Keine Bankbewegungen und keine Matches werden
-- hier erfunden.

CREATE TABLE IF NOT EXISTS document_source_sync_event (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL CHECK (
        source IN ('fyrst_csv', 'receipt_inbox', 'google_drive', 'paypal', 'stripe', 'woocommerce', 'gmail', 'hubspot')
    ),
    action TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('success', 'partial', 'error', 'noop')),
    period_start TEXT,
    period_end TEXT,
    item_count INTEGER NOT NULL DEFAULT 0 CHECK (item_count >= 0),
    imported_count INTEGER NOT NULL DEFAULT 0 CHECK (imported_count >= 0),
    updated_count INTEGER NOT NULL DEFAULT 0 CHECK (updated_count >= 0),
    duplicate_count INTEGER NOT NULL DEFAULT 0 CHECK (duplicate_count >= 0),
    fee_count INTEGER NOT NULL DEFAULT 0 CHECK (fee_count >= 0),
    error_count INTEGER NOT NULL DEFAULT 0 CHECK (error_count >= 0),
    message TEXT,
    occurred_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_document_source_sync_event_source_time
    ON document_source_sync_event(source, occurred_at);

CREATE TABLE IF NOT EXISTS document_payment_source_item (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL CHECK (source IN ('paypal', 'stripe')),
    external_id TEXT NOT NULL,
    occurred_at TEXT,
    gross_amount REAL,
    fee_amount REAL NOT NULL DEFAULT 0,
    net_amount REAL,
    currency TEXT,
    status TEXT,
    raw_kind TEXT,
    counterparty TEXT,
    description TEXT,
    raw_json TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(source, external_id)
);

CREATE INDEX IF NOT EXISTS idx_document_payment_source_item_source_time
    ON document_payment_source_item(source, occurred_at);

CREATE INDEX IF NOT EXISTS idx_document_payment_source_item_amounts
    ON document_payment_source_item(source, gross_amount, net_amount);
