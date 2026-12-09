-- 080_ustva_authority.sql
--
-- Autoritativer UStVA-Faktenlayer fuer eingereichte Voranmeldungen.
-- Rangfolge im Steuerpaket: ustva_authority (eingereicht/final) > live tax_report_repo.
-- Offene Perioden bleiben unveraendert im live tax_report_repo-Pfad.

CREATE TABLE IF NOT EXISTS ustva_authority (
    id                       TEXT PRIMARY KEY,
    period_label             TEXT NOT NULL,
    period_year              INTEGER NOT NULL CHECK (period_year BETWEEN 2000 AND 2100),
    period_kind              TEXT NOT NULL CHECK (period_kind IN ('month', 'quarter')),
    period_month             INTEGER CHECK (period_month IS NULL OR period_month BETWEEN 1 AND 12),
    period_quarter           INTEGER CHECK (period_quarter IS NULL OR period_quarter BETWEEN 1 AND 4),
    period_start             TEXT NOT NULL,
    period_end               TEXT NOT NULL,
    source_kind              TEXT NOT NULL CHECK (source_kind IN ('ustva_filed')),
    finality                 TEXT NOT NULL CHECK (finality IN ('final')),
    source_label             TEXT NOT NULL,
    source_file              TEXT NOT NULL,
    source_sha256            TEXT NOT NULL,
    filed_at                 TEXT,
    confidence               TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
    owner_verified           INTEGER NOT NULL DEFAULT 0 CHECK (owner_verified IN (0, 1)),
    kz81_base                REAL,
    kz81_tax                 REAL,
    kz37_summe_ust           REAL,
    kz66_vorsteuer           REAL,
    kz61                     REAL,
    kz67                     REAL,
    kz83_zahllast            REAL,
    kz43_base                REAL,
    kz89_base                REAL,
    kz89_tax                 REAL,
    kz84_base                REAL,
    kz84_tax                 REAL,
    kz45_base                REAL,
    kz60_base                REAL,
    kz62_vorsteuer           REAL,
    provenance_json          TEXT NOT NULL DEFAULT '{}',
    imported_at              TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at               TEXT,
    UNIQUE(period_label, source_kind, source_file)
);

CREATE INDEX IF NOT EXISTS idx_ustva_authority_period_rank
ON ustva_authority(
    period_label,
    finality,
    CASE confidence WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
    imported_at DESC
);

CREATE INDEX IF NOT EXISTS idx_ustva_authority_year_quarter
ON ustva_authority(period_year, period_quarter, finality);
