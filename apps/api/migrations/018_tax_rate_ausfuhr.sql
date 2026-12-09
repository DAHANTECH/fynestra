-- 018_tax_rate_ausfuhr.sql  (B1 - steuerfreie Ausfuhrlieferung Drittland)
-- Physische Warenlieferungen in Drittländer können als steuerfreie Ausfuhr
-- klassifiziert werden, sofern die unten genannten Voraussetzungen erfüllt sind.
--
-- Architektur: Die Ausfuhr ist fachlich eine Steuerbefreiung nach § 4 Nr. 1a UStG.
-- Statt den tax_rate-treatment-CHECK zu erweitern (Tabellen-Rebuild), nutzen wir den
-- bestehenden treatment 'steuerfrei' und differenzieren die Ausfuhr ueber die UStVA-
-- Kennziffer 43 (Ausfuhrlieferungen) gegenueber KZ 41 (innergem. Lieferung, tr-de-frei-ig).
--
-- HINWEIS (fachlich): Die Steuerfreiheit setzt rechtlich einen Ausfuhrnachweis (Zoll-
-- Ausgangsvermerk) voraus. Der existiert nicht als Datenfeld; die Nachweis-Sicherung
-- pro Beleg ist eine separate Buchhaltungsaufgabe. Der Backfill ordnet nur die
-- eindeutig physischen Drittland-Warenverkaeufe mit 0 % zu.

INSERT OR IGNORE INTO tax_rate
    (id, label, rate, treatment, country, ustva_kz_base, ustva_kz_tax, ustva_kz_vorsteuer, valid_from, valid_to)
VALUES
    ('tr-de-ausfuhr', 'Steuerfreie Ausfuhrlieferung Drittland § 4 Nr. 1a / § 6', 0.00,
     'steuerfrei', NULL, '43', NULL, NULL, '2021-01-01', NULL);
