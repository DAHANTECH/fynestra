-- 079_datev_annual_authority_statement.sql
--
-- Autoritativer Jahres-Faktenlayer fuer abgeschlossene Jahre.
-- Rangfolge: StB-Gewinnermittlung/EUER > GewSt-Quercheck > DATEV-BWA-Fallback.
-- BWA-Werte bleiben in datev_bwa_period_statement; diese Tabelle enthaelt nur
-- unabhaengige bzw. hoeherrangige Jahresquellen mit Provenienz.

CREATE TABLE IF NOT EXISTS datev_annual_authority_statement (
    id                       TEXT PRIMARY KEY,
    year                     INTEGER NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    source_kind              TEXT NOT NULL CHECK (source_kind IN ('stb_euer', 'gewst_check')),
    authority_rank           INTEGER NOT NULL CHECK (authority_rank BETWEEN 1 AND 99),
    finality                 TEXT NOT NULL CHECK (finality IN ('final', 'cross_check')),
    source_label             TEXT NOT NULL,
    source_file              TEXT NOT NULL,
    period_start             TEXT NOT NULL,
    period_end               TEXT NOT NULL,
    confidence               TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
    income_total             REAL,
    business_expenses_total  REAL,
    preliminary_result       REAL NOT NULL,
    notes                    TEXT NOT NULL DEFAULT '',
    provenance_json          TEXT NOT NULL DEFAULT '{}',
    imported_at              TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at               TEXT,
    UNIQUE(year, source_kind, source_file)
);

CREATE INDEX IF NOT EXISTS idx_datev_annual_authority_statement_year_rank
ON datev_annual_authority_statement(year, authority_rank, confidence);
