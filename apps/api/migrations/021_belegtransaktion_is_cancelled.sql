-- 021_belegtransaktion_is_cancelled.sql  (Stornierte Belege aus der Steuerbasis nehmen)
--
-- LexOffice fuehrt stornierte Belege als status=voided. Diese landeten beim Import als
-- normale belegtransaktion und würden Ausgaben/Vorsteuer fälschlich erhöhen.
-- Stornierte Rechnungen dürfen NICHT in die
-- Steuer-/Vorsteuerbasis - aber NICHT geloescht werden (GoBD-Nachvollziehbarkeit).
--
-- Loesung: ein strukturiertes Markierungsfeld statt notes-Freitext-Parsing in Reports
-- (das waere eine zweite Wahrheit). Reports/UStVA/Klassifikation filtern is_cancelled=0.
-- Backfill aus notes erfolgt separat per scripts/backfill_is_cancelled.py (idempotent,
-- mit Backup/Audit) - die Migration legt nur additiv das Feld an (Default 0 = nicht storniert).
--
-- Additiv (ADD COLUMN, NOT NULL DEFAULT 0) - keine Tabellen-Neuanlage, keine Datenmigration.

ALTER TABLE belegtransaktion ADD COLUMN is_cancelled INTEGER NOT NULL DEFAULT 0
    CHECK (is_cancelled IN (0, 1));

CREATE INDEX IF NOT EXISTS idx_bt2_is_cancelled ON belegtransaktion(is_cancelled);
