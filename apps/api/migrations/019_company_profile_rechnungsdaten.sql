-- 019_company_profile_rechnungsdaten.sql  (Settings-Phase A - Firmen-Stammdaten)
-- company_profile (G1c) enthielt bisher nur steuerliche Stammdaten (St-Nr, USt-IdNr,
-- OSS, GewSt ...). Fuer das Rechnungschreiben und einen einheitlichen Firmen-Absender
-- fehlen die "persoenlichen" Firmendaten. Additiv (ADD COLUMN, nullable) - keine
-- Tabellen-Neuanlage, der Singleton-Datensatz bleibt erhalten.
--
-- Sensibel/lokal: Die echten Werte (Firmenname, Adresse, IBAN) gehoeren wie die
-- Steuernummern NUR in die lokale DB (data/live/, gitignored), nie in Demo/Repo.

ALTER TABLE company_profile ADD COLUMN company_name TEXT;   -- Rechnungs-/Firmenname
ALTER TABLE company_profile ADD COLUMN inhaber       TEXT;   -- Inhaber/Ansprechpartner
ALTER TABLE company_profile ADD COLUMN strasse       TEXT;
ALTER TABLE company_profile ADD COLUMN plz           TEXT;
ALTER TABLE company_profile ADD COLUMN ort           TEXT;
ALTER TABLE company_profile ADD COLUMN land          TEXT;   -- ISO-3166-1 alpha-2, Default-Sicht DE
ALTER TABLE company_profile ADD COLUMN email         TEXT;
ALTER TABLE company_profile ADD COLUMN telefon       TEXT;
ALTER TABLE company_profile ADD COLUMN website       TEXT;
ALTER TABLE company_profile ADD COLUMN iban          TEXT;
ALTER TABLE company_profile ADD COLUMN bic           TEXT;
ALTER TABLE company_profile ADD COLUMN bank_name     TEXT;
ALTER TABLE company_profile ADD COLUMN logo_path     TEXT;   -- lokaler Pfad/Referenz, optional
