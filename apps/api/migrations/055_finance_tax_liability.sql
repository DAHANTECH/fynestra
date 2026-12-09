CREATE TABLE IF NOT EXISTS finance_tax_liability (
    id              TEXT PRIMARY KEY,
    tax_year        INTEGER NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ('est', 'gewst', 'soli', 'other_tax')),
    period_label    TEXT NOT NULL,
    period_month    INTEGER,
    period_quarter  INTEGER,
    due_date        TEXT,
    amount          REAL NOT NULL,
    credited_amount REAL NOT NULL DEFAULT 0,
    source_label    TEXT NOT NULL,
    source_file     TEXT NOT NULL DEFAULT '',
    confidence      TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
    notes           TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT
);

CREATE INDEX IF NOT EXISTS idx_finance_tax_liability_year_kind
ON finance_tax_liability(tax_year, kind);

-- Inhalt entfernt: installationsspezifische Daten
SELECT 1;
