-- 012_tax_rate.sql  (G1b)
-- Universelle Steuersatz-/UStVA-Referenz (nutzerunabhaengig, daher in der Migration
-- geseedet, kein Demo-Seed). Quelle: docs/ai/steuer-referenzdaten.md (UStG/UStVA/OSS-
-- Experten-Synthese, UStVA 2025 elster.de/BMF, OSS-Saetze EU-Kommission).
--
-- treatment-Faelle: wie ein belegtransaktion-Vorgang umsatzsteuerlich behandelt wird.
--   inland_regelsatz/ermaessigt, steuerfrei (i.g. Lieferung), reverse_charge_13b
--   (Leistungsbezug, Schuld + gleichzeitiger Vorsteuerabzug), innergem_erwerb, oss.
-- UStVA-KZ: in der App auf KZ referenzieren, NICHT auf Zeilennummern (Zeilen wechseln
--   jaehrlich, KZ sind stabil). Reine Inlands-Vorsteuer (§15, KZ 66) wird ueber
--   category_account_map.ustva_kz abgebildet (G1a), nicht als eigene tax_rate-Zeile.
--
-- OSS: Saetze des Bestimmungslands (B2C in andere EU-Laender); Steuer laeuft NICHT ueber
--   die UStVA, sondern ueber die BZSt-OSS-Meldung (in UStVA nur KZ 45 nachrichtlich).
--   Geseedet sind die 26 anderen EU-Mitgliedstaaten (EU-27 ohne DE) mit dem aktuell
--   gueltigen Standardsatz (Stand Mai 2026, valid_to NULL = aktiv).
--   valid_from EE = 2025-07-01 (Sicherheitssteuer/Julgeolekumaks 22%->24%), FI = 2024-09-01
--   (24%->25,5%) - gemaess docs/ai/steuer-referenzdaten.md. Die aktuellen Saetze sind
--   bestaetigt; fuer rueckwirkende OSS-Korrekturen das exakte Inkrafttretensdatum bei
--   Bedarf gegen EU-TEDB final bestaetigen. Historische (superseded) Saetze werden bewusst
--   NICHT vorab geseedet - erst bei Bedarf praezise (sonst Luecke pro Land vor valid_from).

CREATE TABLE tax_rate (
    id                 TEXT PRIMARY KEY,
    label              TEXT NOT NULL,
    rate               REAL NOT NULL CHECK (rate >= 0 AND rate <= 0.30),
    treatment          TEXT NOT NULL CHECK (treatment IN
                         ('inland_regelsatz', 'inland_ermaessigt', 'steuerfrei',
                          'reverse_charge_13b', 'innergem_erwerb', 'oss')),
    country            TEXT,            -- ISO-3166-1 alpha-2; NULL = Inland (DE)
    ustva_kz_base      TEXT,            -- Bemessungsgrundlage-Kennziffer
    ustva_kz_tax       TEXT,            -- Steuerbetrag-Kennziffer (NULL = auto aus Basis)
    ustva_kz_vorsteuer TEXT,            -- gleichzeitiger Vorsteuerabzug (Reverse Charge / i.g. Erwerb)
    valid_from         TEXT NOT NULL,
    valid_to           TEXT             -- NULL = aktuell gueltig
);
CREATE INDEX idx_tax_rate_treatment ON tax_rate(treatment);
CREATE INDEX idx_tax_rate_country   ON tax_rate(country);

