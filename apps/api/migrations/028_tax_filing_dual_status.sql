-- 028_tax_filing_dual_status.sql
--
-- Erlaubt pro Steuerfrist gleichzeitig "eingereicht" und "bezahlt".
-- Die bestehende status-Spalte bleibt als Legacy-/Kompatibilitaetsfeld erhalten,
-- die fachliche Wahrheit liegt ab jetzt in den beiden konkreten Datumsspalten.

ALTER TABLE tax_filing ADD COLUMN eingereicht_am TEXT;
ALTER TABLE tax_filing ADD COLUMN bezahlt_am TEXT;

UPDATE tax_filing
   SET eingereicht_am = erledigt_am
 WHERE status = 'eingereicht'
   AND eingereicht_am IS NULL;

UPDATE tax_filing
   SET bezahlt_am = erledigt_am
 WHERE status = 'bezahlt'
   AND bezahlt_am IS NULL;
