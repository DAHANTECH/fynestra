-- 048_document_upload_event_scope.sql
--
-- Kompakte, echte Statusdaten fuer die Belege-Zentrale:
-- FYRST-Zeitraum aus Importdaten und lokaler Drive-Inbox-Scan-Pfad.

ALTER TABLE document_upload_event ADD COLUMN period_start TEXT
    CHECK (period_start IS NULL OR length(period_start) = 10);

ALTER TABLE document_upload_event ADD COLUMN period_end TEXT
    CHECK (period_end IS NULL OR length(period_end) = 10);

ALTER TABLE document_upload_event ADD COLUMN scan_path TEXT;
