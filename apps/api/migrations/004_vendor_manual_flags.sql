-- Phase 5C Review-Fix: Manual-Flags für Vendor-Preise und Rhythmen
--
-- Problem: v2 speichert nur den effektiven Wert (COALESCE aufgelöst).
-- Dadurch ist nicht mehr unterscheidbar ob ein Wert aus einem CSV-Import
-- stammt oder manuell gesetzt/überschrieben wurde (has_override in Legacy).
--
-- Fix: zwei Boolean-Flags die beim Migrationsschritt gesetzt werden.
-- price_is_manual=1: price_netto wurde aus price_override übernommen (Override aktiv)
-- rhythm_is_manual=1: rhythm wurde aus rhythm_override übernommen (Override aktiv)
--
-- ALTER TABLE ADD COLUMN ist in SQLite für NOT NULL DEFAULT erlaubt (kein CHECK).
-- Eine explizite CHECK-Constraint käme erst bei Tabellen-Neuerstellung.

ALTER TABLE vendor ADD COLUMN price_is_manual  INTEGER NOT NULL DEFAULT 0;
ALTER TABLE vendor ADD COLUMN rhythm_is_manual INTEGER NOT NULL DEFAULT 0;
