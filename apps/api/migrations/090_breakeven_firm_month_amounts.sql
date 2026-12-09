-- 090 - Echte 12-Monats-Reihen je Firmen-Fixkostenposten (Monatsverlauf-Balkendiagramm).
-- Bisher zog die Monatsmatrix ihre Reihen aus der statischen Frontend-Referenz FIRM_MONTHLY
-- (Join per mkey) - importierte Posten ohne mkey hatten leere Balken. Diese Spalte traegt die
-- echten Monatsbetraege je Jahr direkt am Datensatz, sodass jeder Posten eine Monatsreihe haben
-- kann. JSON-Form: {"24":[12 Zahlen],"25":[...],"26":[...]} (Monatsbetraege Jan..Dez bzw. so
-- viele wie vorhanden). '{}' = keine echten Monatsdaten (Fallback auf Legacy/Flachverteilung im
-- Frontend). Die echten Werte werden spaeter per Backfill gefuellt, NICHT in dieser Migration
-- (keine Produktivdaten in Migrationen).
ALTER TABLE breakeven_firm_cost ADD COLUMN month_amounts TEXT NOT NULL DEFAULT '{}';
