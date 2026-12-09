-- 025_budget_item.sql  (Budget-Planer-Items - B2 Slice 5, nativer Budget-Planer mit Backend-Persistenz)
--
-- Persistiert NUR die vom Nutzer eingegebenen Ausgaben-Zeilen des Budget-Planers. Das
-- KV/PV-Auto-Item (im Oracle die erste, mit auto:true markierte Zeile) ist eine aus dem
-- Kern-Rechner ABGELEITETE Groesse (kernResult.kv.gesMon) - es wird im Frontend VORANGESTELLT
-- und bewusst NICHT hier gespeichert. Fachregel A (Datenwahrheit): kein Persistieren
-- abgeleiteter Werte = keine zweite Wahrheit, die driftet, sobald sich der Kern aendert.
--
-- amount: ganze Euro / Monat (INTEGER) - byte-treu zum Oracle (parseInt der Ziffern, keine
-- Nachkommastellen). position: Anzeige-/Append-Reihenfolge (wie items.push im Oracle); es gibt
-- bewusst KEIN Reorder-Feature (das Oracle hat keines), die Spalte haelt nur die stabile Ordnung.
--
-- Seed: die 4 Default-Labels (Miete/Lebensmittel/Auto/Strom, amount 0) als ECHTE, loeschbare
-- Zeilen. Die sichtbare Liste = DB-Wahrheit (+ vorangestelltes KV/PV-Auto), keine
-- Sonder-Leerlogik im Frontend. Das KV/PV-Auto-Label ist hier bewusst NICHT enthalten.

CREATE TABLE IF NOT EXISTS budget_item (
    id         TEXT PRIMARY KEY,
    label      TEXT    NOT NULL,
    amount     INTEGER NOT NULL DEFAULT 0,
    position   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT,
    CHECK (amount >= 0)
);

CREATE INDEX IF NOT EXISTS idx_budget_item_position ON budget_item(position);

-- INSERT OR IGNORE: idempotent (wie CREATE TABLE/INDEX IF NOT EXISTS oben). Ein erneuter Lauf
-- auf eine DB mit bereits vorhandenen Seed-IDs (Restore / _migrations-Reset / manueller Re-Run)
-- bricht so nicht mit UNIQUE-Fehler ab und blockiert das Migrieren nicht.
INSERT OR IGNORE INTO budget_item (id, label, amount, position) VALUES
    ('bi-seed-miete',        'Miete',        0, 0),
    ('bi-seed-lebensmittel', 'Lebensmittel', 0, 1),
    ('bi-seed-auto',         'Auto',         0, 2),
    ('bi-seed-strom',        'Strom',        0, 3);
