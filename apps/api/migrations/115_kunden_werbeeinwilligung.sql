-- 115_kunden_werbeeinwilligung.sql
--
-- Nachweis der Werbeeinwilligung je E-Mail-Adresse für die Empfängerliste (Kundenansicht).
--
-- FYNESTRA nimmt nie eine Einwilligung an. Ein Kontakt gilt nur dann als Empfänger, wenn hier
-- ein Nachweis mit Quelle und Datum steht. Ein Widerspruch sperrt den Kontakt, gleich ob eine
-- Einwilligung vorliegt. Schlüssel ist die normalisierte E-Mail-Adresse (klein, ohne Leerzeichen),
-- weil Einwilligung und Widerspruch an der Adresse hängen, nicht am Kundendatensatz.
--
-- Additiv und idempotent: neue Tabelle, keine Änderung bestehender Daten.

CREATE TABLE IF NOT EXISTS customer_marketing_consent (
    email           TEXT PRIMARY KEY CHECK (email = LOWER(TRIM(email)) AND email LIKE '%_@_%'),
    status          TEXT NOT NULL CHECK (status IN ('einwilligung', 'widerspruch')),
    quelle          TEXT NOT NULL CHECK (LENGTH(TRIM(quelle)) > 0),
    nachweis_datum  TEXT NOT NULL CHECK (nachweis_datum GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]'),
    import_datei    TEXT,
    importiert_am   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_cmc_status ON customer_marketing_consent(status);
