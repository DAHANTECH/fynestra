-- Migration 009: Ausgaben-Typ fuer vendor-Tabelle
--
-- Differenziert drei fachlich verschiedene Ausgaben-Kategorien:
--   'abo'      = Wiederkehrendes Abonnement (hat Rhythmus + Preis, Plan-Berechnung sinnvoll)
--   'einmalig' = Einmalige Zahlung (kein Rhythmus, kein Plan-Hochrechnen)
--   'steuer'   = Steuer & Abgaben (Finanzamt, Krankenkasse - immer 100% betrieblich,
--                kein biz_share-Konzept noetig)
--
-- Bestehende Datensaetze erhalten Default 'abo' (konservativ - die meisten Eintraege
-- sind Abonnements und die Plan-Berechnung bleibt unveraendert korrekt).
--
-- Einmalig anwendbar - wird von _run_migrations getrackt.

ALTER TABLE vendor ADD COLUMN ausgaben_typ TEXT NOT NULL DEFAULT 'abo'
  CHECK (ausgaben_typ IN ('abo', 'einmalig', 'steuer'));

CREATE INDEX IF NOT EXISTS idx_vendor_ausgaben_typ ON vendor(ausgaben_typ);
