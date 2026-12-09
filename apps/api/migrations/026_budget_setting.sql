-- 026_budget_setting.sql  (Budget-Planer-Einkommens-Override - Folge-Slice zu 025)
--
-- Persistiert das vom Nutzer manuell eingegebene Einkommens-Netto des Budget-Planers.
-- Bislang war dieses Override reiner lokaler UI-State (manualIncome) und ging bei Reload
-- verloren. Das Override wird wie die Budget-Items (025) in der Datenbank gespeichert.
--
-- SEMANTIK (keine zweite Wahrheit): manual_income IS NULL = "auto", d.h. das Kern-Netto des
-- Rechners bleibt die EINZIGE Default-Quelle. Erst ein gesetzter Wert ist ein bewusstes
-- Override des Nutzers (nettoVal = manual_income ?? kernNetto). Es gibt KEINEN Reverse-Write-back
-- in den Rechner und KEIN Sync auf die 4%-Regel - das Override speist nur die Budget-Anzeige.
-- Eine explizit getippte 0 ist ein gueltiges Override (manuell 0), NULL bleibt "auto" - die
-- bestehende Frontend-Unterscheidung (leeres Feld -> auto, "0" -> manuell 0) bleibt erhalten.
--
-- Singleton wie company_profile (013): genau EINE Zeile id='default' je DB-Instanz. Das
-- KV/PV-Auto-Item bleibt wie bisher abgeleitet + nicht persistiert (kein Bezug hier).

CREATE TABLE IF NOT EXISTS budget_setting (
    id            TEXT PRIMARY KEY NOT NULL CHECK (id = 'default'),  -- Singleton (NOT NULL: SQLite-PK erlaubt sonst mehrere NULLs)
    manual_income INTEGER CHECK (manual_income IS NULL OR manual_income >= 0),  -- NULL = auto (Kern-Netto), >=0 = Override
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at    TEXT
);

-- INSERT OR IGNORE: idempotent (wie CREATE TABLE IF NOT EXISTS). Seedet die Singleton-Zeile mit
-- manual_income=NULL ("auto") - so liest der GET-Pfad immer genau eine Zeile, ohne Sonder-Leerlogik.
-- Ein erneuter Lauf (Restore / _migrations-Reset) bricht nicht mit UNIQUE-Fehler ab.
INSERT OR IGNORE INTO budget_setting (id, manual_income) VALUES ('default', NULL);
