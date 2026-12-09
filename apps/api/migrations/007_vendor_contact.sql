-- Slice 1 Lieferanten-Ausbau: Buchhaltungsfelder und Kontaktdaten
--
-- Ergaenzt die vendor-Tabelle um alle noch fehlenden Kontakt- und
-- Buchhaltungsfelder. notes und url waren in Migration 003 bewusst
-- ausgelassen ("nicht migriert"), werden hier nachgeholt.
--
-- Alle Spalten NULL-able (kein DEFAULT ausser land).
-- SQLite: ein ALTER TABLE ADD COLUMN pro Statement.
-- Einmalig anwendbar - wird von _run_migrations getrackt.

ALTER TABLE vendor ADD COLUMN email     TEXT;
ALTER TABLE vendor ADD COLUMN ust_idnr  TEXT;
ALTER TABLE vendor ADD COLUMN iban      TEXT;
ALTER TABLE vendor ADD COLUMN strasse   TEXT;
ALTER TABLE vendor ADD COLUMN plz       TEXT;
ALTER TABLE vendor ADD COLUMN ort       TEXT;
ALTER TABLE vendor ADD COLUMN land      TEXT DEFAULT 'DE';
ALTER TABLE vendor ADD COLUMN notes     TEXT;
ALTER TABLE vendor ADD COLUMN url       TEXT;
