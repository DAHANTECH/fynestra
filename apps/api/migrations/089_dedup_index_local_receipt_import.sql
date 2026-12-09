-- 089_dedup_index_local_receipt_import.sql
--
-- F3: schliesst den dedup_index-Gap. Bisher schrieben nur Backfill + Gmail-Import in den
-- dedup_index; der lokale Beleg-Import (_import_receipt_candidates: manueller Upload, lokaler
-- Drive-Scan, Drive-API-Scan) tat es NICHT -> ein so importierter Beleg konnte spaeter per Gmail
-- als Drive-Dublette erneut hochgeladen werden. Damit dieser Pfad ebenfalls registriert,
-- braucht der CHECK den neuen, audit-sauber getrennten Wert 'local_receipt_import'.
--
-- SQLite kann ein CHECK nicht in-place aendern -> Tabellen-Rebuild (additiv, Daten erhalten).
-- dedup_index hat keine FK-Referenzen (eigenstaendige Registry) -> Drop/Rename ohne FK-Pragma sicher.

CREATE TABLE dedup_index_new (
    id              TEXT PRIMARY KEY,
    source_sha256   TEXT NOT NULL UNIQUE,
    semantic_key    TEXT,
    dedup_source    TEXT NOT NULL CHECK (dedup_source IN ('backfill', 'gmail_import', 'local_receipt_import')),
    source_ref      TEXT,
    beleg_nr        TEXT,
    betrag          TEXT,
    ziel_dateiname  TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

INSERT INTO dedup_index_new
    (id, source_sha256, semantic_key, dedup_source, source_ref, beleg_nr, betrag, ziel_dateiname, created_at)
SELECT id, source_sha256, semantic_key, dedup_source, source_ref, beleg_nr, betrag, ziel_dateiname, created_at
FROM dedup_index;

DROP TABLE dedup_index;

ALTER TABLE dedup_index_new RENAME TO dedup_index;

CREATE INDEX IF NOT EXISTS idx_dedup_index_sha ON dedup_index (source_sha256);

CREATE INDEX IF NOT EXISTS idx_dedup_index_semkey ON dedup_index (semantic_key)
    WHERE semantic_key IS NOT NULL;
