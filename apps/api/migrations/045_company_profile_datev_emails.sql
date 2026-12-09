-- 045_company_profile_datev_emails.sql
-- Lokale DATEV-Zieladressen fuer die manuelle Beleguebergabe aus der Belegzentrale.
-- Nur Stammdaten fuer Copy-/Versandvorbereitung; keine Versand-Automation.

ALTER TABLE company_profile ADD COLUMN datev_email_eingangsrechnung TEXT;
ALTER TABLE company_profile ADD COLUMN datev_email_ausgangsrechnung TEXT;
ALTER TABLE company_profile ADD COLUMN datev_email_sonstige TEXT;
