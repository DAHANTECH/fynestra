-- 086_document_datev_assignment_feedback_integrity.sql
--
-- Haertet die persistierte DATEV-Zuordnungs-Arbeitsliste:
-- - invalide CSV-Zeilen bleiben nach dem Speichern zaehlbar
-- - pro Arbeitslistenposition gibt es genau einen Feedback-Stand

ALTER TABLE document_datev_assignment_bank_row ADD COLUMN error_message TEXT;

ALTER TABLE document_datev_assignment_receipt_row ADD COLUMN error_message TEXT;

DELETE FROM document_datev_assignment_feedback
WHERE id NOT IN (
    SELECT keep.id
    FROM document_datev_assignment_feedback keep
    WHERE keep.id = (
        SELECT latest.id
        FROM document_datev_assignment_feedback latest
        WHERE latest.work_item_id = keep.work_item_id
        ORDER BY latest.updated_at DESC, latest.rowid DESC
        LIMIT 1
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_document_datev_assignment_feedback_unique_work_item
    ON document_datev_assignment_feedback(work_item_id);
