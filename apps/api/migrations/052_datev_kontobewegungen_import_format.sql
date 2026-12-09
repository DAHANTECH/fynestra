-- 052_datev_kontobewegungen_import_format.sql
--
-- Erlaubt DATEV-Kontobewegungen als eigenes Bankimport-Format in den
-- bestehenden Import-Entwuerfen. SQLite kann CHECK-Constraints nicht direkt
-- erweitern, daher werden die beiden Draft-Tabellen mit identischem Inhalt
-- neu aufgebaut.

ALTER TABLE tax_package_import_draft
RENAME TO tax_package_import_draft_old_046;

DROP INDEX IF EXISTS idx_tax_package_import_draft_created;
DROP INDEX IF EXISTS idx_tax_package_import_draft_source_year;
DROP INDEX IF EXISTS idx_tax_package_import_draft_row_draft;
DROP INDEX IF EXISTS idx_tax_package_import_draft_row_import_key;
DROP INDEX IF EXISTS idx_tax_package_import_draft_row_committed;

CREATE TABLE tax_package_import_draft (
    id              TEXT PRIMARY KEY,
    source          TEXT NOT NULL CHECK (source IN ('fyrst_csv')),
    filename        TEXT NOT NULL,
    file_sha256     TEXT NOT NULL,
    target_year     INTEGER CHECK (target_year BETWEEN 2000 AND 2100),
    format          TEXT NOT NULL CHECK (format IN ('fyrst_raw', 'fyrst_categorized', 'datev_kontobewegungen')),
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
    committed_at TEXT,
    committed_count INTEGER NOT NULL DEFAULT 0 CHECK (committed_count >= 0),
    commit_status TEXT CHECK (commit_status IS NULL OR commit_status IN ('committed', 'partial', 'noop')),
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

INSERT INTO tax_package_import_draft
  (id, source, filename, file_sha256, target_year, format, status,
   row_count, valid_count, importable_count, duplicate_count, error_count,
   total_inflow, total_outflow, covered_months_json, missing_months_json,
   out_of_year_count, committed_at, committed_count, commit_status, created_at)
SELECT
   id, source, filename, file_sha256, target_year, format, status,
   row_count, valid_count, importable_count, duplicate_count, error_count,
   total_inflow, total_outflow, covered_months_json, missing_months_json,
   out_of_year_count, committed_at, committed_count, commit_status, created_at
FROM tax_package_import_draft_old_046;

ALTER TABLE tax_package_import_draft_row
RENAME TO tax_package_import_draft_row_old_046;

CREATE TABLE tax_package_import_draft_row (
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
    committed_bank_transaction_id TEXT REFERENCES bank_transaction(id),
    committed_at TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(draft_id, row_no)
);

INSERT INTO tax_package_import_draft_row
  (id, draft_id, row_no, row_status, duplicate_scope, booking_date,
   year, month, direction, counterparty, purpose, amount, import_key,
   row_hash, error_message, committed_bank_transaction_id, committed_at, created_at)
SELECT
   id, draft_id, row_no, row_status, duplicate_scope, booking_date,
   year, month, direction, counterparty, purpose, amount, import_key,
   row_hash, error_message, committed_bank_transaction_id, committed_at, created_at
FROM tax_package_import_draft_row_old_046;

DROP TABLE tax_package_import_draft_row_old_046;
DROP TABLE tax_package_import_draft_old_046;

CREATE INDEX IF NOT EXISTS idx_tax_package_import_draft_created ON tax_package_import_draft(created_at);
CREATE INDEX IF NOT EXISTS idx_tax_package_import_draft_source_year ON tax_package_import_draft(source, target_year);
CREATE INDEX IF NOT EXISTS idx_tax_package_import_draft_row_draft ON tax_package_import_draft_row(draft_id, row_no);
CREATE INDEX IF NOT EXISTS idx_tax_package_import_draft_row_import_key ON tax_package_import_draft_row(import_key);
CREATE INDEX IF NOT EXISTS idx_tax_package_import_draft_row_committed
ON tax_package_import_draft_row(committed_bank_transaction_id);
