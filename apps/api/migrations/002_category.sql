-- Phase 5C: category-Tabelle in v2
-- Identisches Schema zur Legacy-DB.
-- category muss vor vendor existieren damit vendor.category_id FK greift.

CREATE TABLE IF NOT EXISTS category (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    cost_type    TEXT NOT NULL
                 CHECK (cost_type IN ('BETRIEBSAUSG', 'PRIVATAUSG', 'GEMISCHT')),
    tax_relevant INTEGER NOT NULL DEFAULT 1 CHECK (tax_relevant IN (0, 1)),
    sort_order   INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_category_cost_type ON category(cost_type);
