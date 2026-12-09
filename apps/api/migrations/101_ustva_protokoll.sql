-- 101_ustva_protokoll.sql
--
-- Teilauftrag 1 (docs/steuerpaket/spec-übertragungsprotokoll-upload.md): Momentaufnahme der
-- heruntergeladenen ELSTER-XML als Sollfassung und die Belege aus dem ELSTER-Übertragungsprotokoll
-- an der eingereichten Meldung. Additiv: neue Tabelle, neue Spalten; bestehende Zeilen bleiben leer.

CREATE TABLE IF NOT EXISTS ustva_export_snapshot (
    id              TEXT PRIMARY KEY,
    country         TEXT NOT NULL DEFAULT 'DE' CHECK (country IN ('DE')),
    period_year     INTEGER NOT NULL CHECK (period_year BETWEEN 2000 AND 2100),
    period_kind     TEXT NOT NULL CHECK (period_kind IN ('monat', 'quartal')),
    period_index    INTEGER NOT NULL,
    berichtigt      INTEGER NOT NULL CHECK (berichtigt IN (0, 1)),
    kennzahlen_json TEXT NOT NULL,          -- Kennzahl als Schlüssel, gemeldeter Wert als Text
    xml_sha256      TEXT NOT NULL,
    xml_text        TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (
        (period_kind = 'monat' AND period_index BETWEEN 1 AND 12)
        OR (period_kind = 'quartal' AND period_index BETWEEN 1 AND 4)
    )
);

CREATE INDEX IF NOT EXISTS idx_ustva_export_snapshot_period
ON ustva_export_snapshot(period_year, period_kind, period_index, created_at);

ALTER TABLE ustva_authority ADD COLUMN transferticket TEXT;
ALTER TABLE ustva_authority ADD COLUMN eingang_server_at TEXT;   -- ISO, aus dem Protokoll
ALTER TABLE ustva_authority ADD COLUMN protokoll_link TEXT;
ALTER TABLE ustva_authority ADD COLUMN protokoll_sha256 TEXT;

CREATE INDEX IF NOT EXISTS idx_ustva_authority_protokoll
ON ustva_authority(protokoll_sha256);
