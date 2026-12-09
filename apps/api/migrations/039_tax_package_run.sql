-- 039_tax_package_run.sql
--
-- Persistiert den Arbeitsstatus eines vorbereiteten Steuerpakets. Die Steuerwerte
-- selbst bleiben weiter in tax_report/vat_ledger berechnet; diese Tabelle speichert
-- nur Workflow-Metadaten: Pakettyp, Zeitraum, Status, Referenzen und Notiz.

CREATE TABLE IF NOT EXISTS tax_package_run (
    id              TEXT PRIMARY KEY,
    package_key     TEXT NOT NULL UNIQUE,
    package_type    TEXT NOT NULL CHECK (package_type IN (
        'de_paket', 'de_ustva', 'at_uva', 'oss', 'jahresabschluss'
    )),
    country         TEXT NOT NULL CHECK (country IN ('DE', 'AT', 'EU')),
    period_year     INTEGER NOT NULL,
    period_kind     TEXT NOT NULL CHECK (period_kind IN ('monat', 'quartal', 'jahr')),
    period_index    INTEGER NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('prepared', 'submitted', 'paid')),
    prepared_at     TEXT,
    submitted_at    TEXT,
    paid_at         TEXT,
    package_ref     TEXT,
    protocol_ref    TEXT,
    note            TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT,
    CHECK (
        (package_type IN ('de_paket', 'de_ustva') AND (
            (period_kind = 'monat' AND period_index BETWEEN 1 AND 12)
            OR (period_kind = 'quartal' AND period_index BETWEEN 1 AND 4)
        ))
        OR (package_type IN ('at_uva', 'oss') AND period_kind = 'quartal' AND period_index BETWEEN 1 AND 4)
        OR (package_type = 'jahresabschluss' AND period_kind = 'jahr' AND period_index = 1)
    )
);

CREATE INDEX IF NOT EXISTS idx_tax_package_run_year ON tax_package_run(period_year);
CREATE INDEX IF NOT EXISTS idx_tax_package_run_type_year ON tax_package_run(package_type, period_year);
