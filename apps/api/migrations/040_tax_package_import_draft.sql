-- 040_tax_package_import_draft.sql
--
-- Persistiert lokal-first Import-Entwuerfe fuer Steuerpaket-Quellen.
-- Diese Tabellen schreiben bewusst KEINE echten Buchungen, KEINE Belege und
-- KEINE Steuer-Kennziffern. Sie halten nur Upload-Validierung, Vorschau,
-- Monatsabdeckung und Dublettenstatus fest.

CREATE TABLE IF NOT EXISTS tax_package_import_draft (
    id              TEXT PRIMARY KEY,
    source          TEXT NOT NULL CHECK (source IN ('fyrst_csv')),
    filename        TEXT NOT NULL,
    file_sha256     TEXT NOT NULL,
    target_year     INTEGER CHECK (target_year BETWEEN 2000 AND 2100),
    format          TEXT NOT NULL CHECK (format IN ('fyrst_raw', 'fyrst_categorized')),
    status          TEXT NOT NULL CHECK (status IN ('validated', 'has_errors', 'invalid')),
    row_count       INTEGER NOT NULL DEFAULT 0 CHECK (row_count >= 0),
    valid_count     INTEGER NOT NULL DEFAULT 0 CHECK (valid_count >= 0),
    importable_count INTEGER NOT NULL DEFAULT 0 CHECK (importable_count >= 0),
    duplicate_count INTEGER NOT NULL DEFAULT 0 CHECK (duplicate_count >= 0),
    error_count     INTEGER NOT NULL DEFAULT 0 CHECK (error_count >= 0),
    total_inflow    REAL NOT NULL DEFAULT 0 CHECK (total_inflow >= 0),
    total_outflow   REAL NOT NULL DEFAULT 0 CHECK (total_outflow >= 0),
    covered_months_json TEXT NOT NULL DEFAULT '[]',
    missing_months_json TEXT NOT NULL DEFAULT '[]',
    out_of_year_count INTEGER NOT NULL DEFAULT 0 CHECK (out_of_year_count >= 0),
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS tax_package_import_draft_row (
    id              TEXT PRIMARY KEY,
    draft_id        TEXT NOT NULL REFERENCES tax_package_import_draft(id) ON DELETE CASCADE,
    row_no          INTEGER NOT NULL CHECK (row_no >= 1),
    row_status      TEXT NOT NULL CHECK (row_status IN ('valid', 'error')),
    duplicate_scope TEXT NOT NULL DEFAULT 'none'
                    CHECK (duplicate_scope IN ('none', 'existing_booking', 'existing_draft', 'batch', 'out_of_year', 'not_applicable')),
    booking_date    TEXT,
    year            INTEGER,
    month           INTEGER CHECK (month IS NULL OR month BETWEEN 1 AND 12),
    direction       TEXT CHECK (direction IS NULL OR direction IN ('inflow', 'outflow')),
    counterparty    TEXT NOT NULL DEFAULT '',
    purpose         TEXT NOT NULL DEFAULT '',
    amount          REAL CHECK (amount IS NULL OR amount >= 0),
    import_key      TEXT,
    row_hash        TEXT,
    error_message   TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(draft_id, row_no)
);

CREATE INDEX IF NOT EXISTS idx_tax_package_import_draft_created ON tax_package_import_draft(created_at);
CREATE INDEX IF NOT EXISTS idx_tax_package_import_draft_source_year ON tax_package_import_draft(source, target_year);
CREATE INDEX IF NOT EXISTS idx_tax_package_import_draft_row_draft ON tax_package_import_draft_row(draft_id, row_no);
CREATE INDEX IF NOT EXISTS idx_tax_package_import_draft_row_import_key ON tax_package_import_draft_row(import_key);
