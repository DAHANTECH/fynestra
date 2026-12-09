-- 078_datev_backup_truth_layer.sql
--
-- Kanonischer DATEV-Backup-Wahrheitslayer fuer Konto-/Perioden-Salden,
-- BWA-Werte, Belegexport-Zeilen und Reconciliation-Logs.
-- Jede importierte Zahl traegt source_id + Dateipfad/SHA ueber datev_import_source.

CREATE TABLE IF NOT EXISTS datev_import_source (
    id              TEXT PRIMARY KEY,
    source_path     TEXT NOT NULL UNIQUE,
    source_name     TEXT NOT NULL,
    source_kind     TEXT NOT NULL CHECK (source_kind IN ('susa_csv', 'bwa_xls_html', 'bwa_pdf', 'ustva_pdf', 'opos_pdf', 'sachkonto_pdf', 'belegexport_csv')),
    file_sha256     TEXT NOT NULL,
    period_year     INTEGER CHECK (period_year IS NULL OR period_year BETWEEN 2000 AND 2100),
    period_month    INTEGER CHECK (period_month IS NULL OR period_month BETWEEN 1 AND 12),
    period_start    TEXT,
    period_end      TEXT,
    confidence      TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
    import_status   TEXT NOT NULL CHECK (import_status IN ('imported', 'needs_review', 'blocked')),
    notes           TEXT NOT NULL DEFAULT '',
    imported_at     TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT
);

CREATE INDEX IF NOT EXISTS idx_datev_import_source_kind_period
ON datev_import_source(source_kind, period_year, period_month);

CREATE TABLE IF NOT EXISTS datev_account_period_balance (
    id              TEXT PRIMARY KEY,
    source_id       TEXT NOT NULL REFERENCES datev_import_source(id) ON DELETE CASCADE,
    account_number  TEXT NOT NULL,
    account_name    TEXT NOT NULL DEFAULT '',
    period_year     INTEGER NOT NULL CHECK (period_year BETWEEN 2000 AND 2100),
    period_month    INTEGER NOT NULL CHECK (period_month BETWEEN 1 AND 12),
    eb_soll         REAL,
    eb_haben        REAL,
    period_soll     REAL,
    period_haben    REAL,
    ytd_soll        REAL,
    ytd_haben       REAL,
    saldo_soll      REAL,
    saldo_haben     REAL,
    signed_saldo    REAL,
    provenance_json TEXT NOT NULL DEFAULT '{}',
    imported_at     TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT,
    UNIQUE(source_id, account_number)
);

CREATE INDEX IF NOT EXISTS idx_datev_account_period_balance_account_period
ON datev_account_period_balance(account_number, period_year, period_month);

CREATE TABLE IF NOT EXISTS datev_bwa_period_statement (
    id                       TEXT PRIMARY KEY,
    source_id                TEXT NOT NULL REFERENCES datev_import_source(id) ON DELETE CASCADE,
    statement_kind           TEXT NOT NULL CHECK (statement_kind IN ('annual', 'monthly', 'ytd')),
    year                     INTEGER NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    month                    INTEGER CHECK (month IS NULL OR month BETWEEN 1 AND 12),
    income_total             REAL,
    business_expenses_total  REAL,
    preliminary_result       REAL,
    sum_revenue              REAL,
    sum_costs                REAL,
    confidence               TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
    provenance_json          TEXT NOT NULL DEFAULT '{}',
    imported_at              TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at               TEXT,
    UNIQUE(source_id, statement_kind, year, month)
);

CREATE INDEX IF NOT EXISTS idx_datev_bwa_period_statement_year_month
ON datev_bwa_period_statement(year, month, statement_kind);

CREATE TABLE IF NOT EXISTS datev_document_export_row (
    id                  TEXT PRIMARY KEY,
    source_id           TEXT NOT NULL REFERENCES datev_import_source(id) ON DELETE CASCADE,
    row_no              INTEGER NOT NULL CHECK (row_no >= 1),
    beleg_id            TEXT NOT NULL DEFAULT '',
    belegart            TEXT NOT NULL DEFAULT '',
    partner_name        TEXT NOT NULL DEFAULT '',
    invoice_number      TEXT NOT NULL DEFAULT '',
    invoice_date        TEXT,
    amount              REAL,
    currency            TEXT NOT NULL DEFAULT '',
    account_number      TEXT NOT NULL DEFAULT '',
    account_name        TEXT NOT NULL DEFAULT '',
    tax_percent         REAL,
    document_type       TEXT NOT NULL DEFAULT '',
    booking_text        TEXT NOT NULL DEFAULT '',
    paid_status         TEXT NOT NULL DEFAULT '',
    due_date            TEXT,
    storage_location    TEXT NOT NULL DEFAULT '',
    raw_json            TEXT NOT NULL DEFAULT '{}',
    imported_at         TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT,
    UNIQUE(source_id, row_no)
);

CREATE INDEX IF NOT EXISTS idx_datev_document_export_row_beleg_id
ON datev_document_export_row(beleg_id);

CREATE TABLE IF NOT EXISTS datev_reconciliation_log (
    id                  TEXT PRIMARY KEY,
    run_id              TEXT NOT NULL,
    year                INTEGER NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    check_name          TEXT NOT NULL,
    datev_value         REAL,
    comparison_value    REAL,
    delta               REAL,
    tolerance           REAL NOT NULL DEFAULT 1.0,
    status              TEXT NOT NULL CHECK (status IN ('pass', 'delta', 'needs_review', 'blocked')),
    notes               TEXT NOT NULL DEFAULT '',
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(run_id, year, check_name)
);

CREATE INDEX IF NOT EXISTS idx_datev_reconciliation_log_run
ON datev_reconciliation_log(run_id, year, status);
