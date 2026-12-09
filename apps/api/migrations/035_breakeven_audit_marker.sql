-- 035_breakeven_audit_marker.sql  (Kostenabgleich, einmalig je Version)
--
-- Eigene Marker-Tabelle für den Kostenabgleich (POST /breakeven/firm-costs/audit-sync):
-- Übernimmt aktualisierte Lieferantenwerte und neue Posten in bestehende
-- Datenbanken (der normale Seed greift nur bei leerer Tabelle). Der PRIMARY KEY macht den Sync je
-- Version zu einem ONE-SHOT: ist die Version schon vermerkt (Sync gelaufen ODER frischer Seed/Reset
-- = bereits Audit-Version), passiert nichts mehr - so wird eine vom Nutzer geloeschte Audit-Zeile
-- NICHT wieder auferweckt.
--
-- BEWUSST GETRENNT von breakeven_seed_marker: dort begrenzt CHECK(list IN ('firm','priv')) die Werte;
-- Audit-Versionen ('audit-2026-06', ...) gehoeren nicht in diese Domaene. Additiv + idempotent
-- (laeuft genau einmal ueber den _migrations-Runner).
CREATE TABLE IF NOT EXISTS breakeven_audit_marker (
    version    TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT (datetime('now'))
);
