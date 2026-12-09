CREATE TABLE IF NOT EXISTS finance_annual_statement (
    year                    INTEGER PRIMARY KEY,
    statement_type          TEXT NOT NULL CHECK (statement_type IN ('euer', 'bwa')),
    source_label            TEXT NOT NULL,
    source_file             TEXT NOT NULL,
    confidence              TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
    income_total            REAL NOT NULL,
    business_expenses_total REAL NOT NULL,
    preliminary_result      REAL NOT NULL,
    notes                   TEXT NOT NULL DEFAULT '',
    created_at              TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at              TEXT
);

-- Inhalt entfernt: installationsspezifische Daten
SELECT 1;
