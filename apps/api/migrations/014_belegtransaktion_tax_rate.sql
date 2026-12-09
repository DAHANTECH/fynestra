-- 014_belegtransaktion_tax_rate.sql  (G1 - Steuer-Behandlung an der Transaktion)
-- Verknuepft jede belegtransaktion mit ihrer umsatzsteuerlichen BEHANDLUNG (tax_rate, G1b),
-- nicht nur dem rohen ust_rate. Entscheidend, weil derselbe Satz (z.B. 19 %) je nach
-- Behandlung voellig anders in die UStVA/OSS faellt:
--   inland_regelsatz (KZ 81) vs reverse_charge_13b (KZ 46/47) vs innergem_erwerb (KZ 89)
--   vs oss (Bestimmungsland, BZSt statt UStVA). Der rohe ust_rate kann das nicht unterscheiden.
--
-- Das ist die korrekte Realisierung der "Einnahmen-Achse": Einnahmen-Klassifikation
-- (inland/oss/i.g./steuerfrei) IST ein tax_rate-Treatment auf der income-belegtransaktion,
-- kein cost_type (cost_type bleibt ausgaben-zentrisch in category). Funktioniert ebenso
-- fuer die Ausgabenseite (reverse_charge_13b-Einkauf).
--
-- Additiv (ADD COLUMN, nullable) - keine Tabellen-Neuanlage, keine Migration der 2990
-- Bestandszeilen (die bleiben tax_rate_id NULL, bis sie zugeordnet werden = G0/Revenue).
-- tax_rate existiert ab Migration 012 (FK-Ziel vorhanden).

ALTER TABLE belegtransaktion ADD COLUMN tax_rate_id TEXT REFERENCES tax_rate(id);
CREATE INDEX idx_belegtransaktion_tax_rate ON belegtransaktion(tax_rate_id);
