-- 046_receipt_document_type.sql
--
-- DATEV-nahe Belegklassifikation direkt am Receipt.
-- NULL bleibt erlaubt, damit bestehende Belege nicht durch eine Migration
-- stillschweigend nachklassifiziert werden. Frontend-Heuristik bleibt nur
-- Fallback fuer Alt-/untypisierte Daten.

ALTER TABLE receipt ADD COLUMN document_type TEXT
    CHECK (
        document_type IS NULL
        OR document_type IN ('rechnungseingang', 'rechnungsausgang', 'sonstige', 'kasse')
    );

CREATE INDEX IF NOT EXISTS idx_receipt_document_type ON receipt(document_type);
