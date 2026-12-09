-- 042_receipt_task.sql
--
-- Operative Klaerfaelle fuer fehlende Belege im Steuerpaket.
-- Eine receipt_task ist KEIN Beleg und keine Steuer-Kennziffer. Sie dokumentiert
-- nur, dass fuer eine bestehende Expense ein Beleg nachgereicht oder gesucht werden
-- muss. Der FYRST-Klaerfall verschwindet erst, wenn expense.receipt_id auf einen
-- echten receipt-Datensatz zeigt.

CREATE TABLE IF NOT EXISTS receipt_task (
    id                  TEXT PRIMARY KEY,
    source              TEXT NOT NULL CHECK (source IN ('fyrst_matching')),
    bank_transaction_id TEXT REFERENCES bank_transaction(id) ON DELETE SET NULL,
    expense_id          TEXT NOT NULL REFERENCES expense(id) ON DELETE RESTRICT,
    vendor_id           TEXT REFERENCES vendor(id) ON DELETE RESTRICT,
    status              TEXT NOT NULL DEFAULT 'open'
                        CHECK (status IN ('open', 'resolved', 'cancelled')),
    note                TEXT,
    resolved_receipt_id TEXT REFERENCES receipt(id) ON DELETE SET NULL,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    resolved_at         TEXT
);

CREATE INDEX IF NOT EXISTS idx_receipt_task_status ON receipt_task(status);
CREATE INDEX IF NOT EXISTS idx_receipt_task_expense ON receipt_task(expense_id, status);
CREATE INDEX IF NOT EXISTS idx_receipt_task_bank ON receipt_task(bank_transaction_id);
