-- 053_finance_account_balance.sql
--
-- Persistiert echte Konto-Endsalden aus Bankexporten. Bankbewegungen allein
-- enthalten keinen Kontostand; diese Tabelle trennt belegte Salden sauber von
-- abgeleiteten Periodenbewegungen.

CREATE TABLE IF NOT EXISTS finance_account_balance (
    id              TEXT PRIMARY KEY,
    account_label   TEXT NOT NULL,
    account_number  TEXT NOT NULL DEFAULT '',
    iban            TEXT NOT NULL DEFAULT '',
    currency        TEXT NOT NULL DEFAULT 'EUR',
    period_start    TEXT NOT NULL,
    period_end      TEXT NOT NULL,
    balance_date    TEXT NOT NULL,
    balance         REAL NOT NULL,
    source_file     TEXT NOT NULL,
    import_key      TEXT NOT NULL UNIQUE,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_finance_account_balance_period
ON finance_account_balance(period_end, balance_date);
