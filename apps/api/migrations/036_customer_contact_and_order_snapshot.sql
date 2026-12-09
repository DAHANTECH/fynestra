-- Kundenstamm Detail-Slice: Kontaktfelder, Feedback-Flags und WooCommerce-Bestellhistorie.
--
-- Additiv und idempotent: keine Umsatz-/Steuerbuchungen, keine Veraenderung an
-- belegtransaktion. Die Snapshot-Tabelle dient nur der CRM-Anzeige.

ALTER TABLE customer ADD COLUMN phone TEXT;
ALTER TABLE customer ADD COLUMN testimonial_status TEXT NOT NULL DEFAULT 'unknown'
    CHECK (testimonial_status IN ('unknown', 'requested', 'received', 'not_requested'));
ALTER TABLE customer ADD COLUMN crystal_gift_status TEXT NOT NULL DEFAULT 'unknown'
    CHECK (crystal_gift_status IN ('unknown', 'sent', 'not_sent', 'not_applicable'));

CREATE TABLE IF NOT EXISTS customer_order_snapshot (
    id                  TEXT PRIMARY KEY,
    customer_id          TEXT NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
    source              TEXT NOT NULL DEFAULT 'woocommerce',
    external_order_id   TEXT,
    order_number        TEXT,
    date                TEXT,
    status              TEXT,
    paid                INTEGER NOT NULL DEFAULT 0 CHECK (paid IN (0, 1)),
    products_json       TEXT NOT NULL DEFAULT '[]',
    total_brutto        REAL NOT NULL DEFAULT 0,
    currency            TEXT NOT NULL DEFAULT 'EUR',
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(source, external_order_id)
);

CREATE INDEX IF NOT EXISTS idx_cos_customer_date ON customer_order_snapshot(customer_id, date);
CREATE INDEX IF NOT EXISTS idx_cos_paid          ON customer_order_snapshot(paid);
