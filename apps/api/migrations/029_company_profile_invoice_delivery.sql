-- 029_company_profile_invoice_delivery.sql
-- Additive lokale Defaults fuer Rechnungserstellung, QR-Zahlung und Mail-Entwurf.
-- Echtdaten bleiben in der lokalen SQLite-DB und gehoeren nicht ins Repo.

ALTER TABLE company_profile ADD COLUMN paypal_me_handle TEXT;
ALTER TABLE company_profile ADD COLUMN invoice_mail_subject_template TEXT;
ALTER TABLE company_profile ADD COLUMN invoice_mail_body_template TEXT;
ALTER TABLE company_profile ADD COLUMN invoice_mail_signature TEXT;
