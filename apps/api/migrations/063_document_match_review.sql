-- 063_document_match_review.sql
--
-- Persistierte Nutzerentscheidung zu echten Matching-Vorschlaegen in der
-- Belege-Zentrale. Diese Tabelle verknuepft keine Belege automatisch und
-- schreibt keine Steuer-/DATEV-Daten; sie dokumentiert nur, ob ein aktuell
-- angezeigter Vorschlag fachlich bestaetigt oder abgelehnt wurde.

CREATE TABLE IF NOT EXISTS document_match_review (
    id TEXT PRIMARY KEY,
    bank_transaction_id TEXT NOT NULL REFERENCES bank_transaction(id) ON DELETE CASCADE,
    suggestion_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('confirmed', 'rejected')),
    note TEXT,
    suggestion_kind TEXT NOT NULL CHECK (suggestion_kind IN ('payment_context', 'receipt_candidate', 'order_context')),
    suggestion_source TEXT NOT NULL CHECK (suggestion_source IN ('paypal', 'stripe', 'receipt', 'woocommerce')),
    confidence INTEGER NOT NULL CHECK (confidence BETWEEN 0 AND 100),
    receipt_id TEXT REFERENCES receipt(id),
    order_id TEXT,
    payment_source TEXT CHECK (payment_source IS NULL OR payment_source IN ('paypal', 'stripe')),
    payment_external_id TEXT,
    amount_delta REAL,
    decided_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(bank_transaction_id, suggestion_id)
);

CREATE INDEX IF NOT EXISTS idx_document_match_review_booking
    ON document_match_review(bank_transaction_id, updated_at);

CREATE INDEX IF NOT EXISTS idx_document_match_review_status
    ON document_match_review(status, updated_at);
