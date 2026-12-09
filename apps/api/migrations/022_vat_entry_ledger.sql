-- 022_vat_entry_ledger.sql  (Dual-VAT Ledger: DE-UStVA + AT-UVA + OSS)
--
-- Ein Umsatz kann in mehreren Jurisdiktionen zu melden sein (3-Faelle-Logik bei
-- Versand-Herkunft AT). vat_entry ist die abgeleitete Melde-Schicht (delete-and-rebuild
-- je Beleg, kein Hand-Edit). shipment_origin haelt die Versand-Herkunft je Beleg.
-- Additiv: die bestehende deutsche UStVA bleibt unveraendert (liest noch NICHT aus vat_entry).

ALTER TABLE belegtransaktion ADD COLUMN shipment_origin TEXT
    CHECK (shipment_origin IN ('DE','AT'));

CREATE TABLE vat_entry (
    id                  TEXT PRIMARY KEY,
    belegtransaktion_id TEXT NOT NULL REFERENCES belegtransaktion(id) ON DELETE CASCADE,
    position_id         TEXT REFERENCES belegtransaktion_position(id) ON DELETE CASCADE,
    jurisdiction        TEXT NOT NULL CHECK (jurisdiction IN ('DE','AT','OSS')),
    kennzahl            TEXT NOT NULL,
    bemessung           REAL NOT NULL,
    steuer              REAL NOT NULL,
    role                TEXT NOT NULL CHECK (role IN ('output','input')),
    fall                INTEGER,
    period_year         INTEGER NOT NULL,
    period_quarter      INTEGER NOT NULL,
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_vat_entry_beleg ON vat_entry(belegtransaktion_id);
CREATE INDEX idx_vat_entry_jur   ON vat_entry(jurisdiction, period_year, period_quarter);