-- Inland (DE), country = NULL
INSERT OR IGNORE INTO tax_rate (id, label, rate, treatment, country, ustva_kz_base, ustva_kz_tax, ustva_kz_vorsteuer, valid_from, valid_to) VALUES
    ('tr-de-19',        'Inland 19 % USt',                              0.19, 'inland_regelsatz',   NULL, '81', NULL, NULL, '2021-01-01', NULL),
    ('tr-de-07',        'Inland 7 % USt',                               0.07, 'inland_ermaessigt',  NULL, '86', NULL, NULL, '2021-01-01', NULL),
    ('tr-de-frei-ig',   'Steuerfreie innergem. Lieferung § 4 Nr. 1b',   0.00, 'steuerfrei',         NULL, '41', NULL, NULL, '2021-01-01', NULL),
    ('tr-de-13b-eu',    'Reverse Charge § 13b (EU-Leistung § 3a Abs. 2) 19 %', 0.19, 'reverse_charge_13b', NULL, '46', '47', '66', '2021-01-01', NULL),
    ('tr-de-13b-sonst', 'Reverse Charge § 13b (uebrige) 19 %',          0.19, 'reverse_charge_13b', NULL, '84', '85', '66', '2021-01-01', NULL),
    ('tr-de-igerwerb',  'Innergemeinschaftlicher Erwerb 19 %',          0.19, 'innergem_erwerb',    NULL, '89', NULL, '61', '2021-01-01', NULL);

-- OSS-Zielländer (EU-27 ohne DE), aktueller Standardsatz, UStVA-KZ 45 (nachrichtlich)
INSERT OR IGNORE INTO tax_rate (id, label, rate, treatment, country, ustva_kz_base, ustva_kz_tax, ustva_kz_vorsteuer, valid_from, valid_to) VALUES
    ('tr-oss-at', 'OSS Österreich 20 %',     0.200, 'oss', 'AT', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-be', 'OSS Belgien 21 %',        0.210, 'oss', 'BE', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-bg', 'OSS Bulgarien 20 %',      0.200, 'oss', 'BG', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-hr', 'OSS Kroatien 25 %',       0.250, 'oss', 'HR', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-cy', 'OSS Zypern 19 %',         0.190, 'oss', 'CY', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-cz', 'OSS Tschechien 21 %',     0.210, 'oss', 'CZ', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-dk', 'OSS Dänemark 25 %',       0.250, 'oss', 'DK', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-ee', 'OSS Estland 24 %',        0.240, 'oss', 'EE', '45', NULL, NULL, '2025-07-01', NULL),
    ('tr-oss-fi', 'OSS Finnland 25,5 %',     0.255, 'oss', 'FI', '45', NULL, NULL, '2024-09-01', NULL),
    ('tr-oss-fr', 'OSS Frankreich 20 %',     0.200, 'oss', 'FR', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-gr', 'OSS Griechenland 24 %',   0.240, 'oss', 'GR', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-hu', 'OSS Ungarn 27 %',         0.270, 'oss', 'HU', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-ie', 'OSS Irland 23 %',         0.230, 'oss', 'IE', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-it', 'OSS Italien 22 %',        0.220, 'oss', 'IT', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-lv', 'OSS Lettland 21 %',       0.210, 'oss', 'LV', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-lt', 'OSS Litauen 21 %',        0.210, 'oss', 'LT', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-lu', 'OSS Luxemburg 17 %',      0.170, 'oss', 'LU', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-mt', 'OSS Malta 18 %',          0.180, 'oss', 'MT', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-nl', 'OSS Niederlande 21 %',    0.210, 'oss', 'NL', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-pl', 'OSS Polen 23 %',          0.230, 'oss', 'PL', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-pt', 'OSS Portugal 23 %',       0.230, 'oss', 'PT', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-ro', 'OSS Rumänien 21 %',       0.210, 'oss', 'RO', '45', NULL, NULL, '2025-08-01', NULL),
    ('tr-oss-sk', 'OSS Slowakei 23 %',       0.230, 'oss', 'SK', '45', NULL, NULL, '2025-01-01', NULL),
    ('tr-oss-si', 'OSS Slowenien 22 %',      0.220, 'oss', 'SI', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-es', 'OSS Spanien 21 %',        0.210, 'oss', 'ES', '45', NULL, NULL, '2021-07-01', NULL),
    ('tr-oss-se', 'OSS Schweden 25 %',       0.250, 'oss', 'SE', '45', NULL, NULL, '2021-07-01', NULL);
