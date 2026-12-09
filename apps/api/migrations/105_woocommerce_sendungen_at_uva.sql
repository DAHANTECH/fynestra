-- Sendungsbezug ab Q3/2026. Historische Belege werden nicht rückwirkend verändert.
CREATE TABLE IF NOT EXISTS woocommerce_sendung (
    sendung_id INTEGER PRIMARY KEY,
    order_id TEXT NOT NULL,
    date_sent TEXT,
    status TEXT NOT NULL,
    provider TEXT NOT NULL,
    order_item_ids TEXT NOT NULL,
    positionen_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_woocommerce_sendung_order ON woocommerce_sendung(order_id);

-- Ein Betrag je tatsächlicher Sendung, einschließlich zugeordneter Versandkosten.
-- Offene Positionen erhalten eigene Zeilen ohne Datum und ohne Ledger-Eintrag.
CREATE TABLE IF NOT EXISTS woocommerce_warenbewegung (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    belegtransaktion_id TEXT NOT NULL REFERENCES belegtransaktion(id) ON DELETE CASCADE,
    sendung_id INTEGER REFERENCES woocommerce_sendung(sendung_id),
    date_sent TEXT,
    herkunft TEXT,
    lieferland TEXT,
    item_ids TEXT NOT NULL,
    netto_cent INTEGER,
    steuer_cent INTEGER,
    fehlende_ust_netto_cent INTEGER,
    pruefhinweis TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_woocommerce_bewegung_beleg
    ON woocommerce_warenbewegung(belegtransaktion_id);
