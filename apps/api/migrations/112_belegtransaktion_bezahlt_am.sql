-- Zahlungsdatum manueller Ausgangsrechnungen im Format JJJJ-MM-TT.
ALTER TABLE belegtransaktion ADD COLUMN bezahlt_am TEXT;
