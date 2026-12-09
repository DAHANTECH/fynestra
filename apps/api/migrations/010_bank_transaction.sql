-- 010_bank_transaction.sql
-- Etabliert bank_transaction (reine Bankbewegungen) in v2 mit vollem Schema.
--
-- Vereinheitlicht die Banktabelle und das Fremdschlüsselziel in v2.
-- Voraussetzung ist ein leerer Stub ohne verweisende Kindzeilen; Geschäftsdaten
-- werden hier nicht aus der Legacy-Datenbank übernommen.
DROP TABLE IF EXISTS bank_transaction;

CREATE TABLE bank_transaction (
    id             TEXT PRIMARY KEY,
    date           TEXT NOT NULL,
    month          INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    year           INTEGER NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    counterparty   TEXT NOT NULL DEFAULT '',
    purpose        TEXT NOT NULL DEFAULT '',
    amount         REAL NOT NULL CHECK (amount >= 0),
    vendor_id      TEXT REFERENCES vendor(id),          -- NULL = ungematchte Buchung
    expense_id     TEXT REFERENCES expense(id),         -- NULL = noch nicht als Expense gebucht
    status         TEXT NOT NULL DEFAULT 'unmatched'
                   CHECK (status IN ('matched', 'unmatched', 'ignored')),
    source_file    TEXT NOT NULL DEFAULT '',
    import_key     TEXT UNIQUE,
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX idx_bt_status ON bank_transaction(status);
CREATE INDEX idx_bt_year   ON bank_transaction(year);
CREATE INDEX idx_bt_vendor ON bank_transaction(vendor_id);
CREATE INDEX idx_bt_date   ON bank_transaction(date);
