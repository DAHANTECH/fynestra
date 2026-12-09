-- Optionale Betreiberangaben; keine installationsspezifischen Werte.
ALTER TABLE company_profile ADD COLUMN ust_idnr_at TEXT;
ALTER TABLE company_profile ADD COLUMN finanzamt_name TEXT;
ALTER TABLE company_profile ADD COLUMN oss_kassenzeichen TEXT;
ALTER TABLE company_profile ADD COLUMN steuerberater_de_name TEXT;
ALTER TABLE company_profile ADD COLUMN steuerberater_de_email TEXT;
ALTER TABLE company_profile ADD COLUMN steuerberater_de_anrede TEXT;
ALTER TABLE company_profile ADD COLUMN steuerberater_at_name TEXT;
ALTER TABLE company_profile ADD COLUMN steuerberater_at_email TEXT;
ALTER TABLE company_profile ADD COLUMN steuerberater_at_cc TEXT;
ALTER TABLE company_profile ADD COLUMN steuerberater_at_anrede TEXT;
