-- 043_receipt_task_closed_at.sql
--
-- Gemeinsames Schliessdatum fuer geloeste oder stornierte Beleg-Aufgaben.
-- `resolved_at` bleibt als fachlicher Receipt-Link-Zeitpunkt erhalten; `closed_at`
-- erlaubt eine kompakte Arbeitsliste ueber offene, geloeste und stornierte Aufgaben.

ALTER TABLE receipt_task ADD COLUMN closed_at TEXT;

CREATE INDEX IF NOT EXISTS idx_receipt_task_closed_at ON receipt_task(closed_at);
