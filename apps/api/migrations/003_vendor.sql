-- Phase 5C: vendor-Tabelle in v2 (minimaler Kern)
--
-- Vereinfachungen gegenüber Legacy:
-- • rhythm/price_netto: effektiver Wert (Override bereits aufgelöst beim Migrieren)
--   display_name, url: nicht migriert
--   price_override, rhythm_override: nicht als eigene Felder migriert;
--     vorhandene Overrides werden in den effektiven
--     Wert aufgelöst. price_is_manual / rhythm_is_manual (Migration 004)
--     signalisieren ob ein Override aktiv war.
-- • notes: nicht migriert (kein FK-relevantes Feld)
-- • legacy_id: Rückverweis auf fynestra.db vendor.id für Traceability
--
-- Späterer FK-Schritt receipt.vendor_id (Migration 004):
--   ALTER TABLE receipt nicht möglich in SQLite.
--   Stattdessen: receipt-Tabelle neu erstellen (leer, kein Datenverlust) mit
--   vendor_id TEXT REFERENCES vendor(id)
--   und _migrations-Tracking übernehmen.

CREATE TABLE IF NOT EXISTS vendor (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    category_id  TEXT REFERENCES category(id),
    status       TEXT NOT NULL DEFAULT 'active'
                 CHECK (status IN ('active', 'cancelled', 'paused')),
    rhythm       TEXT NOT NULL DEFAULT 'monthly'
                 CHECK (rhythm IN ('monthly', 'yearly', 'biannual', 'onetime')),
    price_netto  REAL NOT NULL DEFAULT 0 CHECK (price_netto >= 0),
    biz_share    REAL NOT NULL DEFAULT 1.0
                 CHECK (biz_share >= 0.0 AND biz_share <= 1.0),
    is_manual    INTEGER NOT NULL DEFAULT 0 CHECK (is_manual IN (0, 1)),
    legacy_id    TEXT UNIQUE,
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_vendor_status     ON vendor(status);
CREATE INDEX IF NOT EXISTS idx_vendor_category   ON vendor(category_id);
CREATE INDEX IF NOT EXISTS idx_vendor_legacy     ON vendor(legacy_id);
