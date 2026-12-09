-- Phase 5F: expense-Tabelle in v2
--
-- Beziehungen:
--   vendor_id   NOT NULL → vendor(id) ON DELETE RESTRICT
--   category_id nullable → category(id)
--   receipt_id  nullable TEXT ohne FK-Constraint (Phase 5G)
--
-- Bewusst nicht migriert:
--   amount_brutto  (0/103 gefüllt in Legacy — nie genutzt)
--   is_override    (immer 0 in Legacy-Daten — kein Mehrwert)
--   source         (immer 'import' — kein Mehrwert)
--
-- receipt_id: Feld ist vorbereitet, FK kommt in Phase 5G wenn Receipt-Expense-Link
-- semantisch definiert ist (aktuell: Verknüpfung über Freitext-notes, nicht strukturiert).

CREATE TABLE IF NOT EXISTS expense (
    id           TEXT PRIMARY KEY,
    vendor_id    TEXT NOT NULL REFERENCES vendor(id) ON DELETE RESTRICT,
    category_id  TEXT REFERENCES category(id),
    amount_netto REAL NOT NULL CHECK (amount_netto >= 0),
    vat_rate     REAL NOT NULL DEFAULT 0.19
                 CHECK (vat_rate >= 0 AND vat_rate <= 1),
    date         TEXT NOT NULL,
    month        INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    year         INTEGER NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    receipt_id   TEXT,
    notes        TEXT,
    import_key   TEXT UNIQUE,
    legacy_id    TEXT UNIQUE,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_expense_vendor   ON expense(vendor_id);
CREATE INDEX IF NOT EXISTS idx_expense_category ON expense(category_id);
CREATE INDEX IF NOT EXISTS idx_expense_year     ON expense(year);
CREATE INDEX IF NOT EXISTS idx_expense_year_mon ON expense(year, month);
