-- 017_audit_log.sql  (G1e - GoBD-Engine als Aenderungsprotokoll)
-- Fachregel (ADR-015): voller Editier-Workflow + Abgabe ueber Steuerberaterin
-- -> KEINE harte Festschreibungs-Schreibsperre auf den Geschaeftsdaten. Stattdessen
-- lueckenlose Nachvollziehbarkeit: jede relevante Aenderung wird hier protokolliert.
--
-- Das Append-only (Unveraenderbarkeit) gilt fuer das LOG SELBST - es ist
-- manipulationssicher (UPDATE/DELETE per Trigger geblockt), waehrend die Belege/
-- Buchungen editierbar bleiben. Das erfuellt den GoBD-Geist (Nachvollziehbarkeit)
-- ohne eine harte Bearbeitungssperre. Eine Festschreibung
-- (is_locked-Sperre) bleibt optional/spaeter, falls echte Selbsteinreichung kommt.
--
-- Das Schreiben von audit_log-Eintraegen aus den Schreibpfaden (Repo-Hooks) ist
-- Anwendungslogik der Modul-Slices (G2) - hier nur Tabelle + Append-only-Backstop.

CREATE TABLE audit_log (
    id          TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,                    -- z.B. 'belegtransaktion', 'fixed_asset_afa'
    entity_id   TEXT NOT NULL,
    action      TEXT NOT NULL CHECK (action IN ('create', 'update', 'storno', 'festschreiben', 'tombstone')),
    changed_at  TEXT NOT NULL DEFAULT (datetime('now')),
    actor       TEXT,                             -- nullable bis Auth existiert
    before_json TEXT,
    after_json  TEXT,
    reason      TEXT,
    reversal_of TEXT REFERENCES audit_log(id)     -- Korrektur-/Storno-Lifecycle (§153 AO)
);
CREATE INDEX idx_audit_entity ON audit_log(entity_type, entity_id);
CREATE INDEX idx_audit_changed_at ON audit_log(changed_at);

-- Append-only-Backstop: das Protokoll selbst ist unveraenderbar (manipulationssicher).
CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log ist append-only (UPDATE nicht erlaubt)');
END;

CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log ist append-only (DELETE nicht erlaubt)');
END;

-- Schliesst die INSERT-OR-REPLACE-Luecke: SQLite feuert den BEFORE-DELETE-Trigger bei
-- REPLACE nur mit aktivem recursive_triggers (hier nicht gesetzt). Ein BEFORE-INSERT-
-- Guard greift, weil die zu ueberschreibende Zeile zum INSERT-Zeitpunkt noch existiert.
-- RAISE(IGNORE) (nicht ABORT): bei bestehender id wird die EINZELNE Zeile verworfen, OHNE
-- das Statement abzubrechen. Damit bleibt INSERT OR IGNORE idempotent (Seed mehrfach
-- ausfuehrbar), waehrend INSERT OR REPLACE den Bestand NICHT ueberschreibt (Original bleibt).
CREATE TRIGGER audit_log_no_overwrite BEFORE INSERT ON audit_log
WHEN EXISTS (SELECT 1 FROM audit_log WHERE id = NEW.id)
BEGIN
    SELECT RAISE(IGNORE);
END;
