-- 109_fahrten_tankbuchungen.sql
-- Fahrtenbuch und Tankbuchungen für das Modul "Fahrten und Tankbelege".
-- Tankungen sind bei Abrechnung über die Kilometerpauschale privat (kein Betriebsaufwand,
-- kein Vorsteuerabzug); sie dienen nur dem Plausibilitätsabgleich gegen die Fahrten.

CREATE TABLE IF NOT EXISTS fahrt (
    id            TEXT PRIMARY KEY,
    datum         TEXT NOT NULL CHECK (datum GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]'),
    abfahrt       TEXT CHECK (abfahrt IS NULL OR abfahrt GLOB '[0-2][0-9]:[0-5][0-9]'),
    ankunft       TEXT CHECK (ankunft IS NULL OR ankunft GLOB '[0-2][0-9]:[0-5][0-9]'),
    start         TEXT NOT NULL DEFAULT '',
    ziel          TEXT NOT NULL DEFAULT '',
    km            REAL NOT NULL CHECK (km >= 0 AND km < 5000),
    zweck         TEXT NOT NULL DEFAULT '',
    betrieblich   INTEGER NOT NULL CHECK (betrieblich IN (0, 1)),
    quelle        TEXT NOT NULL DEFAULT 'csv' CHECK (quelle IN ('csv', 'manuell')),
    quelldatei    TEXT NOT NULL DEFAULT '',
    import_key    TEXT UNIQUE,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_fahrt_datum ON fahrt(datum);

CREATE TABLE IF NOT EXISTS tankbuchung (
    id                  TEXT PRIMARY KEY,
    datum               TEXT NOT NULL,          -- Tag an der Zapfsäule (Kartendatum), ISO
    uhrzeit             TEXT CHECK (uhrzeit IS NULL OR uhrzeit GLOB '[0-2][0-9]:[0-5][0-9]'),
    buchungstag         TEXT,                   -- Bankbuchungstag, ISO, optional
    ort                 TEXT NOT NULL DEFAULT '',
    anbieter            TEXT NOT NULL DEFAULT '',
    plz                 TEXT NOT NULL DEFAULT '',
    betrag              REAL NOT NULL CHECK (betrag >= 0),   -- Abfluss als positiver Betrag
    waehrung            TEXT NOT NULL DEFAULT 'EUR',
    quelle              TEXT NOT NULL CHECK (quelle IN ('csv', 'bank', 'manuell')),
    bank_transaction_id TEXT UNIQUE REFERENCES bank_transaction(id),
    import_key          TEXT UNIQUE,
    klassifikation      TEXT NOT NULL DEFAULT 'privat' CHECK (klassifikation IN ('privat', 'betrieblich')),
    bestaetigte_fahrt_id TEXT REFERENCES fahrt(id) ON DELETE SET NULL,
    bestaetigte_fahrt_updated_at TEXT,
    erledigt            INTEGER NOT NULL DEFAULT 0 CHECK (erledigt IN (0, 1)),
    notiz               TEXT NOT NULL DEFAULT '',
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (NOT (klassifikation = 'betrieblich' AND erledigt = 1 AND bestaetigte_fahrt_id IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_tankbuchung_datum ON tankbuchung(datum);

-- Eine geänderte Fahrt ist kein weiterhin gültiger Nachweis.
CREATE TRIGGER IF NOT EXISTS fahrt_bestaetigung_verwerfen
AFTER UPDATE ON fahrt
BEGIN
    UPDATE tankbuchung SET bestaetigte_fahrt_id = NULL,
        bestaetigte_fahrt_updated_at = NULL, erledigt = 0,
        updated_at = datetime('now')
    WHERE bestaetigte_fahrt_id = OLD.id;
END;
