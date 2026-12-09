-- 032_breakeven_firm_meta.sql  (BreakEven Phase 2 / Slice D2 - reiche Kostentabelle: Meta-Spalten)
--
-- Erweitert breakeven_firm_cost (030) additiv um die drei Felder, die die reiche Original-
-- Kostentabelle braucht und die der Nutzer mitbestimmt bzw. die einen Posten stabil an die
-- statische Referenzschicht (FIRM_MONTHLY/FIRM_VST/FIRM_INFO/FIRM_LAST im Frontend-Asset
-- breakevenData.ts) binden:
--
--   once  - manuell-einmalig-Flag (zaehlt NICHT als laufende Fixkostenlast), byte-treu zu
--           defFirm().once / it.once im Original. 0/1.
--   ctrl  - Kostenart-Steuerung fuer die Hebel-/Entscheidungslogik (D5/D7): pflicht (Pflicht),
--           delivery (Leistungsabhaengig), revenue (umsatzgebunden), nice (nice-to-have).
--           byte-treu zu FIRM_VAL[6] / defFirm().ctrl (Fallback 'nice').
--   mkey  - stabiler Join-Schluessel in die statischen Referenz-Maps. Bleibt der ORIGINAL-Name
--           aus FIRM_VAL, auch wenn der Nutzer den Anzeige-Namen aendert (Rename erhaelt die
--           Monats-/VSt-/Info-Bindung). Leerer String = echter Custom-Posten ohne Referenzdaten.
--
-- BEWUSST NICHT als Spalte: vst (Vorsteuer) und last (letzte Abbuchung) bleiben reine, NICHT
-- editierbare Anzeige-Referenz und werden im Frontend per mkey/Name aus breakevenData.ts gejoint
-- (byte-treu zum Original, das FIRM_VST/FIRM_LAST als feste Statik haelt) - keine zweite Wahrheit
-- in der DB.
--
-- Defaults sind so gewaehlt, dass eine bestehende (vor 032 angelegte) Zeile und ein neuer
-- User-Add ohne explizite Meta-Werte byte-treu zu addFirm() landen: once=0, mkey='' (kein
-- Referenz-Join), ctrl='nice' (neutraler Hebel-Bucket = defFirm-Fallback x[6]||'nice').

ALTER TABLE breakeven_firm_cost ADD COLUMN once INTEGER NOT NULL DEFAULT 0 CHECK (once IN (0, 1));
ALTER TABLE breakeven_firm_cost ADD COLUMN ctrl TEXT NOT NULL DEFAULT 'nice' CHECK (ctrl IN ('pflicht', 'delivery', 'revenue', 'nice'));
ALTER TABLE breakeven_firm_cost ADD COLUMN mkey TEXT NOT NULL DEFAULT '';

-- Idempotenz-Marker fuer die Erstbefuellung (Seed). Der PRIMARY KEY macht den Seed
-- RACE-SICHER: zwei gleichzeitige Seed-Requests (mehrere Tabs / StrictMode-Remount) koennen
-- nicht beide einfuegen - der zweite kollidiert beim Marker-Insert (UNIQUE bzw. - bei
-- aelterem WAL-Snapshot - SQLITE_BUSY_SNAPSHOT) und rollt zurueck. So wird je Liste GENAU
-- EINMAL geseedet; vom Nutzer geloeschte Posten werden nicht beim naechsten leeren Laden
-- wieder auferweckt (Semantik wie das Original, das nur bei fehlendem Save seedet).
CREATE TABLE IF NOT EXISTS breakeven_seed_marker (
    list       TEXT PRIMARY KEY,
    seeded_at  TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (list IN ('firm', 'priv'))
);
