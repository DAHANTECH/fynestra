-- 027_tax_filing_all_calendar_kinds.sql
--
-- Erweitert tax_filing vom urspruenglichen Status-Overlay fuer UVA/OSS/GewSt-VZ auf
-- alle im Steuerkalender angezeigten Fristarten. Die Fristen selbst bleiben weiterhin
-- NICHT materialisiert; gespeichert wird nur der menschliche Status + Nachweis.
--
-- Neu:
-- - kind erlaubt auch ESt-VZ, Jahreserklaerungen, AT-UVA und interne AT-Datenfrist.
-- - period_kind erlaubt 'jahr' fuer Jahreserklaerungen.
-- - status ist nicht mehr hart kind-abhaengig, weil der Kalender fuer jeden Termin
--   bewusst "eingereicht" ODER "bezahlt" anbieten soll.

CREATE TABLE tax_filing_new (
    id                TEXT PRIMARY KEY,
    idempotenz_key    TEXT NOT NULL UNIQUE,
    country           TEXT NOT NULL DEFAULT 'DE' CHECK (country IN ('DE', 'AT')),
    kind              TEXT NOT NULL CHECK (kind IN (
        'uva', 'oss', 'gewst_vz', 'est_vz',
        'erk_est', 'erk_ust', 'erk_gewst',
        'at_uva', 'at_datenfrist'
    )),
    period_year       INTEGER NOT NULL,
    period_kind       TEXT NOT NULL CHECK (period_kind IN ('monat', 'quartal', 'jahr')),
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
        OR (period_kind = 'jahr'    AND period_index = 1)
    )
);

INSERT INTO tax_filing_new
    SELECT id, idempotenz_key, country, kind, period_year, period_kind, period_index,
           status, erledigt_am, faellig_at_filing, rule_version, nachweis_ref, note,
           created_at, updated_at
    FROM tax_filing;

DROP TABLE tax_filing;
ALTER TABLE tax_filing_new RENAME TO tax_filing;
CREATE INDEX idx_tax_filing_year ON tax_filing(period_year);
