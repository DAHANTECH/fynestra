-- 047_receipt_upload_metadata.sql
--
-- Serverseitige Dubletten-Wahrheit fuer Belegdateien plus persistierte
-- Upload-Ereignisse fuer die Belege-Zentrale.

ALTER TABLE receipt ADD COLUMN file_sha256 TEXT
    CHECK (file_sha256 IS NULL OR length(file_sha256) = 64);

ALTER TABLE receipt ADD COLUMN source_external_id TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_receipt_file_sha256_unique
    ON receipt(file_sha256)
    WHERE file_sha256 IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_receipt_source_external_id_unique
    ON receipt(source_external_id)
    WHERE source_external_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS document_upload_event (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('fyrst_csv_upload', 'receipt_inbox_upload')),
    source TEXT NOT NULL CHECK (source IN ('fyrst_csv', 'receipt_inbox', 'google_drive_import')),
    filename TEXT,
    file_sha256 TEXT CHECK (file_sha256 IS NULL OR length(file_sha256) = 64),
    document_type TEXT CHECK (
        document_type IS NULL
        OR document_type IN ('rechnungseingang', 'rechnungsausgang', 'sonstige', 'kasse')
    ),
    item_count INTEGER NOT NULL DEFAULT 0 CHECK (item_count >= 0),
    created_count INTEGER NOT NULL DEFAULT 0 CHECK (created_count >= 0),
    duplicate_count INTEGER NOT NULL DEFAULT 0 CHECK (duplicate_count >= 0),
    rejected_count INTEGER NOT NULL DEFAULT 0 CHECK (rejected_count >= 0),
    occurred_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_document_upload_event_source_time
    ON document_upload_event(source, occurred_at);

CREATE INDEX IF NOT EXISTS idx_document_upload_event_kind_time
    ON document_upload_event(kind, occurred_at);
