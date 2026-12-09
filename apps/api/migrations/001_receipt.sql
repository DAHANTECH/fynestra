-- Phase 5A: receipt-Tabelle im neuen Schema (fynestra_v2.db)
--
-- Design-Entscheidungen:
-- • vendor_id: nullable TEXT ohne FK-Constraint
--   Grund: Vendor-Daten leben noch in fynestra.db (Legacy), nicht in fynestra_v2.db.
--   FK wird ergänzt wenn Vendor-Migration (Phase 5B) abgeschlossen ist.
-- • file_path: nullable — Upload-Workflow existiert noch nicht (Phase 5+)
-- • mime_type: nullable — erst relevant wenn Dateien gespeichert werden
-- • gross_amount / vat_amount: nullable — können bei manueller Erfassung fehlen
-- • status: 'pending' | 'verified' | 'linked'
--   pending  = erfasst, noch nicht geprüft
--   verified = geprüft, korrekt, aber noch nicht mit Buchung verknüpft
--   linked   = mit bank_transaction oder expense verknüpft

CREATE TABLE IF NOT EXISTS receipt (
    id             TEXT PRIMARY KEY,
    vendor_id      TEXT,                           -- nullable; FK kommt in Phase 5B
    file_path      TEXT,                           -- nullable; lokaler Pfad nach Upload
    mime_type      TEXT,                           -- nullable; z.B. 'application/pdf'
    invoice_number TEXT,                           -- nullable; Rechnungsnummer
    document_date  TEXT,                           -- nullable; ISO 8601 'YYYY-MM-DD'
    gross_amount   REAL CHECK (gross_amount IS NULL OR gross_amount >= 0),
    vat_amount     REAL CHECK (vat_amount IS NULL OR vat_amount >= 0),
    status         TEXT NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending', 'verified', 'linked')),
    notes          TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_receipt_vendor    ON receipt(vendor_id);
CREATE INDEX IF NOT EXISTS idx_receipt_status    ON receipt(status);
CREATE INDEX IF NOT EXISTS idx_receipt_date      ON receipt(document_date);
CREATE INDEX IF NOT EXISTS idx_receipt_inv_nr    ON receipt(invoice_number);
