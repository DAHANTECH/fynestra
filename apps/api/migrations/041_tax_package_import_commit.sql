-- 041_tax_package_import_commit.sql
--
-- Erlaubt die kontrollierte Uebernahme eines validierten FYRST-Import-Entwurfs
-- in echte bank_transaction-Rohbuchungen. Die Erweiterung bleibt lokal-first:
-- Es werden KEINE Expenses, KEINE Belege und KEINE Steuer-Kennziffern geschrieben.

ALTER TABLE bank_transaction
ADD COLUMN direction TEXT CHECK (direction IS NULL OR direction IN ('inflow', 'outflow'));

ALTER TABLE tax_package_import_draft
ADD COLUMN committed_at TEXT;

ALTER TABLE tax_package_import_draft
ADD COLUMN committed_count INTEGER NOT NULL DEFAULT 0 CHECK (committed_count >= 0);

ALTER TABLE tax_package_import_draft
ADD COLUMN commit_status TEXT CHECK (commit_status IS NULL OR commit_status IN ('committed', 'partial', 'noop'));

ALTER TABLE tax_package_import_draft_row
ADD COLUMN committed_bank_transaction_id TEXT REFERENCES bank_transaction(id);

ALTER TABLE tax_package_import_draft_row
ADD COLUMN committed_at TEXT;

CREATE INDEX IF NOT EXISTS idx_tax_package_import_draft_row_committed
ON tax_package_import_draft_row(committed_bank_transaction_id);
