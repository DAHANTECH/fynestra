-- 024_tax_filing_kind_period_check.sql
--
-- Haertet tax_filing (023) additiv: OSS (§18j) und GewSt-Vorauszahlung (§19) sind immer
-- quartalsweise; nur die UVA kann monatlich ODER quartalsweise sein. Verhindert semantisch
-- unmoegliche Zeilen (oss/gewst + monat), die nie eine real berechnete Frist treffen wuerden.
--
-- Warum eine eigene Migration statt 023 zu editieren: Migrationen laufen je Dateiname nur
-- EINMAL. 023 wurde auf manchen Instanzen bereits OHNE diesen CHECK angewandt (eine
-- editierte 023 wuerde dort nie nachgezogen). Dieser additive Schritt bringt bestehende
-- tax_filing-Tabellen auf dieselbe DB-Integritaet wie frische.
--
-- SQLite kann keinen CHECK per ALTER TABLE ergaenzen -> kanonischer Tabellen-Rebuild
-- (neue Tabelle mit vollem Zielschema, Daten kopieren, alte droppen, umbenennen, Index neu).
-- tax_filing ist neu und in der Praxis leer, der Copy ist daher datenerhaltend-trivial -
-- der Rebuild bleibt aber korrekt, falls doch Zeilen existieren (alle erfuellen den CHECK,
-- da gueltige Fristen oss/gewst stets quartalsweise sind). Keine FK zeigt auf tax_filing,
-- daher ist der Rename ohne FK-Pragma-Toggle sicher (das ginge in der Migrations-Transaktion
-- ohnehin nicht).

CREATE TABLE tax_filing_new (
    id                TEXT PRIMARY KEY,
    idempotenz_key    TEXT NOT NULL UNIQUE,
    country           TEXT NOT NULL DEFAULT 'DE' CHECK (country IN ('DE', 'AT')),
    kind              TEXT NOT NULL CHECK (kind IN ('uva', 'oss', 'gewst_vz')),
    period_year       INTEGER NOT NULL,
    period_kind       TEXT NOT NULL CHECK (period_kind IN ('monat', 'quartal')),
    period_index      INTEGER NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('eingereicht', 'bezahlt')),
    erledigt_am       TEXT NOT NULL,
    faellig_at_filing TEXT,
    rule_version      TEXT,
    nachweis_ref      TEXT,
    note              TEXT,
    created_at        TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at        TEXT,
    CHECK (
        (period_kind = 'monat'   AND period_index BETWEEN 1 AND 12)
        OR (period_kind = 'quartal' AND period_index BETWEEN 1 AND 4)
    ),
    CHECK (
        (kind IN ('uva', 'oss') AND status = 'eingereicht')
        OR (kind = 'gewst_vz' AND status = 'bezahlt')
    ),
    CHECK (kind = 'uva' OR period_kind = 'quartal')
);

-- Selbst-sanitisierend: Eine fruehere 023-Fassung ohne den kind<->period_kind-CHECK
-- haette (historisch, vor dem Route-Guard) eine oss/gewst+monat-Zeile zulassen koennen.
-- Solche Zeilen sind semantisch unmoeglich (OSS/GewSt sind nie monatlich) und wuerden den
-- Copy unten am neuen CHECK abbrechen lassen -> Startup-Brick. In der Praxis 0 Zeilen.
-- GoBD: nicht still verwerfen - vor dem Rebuild als 'tombstone' im append-only audit_log
-- festhalten und beim Copy auslassen. before_json traegt die VOLLSTAENDIGE Zeile verlustfrei
-- als JSON (json_object, alle Spalten inkl. id/created_at/updated_at, NULL bleibt null) -
-- konsistent mit dem app-seitigen append_audit und voll rekonstruierbar.
INSERT INTO audit_log (id, entity_type, entity_id, action, before_json, reason)
    SELECT 'al-mig024-' || id, 'tax_filing', idempotenz_key, 'tombstone',
           json_object(
               'id', id, 'idempotenz_key', idempotenz_key, 'country', country, 'kind', kind,
               'period_year', period_year, 'period_kind', period_kind, 'period_index', period_index,
               'status', status, 'erledigt_am', erledigt_am, 'faellig_at_filing', faellig_at_filing,
               'rule_version', rule_version, 'nachweis_ref', nachweis_ref, 'note', note,
               'created_at', created_at, 'updated_at', updated_at
           ),
           'Migration 024: semantisch unmoegliche Zeile (oss/gewst + monat) beim Integritaets-Rebuild entfernt'
    FROM tax_filing
    WHERE NOT (kind = 'uva' OR period_kind = 'quartal');

INSERT INTO tax_filing_new
    SELECT id, idempotenz_key, country, kind, period_year, period_kind, period_index,
           status, erledigt_am, faellig_at_filing, rule_version, nachweis_ref, note,
           created_at, updated_at
    FROM tax_filing
    WHERE kind = 'uva' OR period_kind = 'quartal';

DROP TABLE tax_filing;
ALTER TABLE tax_filing_new RENAME TO tax_filing;
CREATE INDEX idx_tax_filing_year ON tax_filing(period_year);
