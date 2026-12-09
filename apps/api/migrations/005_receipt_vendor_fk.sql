-- Phase 5D: receipt.vendor_id als echter FK auf vendor(id)
--
-- SQLite erlaubt kein ALTER TABLE ... ADD CONSTRAINT für FKs.
-- Standard-Pattern: Tabelle neu erstellen, Daten kopieren, alte löschen, umbenennen.
--
-- Voraussetzung (geprüft in init): receipt ist leer → kein Datenverlust.
-- ON DELETE RESTRICT: Vendor kann nicht gelöscht werden solange Receipts existieren
-- (sinnvoll für Finanzdaten — explizite Bereinigung statt Kaskade).

-- Neue Tabelle mit FK
CREATE TABLE receipt_v2 (
    id             TEXT PRIMARY KEY,
    vendor_id      TEXT REFERENCES vendor(id) ON DELETE RESTRICT,
    file_path      TEXT,
    mime_type      TEXT,
    invoice_number TEXT,
    document_date  TEXT,
    gross_amount   REAL CHECK (gross_amount IS NULL OR gross_amount >= 0),
    vat_amount     REAL CHECK (vat_amount IS NULL OR vat_amount >= 0),
    status         TEXT NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending', 'verified', 'linked')),
    notes          TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Daten übernehmen (aktuell leer — läuft aber korrekt durch wenn Daten vorhanden)
INSERT INTO receipt_v2 SELECT * FROM receipt;

-- Alte Tabelle und ihre Indizes entfernen
DROP TABLE receipt;

-- Neue Tabelle umbenennen
ALTER TABLE receipt_v2 RENAME TO receipt;

-- Indizes neu anlegen (werden beim DROP TABLE mit gelöscht)
CREATE INDEX IF NOT EXISTS idx_receipt_vendor  ON receipt(vendor_id);
CREATE INDEX IF NOT EXISTS idx_receipt_status  ON receipt(status);
CREATE INDEX IF NOT EXISTS idx_receipt_date    ON receipt(document_date);
CREATE INDEX IF NOT EXISTS idx_receipt_inv_nr  ON receipt(invoice_number);
