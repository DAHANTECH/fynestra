CREATE TABLE IF NOT EXISTS finance_data_source (
    id              TEXT PRIMARY KEY,
    source_type     TEXT NOT NULL CHECK (source_type IN ('drive_pdf', 'drive_csv', 'drive_xls', 'bank_csv', 'db', 'manual')),
    source_label    TEXT NOT NULL,
    source_file     TEXT NOT NULL DEFAULT '',
    drive_file_id   TEXT NOT NULL DEFAULT '',
    period_start    TEXT,
    period_end      TEXT,
    data_domain     TEXT NOT NULL,
    confidence      TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
    import_status   TEXT NOT NULL CHECK (import_status IN ('ready', 'imported', 'needs_ocr', 'needs_review', 'blocked')),
    notes           TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT
);

CREATE INDEX IF NOT EXISTS idx_finance_data_source_domain_period
ON finance_data_source(data_domain, period_start, period_end);

-- Inhalt entfernt: installationsspezifische Daten
SELECT 1;
