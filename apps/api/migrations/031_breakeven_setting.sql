-- 031_breakeven_setting.sql  (BreakEven Phase 2 / Slice 4 - persistente Rechner-Parameter)
--
-- Singleton-Tabelle (id='default', wie company_profile/budget_setting) fuer die
-- break-even-SPEZIFISCHEN Planungs-Parameter des nativen Rechners. Loest die
-- localStorage-Haltung dieser Werte im Tool-Embed ab.
--
-- DATENWAHRHEIT (Fachregel Hybrid): Hebesatz und GewSt-an/aus werden NICHT hier
-- dupliziert - sie liegen kanonisch in company_profile (gewst_hebesatz / gewst_active) und
-- werden vom Frontend von dort gelesen. Hier stehen nur Parameter, die es sonst nirgends
-- gibt: Marge, Wunsch-Monatsnetto, Ehegattensplitting, Kinderzahl (KV/PV + Splitting),
-- Kirchensteuersatz, Soli-Schalter, USt-Satz + USt-Anzeigemodus.
--
-- Defaults byte-treu zu den Tool-Defaults (ST): margePct 70, wunschMon 8000, ledig, 0 Kinder,
-- keine KiSt, Soli an, USt 19 %, Anzeige netto. REAL fuer marge/wunsch/ust (Float-Eingabe).

CREATE TABLE IF NOT EXISTS breakeven_setting (
    id          TEXT    PRIMARY KEY NOT NULL CHECK (id = 'default'),  -- Singleton
    marge_pct   REAL    NOT NULL DEFAULT 70   CHECK (marge_pct >= 0 AND marge_pct <= 100),
    wunsch_mon  REAL    NOT NULL DEFAULT 8000 CHECK (wunsch_mon >= 0),
    verheiratet INTEGER NOT NULL DEFAULT 0    CHECK (verheiratet IN (0, 1)),
    kinder      INTEGER NOT NULL DEFAULT 0    CHECK (kinder >= 0 AND kinder <= 20),
    kist_satz   REAL    NOT NULL DEFAULT 0    CHECK (kist_satz IN (0, 8, 9)),
    soli_on     INTEGER NOT NULL DEFAULT 1    CHECK (soli_on IN (0, 1)),
    ust_satz    REAL    NOT NULL DEFAULT 19   CHECK (ust_satz >= 0 AND ust_satz <= 100),
    ust_mode    TEXT    NOT NULL DEFAULT 'netto' CHECK (ust_mode IN ('netto', 'brutto')),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT
);

-- INSERT OR IGNORE: idempotent (wie CREATE TABLE IF NOT EXISTS). Seedet die Singleton-Zeile mit
-- den Default-Parametern, sodass der GET-Pfad immer genau eine Zeile liest (keine Leerlogik).
INSERT OR IGNORE INTO breakeven_setting (id) VALUES ('default');
