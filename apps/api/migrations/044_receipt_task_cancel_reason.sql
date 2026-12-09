-- 044_receipt_task_cancel_reason.sql
--
-- Operativer Storno-Grund fuer Beleg-Aufgaben. Der Grund bleibt bewusst
-- fachlicher Workflow-Kontext und erzeugt keine Belege oder Steuer-Kennziffern.

ALTER TABLE receipt_task ADD COLUMN cancel_reason TEXT;
