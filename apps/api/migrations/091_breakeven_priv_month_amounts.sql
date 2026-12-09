-- 091 - Echte 12-Monats-Reihen je privatem Fixkostenposten (Monatsverlauf-Balken, analog Firma 090).
-- Die Privatliste hatte bisher nur einen Monatswert (amt) und keinen Monatsverlauf. Diese Spalte
-- traegt - wie bei den Firmenkosten (090) - die echten Monatsbetraege je Jahr direkt am Datensatz,
-- sodass die per-Zeile-Sparkline echte Bankdaten statt einer Flachverteilung zeigen kann.
-- JSON-Form: {"24":[12 Zahlen],"25":[...],"26":[...]} (Monatsbetraege Jan..Dez bzw. so viele wie
-- vorhanden). '{}' = keine echten Monatsdaten (Frontend faellt auf die Flachverteilung amt zurueck).
-- Die echten Werte werden spaeter per Backfill gefuellt, NICHT in dieser Migration (keine
-- Produktivdaten in Migrationen).
ALTER TABLE breakeven_priv_cost ADD COLUMN month_amounts TEXT NOT NULL DEFAULT '{}';
