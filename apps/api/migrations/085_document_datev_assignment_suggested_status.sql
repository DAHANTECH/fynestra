-- 085_document_datev_assignment_suggested_status.sql
--
-- Bewahrt den urspruenglichen Matcher-Status, wenn der persistente
-- Arbeitslistenstatus aus Kompatibilitaetsgruenden auf einen kanonischen
-- Status normalisiert werden muss. Keine Buchungen, Belege oder Steuer-KZ.

ALTER TABLE document_datev_assignment_work_item
ADD COLUMN suggested_status TEXT;
