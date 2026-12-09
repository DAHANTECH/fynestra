-- 030_breakeven_cost.sql  (BreakEven Phase 2 / Slice 2 - Persistenz der Kostenlisten)
--
-- Persistiert die vom Nutzer editierbaren Kostenlisten des nativen Break-Even-Moduls:
-- Firmen-Fixkosten (je Jahr m24/m25/m26) und private Ausgaben (amt/Monat). Loest die
-- bisherige localStorage-Haltung des Tool-Embeds ab (Fachregel: echte SQLite-
-- Persistenz, eigenstaendiges Modul; Praezedenz Budget-Planer 025/026).
--
-- BETRAEGE als REAL (Euro/Monat): byte-treu zur Tool-Eingabe (eFirm/ePriv nutzen
-- parseFloat, JS-Number = Float). active als 0/1, position fuer stabile Anzeige-/
-- Append-Reihenfolge (kein Reorder-Feature gefordert; haelt nur die Ordnung).
--
-- Die Tabellen starten leer. Kosten werden vom Nutzer erfasst oder aus seinen
-- konfigurierten Quellen importiert; eine Migration enthält keine Geschäftsdaten.
--
-- BEWUSST (noch) NICHT enthalten: once (manuell-einmalig, costJumps-Slice), ctrl
-- (Kostenart fuer Hebel-Slice), mkey/vst/last (Bindung an die statischen Referenzdaten
-- FIRM_MONTHLY/FIRM_INFO der Monatstabelle). Werden additiv ergaenzt, sobald der
-- jeweilige Feature-Slice sie braucht - keine spekulativen Spalten.

CREATE TABLE IF NOT EXISTS breakeven_firm_cost (
    id         TEXT    PRIMARY KEY,
    name       TEXT    NOT NULL,
    category   TEXT    NOT NULL DEFAULT '',
    m24        REAL    NOT NULL DEFAULT 0,
    m25        REAL    NOT NULL DEFAULT 0,
    m26        REAL    NOT NULL DEFAULT 0,
    active     INTEGER NOT NULL DEFAULT 1,
    position   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT,
    CHECK (m24 >= 0 AND m25 >= 0 AND m26 >= 0),
    CHECK (active IN (0, 1))
);

CREATE INDEX IF NOT EXISTS idx_breakeven_firm_position ON breakeven_firm_cost(position);

CREATE TABLE IF NOT EXISTS breakeven_priv_cost (
    id         TEXT    PRIMARY KEY,
    name       TEXT    NOT NULL,
    amt        REAL    NOT NULL DEFAULT 0,
    active     INTEGER NOT NULL DEFAULT 1,
    position   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT,
    CHECK (amt >= 0),
    CHECK (active IN (0, 1))
);

CREATE INDEX IF NOT EXISTS idx_breakeven_priv_position ON breakeven_priv_cost(position);
