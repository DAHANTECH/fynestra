-- Demo-Seed v2 — synthetische, anonymisierte Testdaten
-- Keine echten Firmennamen, Personen oder realen Beträge.
-- Kompatibel mit apps/api/migrations/ (fynestra_v2.db-Schema, inkl. 010 bank_transaction).
-- Reihenfolge: category → vendor → expense → bank_transaction (FK-Abhängigkeit beachten).

-- ---------------------------------------------------------------
-- CATEGORIES (~7 Einträge, alle cost_types abgedeckt)
-- ---------------------------------------------------------------
INSERT OR IGNORE INTO category (id, name, cost_type, tax_relevant, sort_order) VALUES
    ('cat-01', 'Software & SaaS',         'BETRIEBSAUSG', 1, 10),
    ('cat-02', 'Büro & IT-Ausstattung',   'BETRIEBSAUSG', 1, 20),
    ('cat-03', 'Reisekosten',              'BETRIEBSAUSG', 1, 30),
    ('cat-04', 'Kommunikation',            'BETRIEBSAUSG', 1, 40),
    ('cat-05', 'Versicherung (privat)',    'PRIVATAUSG',   0, 50),
    ('cat-06', 'Wohnen',                  'PRIVATAUSG',   0, 60),
    ('cat-07', 'Homeoffice-Anteil',        'GEMISCHT',     1, 70);

-- ---------------------------------------------------------------
-- VENDORS (~12 Einträge, synthetische Namen)
-- ---------------------------------------------------------------
INSERT OR IGNORE INTO vendor
    (id, name, category_id, status, rhythm, price_netto, biz_share,
     is_manual, price_is_manual, rhythm_is_manual, legacy_id)
VALUES
    ('v-01',  'Cloud-Hosting Demo',        'cat-01', 'active',    'monthly',  19.00,  1.0, 0, 0, 0, 'demo-1'),
    ('v-02',  'SaaS-Abo Alpha',            'cat-01', 'active',    'monthly',   9.99,  1.0, 0, 0, 0, 'demo-2'),
    ('v-03',  'SaaS-Abo Beta',             'cat-01', 'active',    'yearly',   99.00,  1.0, 0, 0, 0, 'demo-3'),
    ('v-04',  'Design-Tool Demo',          'cat-01', 'active',    'monthly',  15.00,  1.0, 0, 0, 0, 'demo-4'),
    ('v-05',  'Bürobedarf-Lieferant Demo', 'cat-02', 'active',    'yearly',  200.00,  1.0, 0, 0, 0, 'demo-5'),
    ('v-06',  'Hardware-Shop Demo',        'cat-02', 'active',    'onetime', 499.00,  1.0, 1, 0, 0, 'demo-6'),
    ('v-07',  'Bahn-Abo Demo',             'cat-03', 'active',    'monthly',  86.90,  0.8, 0, 0, 0, 'demo-7'),
    ('v-08',  'Telefon-Provider Demo',     'cat-04', 'active',    'monthly',  24.99,  0.5, 0, 0, 0, 'demo-8'),
    ('v-09',  'Internet-Provider Demo',    'cat-04', 'active',    'monthly',  39.99,  0.5, 0, 0, 0, 'demo-9'),
    ('v-10',  'Versicherung Demo A',       'cat-05', 'active',    'yearly',  480.00,  0.0, 0, 0, 0, 'demo-10'),
    ('v-11',  'Miete Demo-Wohnung',        'cat-06', 'active',    'monthly', 900.00,  0.0, 0, 0, 0, 'demo-11'),
    ('v-12',  'Homeoffice-Pauschale Demo', 'cat-07', 'active',    'monthly',  50.00,  0.5, 1, 0, 0, 'demo-12');

-- ---------------------------------------------------------------
-- EXPENSES (~27 Einträge über Jan-Apr 2026)
-- Felder: id, vendor_id, category_id, amount_netto, vat_rate,
--         date, month, year, receipt_id, notes, import_key, legacy_id
-- ---------------------------------------------------------------

-- Januar 2026
INSERT OR IGNORE INTO expense
    (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year,
     receipt_id, notes, import_key, legacy_id)
VALUES
    ('e-0101', 'v-01', 'cat-01', 19.00, 0.19, '2026-01-01', 1, 2026, NULL, NULL, 'imp-2026-01-v01', NULL),
    ('e-0102', 'v-02', 'cat-01',  9.99, 0.19, '2026-01-01', 1, 2026, NULL, NULL, 'imp-2026-01-v02', NULL),
    ('e-0103', 'v-04', 'cat-01', 15.00, 0.19, '2026-01-01', 1, 2026, NULL, NULL, 'imp-2026-01-v04', NULL),
    ('e-0104', 'v-07', 'cat-03', 86.90, 0.19, '2026-01-02', 1, 2026, NULL, NULL, 'imp-2026-01-v07', NULL),
    ('e-0105', 'v-08', 'cat-04', 24.99, 0.19, '2026-01-05', 1, 2026, NULL, NULL, 'imp-2026-01-v08', NULL),
    ('e-0106', 'v-09', 'cat-04', 39.99, 0.19, '2026-01-05', 1, 2026, NULL, NULL, 'imp-2026-01-v09', NULL),
    ('e-0107', 'v-12', 'cat-07', 50.00, 0.19, '2026-01-31', 1, 2026, NULL, NULL, NULL,              'demo-e-107');

-- Februar 2026
INSERT OR IGNORE INTO expense
    (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year,
     receipt_id, notes, import_key, legacy_id)
VALUES
    ('e-0201', 'v-01', 'cat-01', 19.00, 0.19, '2026-02-01', 2, 2026, NULL, NULL, 'imp-2026-02-v01', NULL),
    ('e-0202', 'v-02', 'cat-01',  9.99, 0.19, '2026-02-01', 2, 2026, NULL, NULL, 'imp-2026-02-v02', NULL),
    ('e-0203', 'v-04', 'cat-01', 15.00, 0.19, '2026-02-01', 2, 2026, NULL, NULL, 'imp-2026-02-v04', NULL),
    ('e-0204', 'v-07', 'cat-03', 86.90, 0.19, '2026-02-02', 2, 2026, NULL, NULL, 'imp-2026-02-v07', NULL),
    ('e-0205', 'v-08', 'cat-04', 24.99, 0.19, '2026-02-05', 2, 2026, NULL, NULL, 'imp-2026-02-v08', NULL),
    ('e-0206', 'v-09', 'cat-04', 39.99, 0.19, '2026-02-05', 2, 2026, NULL, NULL, 'imp-2026-02-v09', NULL),
    ('e-0207', 'v-12', 'cat-07', 50.00, 0.19, '2026-02-28', 2, 2026, NULL, NULL, NULL,              'demo-e-207');

-- März 2026 (+ einmalige Hardware-Ausgabe)
INSERT OR IGNORE INTO expense
    (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year,
     receipt_id, notes, import_key, legacy_id)
VALUES
    ('e-0301', 'v-01', 'cat-01',  19.00, 0.19, '2026-03-01', 3, 2026, NULL, NULL, 'imp-2026-03-v01', NULL),
    ('e-0302', 'v-02', 'cat-01',   9.99, 0.19, '2026-03-01', 3, 2026, NULL, NULL, 'imp-2026-03-v02', NULL),
    ('e-0303', 'v-04', 'cat-01',  15.00, 0.19, '2026-03-01', 3, 2026, NULL, NULL, 'imp-2026-03-v04', NULL),
    ('e-0304', 'v-06', 'cat-02', 499.00, 0.19, '2026-03-10', 3, 2026, NULL, 'Einmalkauf Hardware Demo', NULL, 'demo-e-304'),
    ('e-0305', 'v-07', 'cat-03',  86.90, 0.19, '2026-03-02', 3, 2026, NULL, NULL, 'imp-2026-03-v07', NULL),
    ('e-0306', 'v-08', 'cat-04',  24.99, 0.19, '2026-03-05', 3, 2026, NULL, NULL, 'imp-2026-03-v08', NULL),
    ('e-0307', 'v-09', 'cat-04',  39.99, 0.19, '2026-03-05', 3, 2026, NULL, NULL, 'imp-2026-03-v09', NULL),
    ('e-0308', 'v-12', 'cat-07',  50.00, 0.19, '2026-03-31', 3, 2026, NULL, NULL, NULL,              'demo-e-308');

-- April 2026 (+ jährliche Posten: SaaS Beta + Bürobedarf)
INSERT OR IGNORE INTO expense
    (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year,
     receipt_id, notes, import_key, legacy_id)
VALUES
    ('e-0401', 'v-01', 'cat-01',  19.00, 0.19, '2026-04-01', 4, 2026, NULL, NULL, 'imp-2026-04-v01', NULL),
    ('e-0402', 'v-02', 'cat-01',   9.99, 0.19, '2026-04-01', 4, 2026, NULL, NULL, 'imp-2026-04-v02', NULL),
    ('e-0403', 'v-03', 'cat-01',  99.00, 0.19, '2026-04-15', 4, 2026, NULL, 'Jahresabo Demo', 'imp-2026-04-v03', NULL),
    ('e-0404', 'v-04', 'cat-01',  15.00, 0.19, '2026-04-01', 4, 2026, NULL, NULL, 'imp-2026-04-v04', NULL),
    ('e-0405', 'v-05', 'cat-02', 200.00, 0.19, '2026-04-03', 4, 2026, NULL, 'Jahresbestellung Bürobedarf', NULL, 'demo-e-405'),
    ('e-0406', 'v-07', 'cat-03',  86.90, 0.19, '2026-04-02', 4, 2026, NULL, NULL, 'imp-2026-04-v07', NULL),
    ('e-0407', 'v-08', 'cat-04',  24.99, 0.19, '2026-04-05', 4, 2026, NULL, NULL, 'imp-2026-04-v08', NULL),
    ('e-0408', 'v-09', 'cat-04',  39.99, 0.19, '2026-04-05', 4, 2026, NULL, NULL, 'imp-2026-04-v09', NULL),
    ('e-0409', 'v-12', 'cat-07',  50.00, 0.19, '2026-04-30', 4, 2026, NULL, NULL, NULL,              'demo-e-409');

-- ---------------------------------------------------------------
-- BANK_TRANSACTION (Bankbewegungen, ab G0 in v2)
-- Felder: id, date, month, year, counterparty, purpose, amount, vendor_id,
--         expense_id, status, source_file, import_key
-- Verteilung wie real: einige matched (FK auf vendor+expense), ein paar offene
-- (unmatched, kein FK) + ein ignored. amount = brutto (netto*1.19).
-- ---------------------------------------------------------------
INSERT OR IGNORE INTO bank_transaction
    (id, date, month, year, counterparty, purpose, amount, vendor_id, expense_id, status, source_file, import_key)
VALUES
    ('bt-d01', '2026-01-01', 1, 2026, 'Cloud-Hosting Demo',  'Rechnung Januar',     22.61, 'v-01', 'e-0101', 'matched',   'demo_kontoauszug_2026-01.csv', 'demo-bt-01'),
    ('bt-d02', '2026-01-01', 1, 2026, 'SaaS-Abo Alpha',      'Monatsabo',           11.89, 'v-02', 'e-0102', 'matched',   'demo_kontoauszug_2026-01.csv', 'demo-bt-02'),
    ('bt-d03', '2026-01-02', 1, 2026, 'Bahn-Abo Demo',       'Monatskarte',        103.41, 'v-07', 'e-0104', 'matched',   'demo_kontoauszug_2026-01.csv', 'demo-bt-03'),
    ('bt-d04', '2026-02-10', 2, 2026, 'Unbekannt GmbH',      'Zahlung ohne Beleg',  49.90, NULL,   NULL,     'unmatched', 'demo_kontoauszug_2026-02.csv', 'demo-bt-04'),
    ('bt-d05', '2026-03-15', 3, 2026, 'Sammelposten Demo',   'noch zuzuordnen',    120.00, NULL,   NULL,     'unmatched', 'demo_kontoauszug_2026-03.csv', 'demo-bt-05'),
    ('bt-d06', '2026-01-20', 1, 2026, 'Privatzahlung Demo',  'privat, ignoriert',   12.00, NULL,   NULL,     'ignored',   'demo_kontoauszug_2026-01.csv', 'demo-bt-06');

-- ---------------------------------------------------------------
-- CATEGORY_ACCOUNT_MAP (G1a) - Demo-Zuordnung Kategorie -> SKR04-Konto + UStVA-KZ
-- Betriebsausgaben/gemischt -> Vorsteuer-KZ 66; privat -> kein UStVA-Bezug (NULL).
-- account-Referenzdaten kommen aus Migration 011.
-- ---------------------------------------------------------------
INSERT OR IGNORE INTO category_account_map (id, category_id, account_id, ustva_kz, is_default) VALUES
    ('cam-01', 'cat-01', 'acc-6837', '66',  1),   -- Software & SaaS
    ('cam-02', 'cat-02', 'acc-6815', '66',  1),   -- Büro & IT-Ausstattung
    ('cam-03', 'cat-03', 'acc-6673', '66',  1),   -- Reisekosten -> Fahrtkosten
    ('cam-04', 'cat-04', 'acc-6805', '66',  1),   -- Kommunikation
    ('cam-05', 'cat-05', 'acc-2100', NULL,  1),   -- Versicherung (privat)
    ('cam-06', 'cat-06', 'acc-2100', NULL,  1),   -- Wohnen (privat)
    ('cam-07', 'cat-07', 'acc-6300', '66',  1);   -- Homeoffice-Anteil (gemischt) -> Sonstige betr. Aufw.

-- ---------------------------------------------------------------
-- COMPANY_PROFILE (G1c) - synthetisches Demo-Profil (KEINE echten Steuernummern!)
-- Einzelunternehmen, monatliche UStVA mit Dauerfrist, OSS aktiv, GewSt Berlin-Hebesatz.
-- gobd_stichtag NULL = keine Festschreibung (alles aenderbar).
-- ---------------------------------------------------------------
INSERT OR IGNORE INTO company_profile
    (id, legal_form, ust_mode, ust_rhythm, kleinunternehmer_19, dauerfristverlaengerung_aktiv,
     oss_aktiv, threshold_exceeded_previous_year, threshold_exceeded_current_year,
     gewst_active, gewst_hebesatz, skr_variant, bundesland, gobd_stichtag,
     finanzamt_nr, st_nr_de, ust_idnr)
VALUES
    ('default', 'EU', 'soll', 'm', 0, 1,
     1, 1, 1,
     1, 410.0, 'SKR04', 'BE', NULL,
     'Demo-Finanzamt', '00/000/00000', 'DE000000000');

-- ---------------------------------------------------------------
-- DEMO-KUNDEN + EINNAHMEN (G1 - Einnahmen-Achse via tax_rate-Treatment)
-- Zeigt: income-belegtransaktion -> tax_rate (Behandlung), nicht nur roher Satz.
-- DE-Kunde -> Inland 19 % (tr-de-19); NL-Kunde -> OSS Niederlande 21 % (tr-oss-nl).
-- ---------------------------------------------------------------
INSERT OR IGNORE INTO customer (id, name, land, status) VALUES
    ('cust-demo-de', 'Demo Kunde DE',  'DE', 'active'),
    ('cust-demo-nl', 'Demo Klant NL',  'NL', 'active');

INSERT OR IGNORE INTO belegtransaktion
    (id, type, customer_id, date, month, year, brutto, netto, ust_amount, ust_rate,
     beleg_classification, payment_status, source, tax_rate_id, description)
VALUES
    ('btx-inc-de', 'income', 'cust-demo-de', '2026-02-15', 2, 2026, 119.00, 100.00, 19.00, 0.190,
     'rechnungsausgang', 'paid', 'woocommerce', 'tr-de-19',  'Demo-Erloes Inland 19%'),
    ('btx-inc-nl', 'income', 'cust-demo-nl', '2026-03-10', 3, 2026, 121.00, 100.00, 21.00, 0.210,
     'rechnungsausgang', 'paid', 'woocommerce', 'tr-oss-nl', 'Demo-Erloes OSS Niederlande 21%');

-- ---------------------------------------------------------------
-- ANLAGEVERMOEGEN (G1d) - Demo-Anlagegueter + materialisierte AfA-Reihe (linear)
-- fa-demo-smartphone: synthetischer Kauf im April, lineare Abschreibung über fünf Jahre.
-- fa-demo-stuhl: 600 EUR netto -> GWG (<=800), Sofortabschreibung im Anschaffungsjahr.
-- Betraege entsprechen app/services/afa.py (berechne_lineare_afa).
-- ---------------------------------------------------------------
INSERT OR IGNORE INTO fixed_asset
    (id, bezeichnung, anschaffungsdatum, ak_hk_netto, nutzungsdauer_jahre, afa_methode, gwg_typ)
VALUES
    ('fa-demo-smartphone', 'Demo-Smartphone', '2026-04-01', 1200.00, 5, 'linear', 'kein'),
    ('fa-demo-stuhl',      'Demo-Buerostuhl', '2026-03-15',  600.00, 13, 'linear', 'sofort');

INSERT OR IGNORE INTO fixed_asset_afa
    (id, fixed_asset_id, jahr, afa_betrag, restbuchwert_ende, regel_version) VALUES
    ('faa-sp-2026', 'fa-demo-smartphone', 2026, 180.00, 1020.00, 'linear/ND5'),
    ('faa-sp-2027', 'fa-demo-smartphone', 2027, 240.00,  780.00, 'linear/ND5'),
    ('faa-sp-2028', 'fa-demo-smartphone', 2028, 240.00,  540.00, 'linear/ND5'),
    ('faa-sp-2029', 'fa-demo-smartphone', 2029, 240.00,  300.00, 'linear/ND5'),
    ('faa-sp-2030', 'fa-demo-smartphone', 2030, 240.00,   60.00, 'linear/ND5'),
    ('faa-sp-2031', 'fa-demo-smartphone', 2031,  60.00,    0.00, 'linear/ND5'),
    ('faa-stuhl-2026', 'fa-demo-stuhl',   2026, 600.00,    0.00, 'GWG-sofort');

-- ---------------------------------------------------------------
-- DEMO-LIEFERANTEN fuer Expense-Belegtransaktionen (drei neue Laender-Varianten)
-- Synthetische Namen, keine echten Firmen. land-Wert steuert Vorsteuer-Klassifikation.
-- ---------------------------------------------------------------
INSERT OR IGNORE INTO vendor
    (id, name, category_id, status, rhythm, price_netto, biz_share,
     is_manual, price_is_manual, rhythm_is_manual, land, legacy_id)
VALUES
    ('v-exp-eu',  'EU-Dienstleister Demo',         NULL, 'active', 'monthly',  200.00, 1.0, 0, 0, 0, 'FR', 'demo-v-eu'),
    ('v-exp-at',  'AT-Warenlieferant Demo',         NULL, 'active', 'yearly',   100.00, 0.5, 0, 0, 0, 'AT', 'demo-v-at'),
    ('v-exp-lu',  'LU-Zahlungsdienstleister Demo',  NULL, 'active', 'monthly',   50.00, 1.0, 0, 0, 0, 'LU', 'demo-v-lu');

-- ---------------------------------------------------------------
-- EXPENSE-BELEGTRANSAKTIONEN (Demo, alle fuenf Vorsteuer-Status, Jahr 2026)
-- Alle source='lexoffice'; Daten passend zum Demo-Default-Jahr (getFullYear()=2026).
-- Abdeckung:
--   vorsteuer_inland (voll, biz_share=1)  : v-01  DE, ust_amount<>0, KZ 66
--   vorsteuer_inland (gemischt, biz=0,5)  : v-08  DE, ust_amount<>0, KZ 66 (gewichtet < voll)
--   reverse_charge_13b                    : v-exp-eu FR, tax_rate_id=tr-de-13b-eu, ust=0 netto gebucht
--   igerwerb_kz61                         : v-exp-at AT, tax_rate_id=tr-de-igerwerb, ust=0, KZ 61
--   review_auslands_ust                   : v-exp-lu LU, ust_amount<>0, land<>DE, nicht abziehbar
--   privat_ausgeschlossen                 : v-10   DE, biz_share=0, USt sichtbar aber kein Abzug
-- ---------------------------------------------------------------
INSERT OR IGNORE INTO belegtransaktion
    (id, type, vendor_id, customer_id, date, month, year, brutto, netto,
     ust_amount, ust_rate, beleg_classification, payment_status, source, tax_rate_id, description)
VALUES
    -- vorsteuer_inland voll (biz_share=1): gewichtet 19 == voll 19
    ('btx-exp-inl-voll', 'expense', 'v-01', NULL, '2026-01-15', 1, 2026,
     119.00, 100.00, 19.00, 0.19, 'rechnungseingang', 'paid', 'lexoffice', NULL,
     'Demo-Ausgabe Inland voll (KZ 66)'),
    -- vorsteuer_inland gemischt (biz_share=0,5, v-08): gewichtet 9,50 / voll 19,00
    ('btx-exp-inl-mix',  'expense', 'v-08', NULL, '2026-01-20', 1, 2026,
     119.00, 100.00, 19.00, 0.19, 'rechnungseingang', 'paid', 'lexoffice', NULL,
     'Demo-Ausgabe Inland gemischt 50 % biz (KZ 66)'),
    -- reverse_charge_13b (netto gebucht, ust_amount=0)
    ('btx-exp-13b',      'expense', 'v-exp-eu', NULL, '2026-02-10', 2, 2026,
     200.00, 200.00, 0.00, 0.19, 'rechnungseingang', 'paid', 'lexoffice', 'tr-de-13b-eu',
     'Demo-Ausgabe SS 13b EU-Dienstleistung (KZ 46/47, Vorsteuer KZ 66)'),
    -- igerwerb_kz61 (netto gebucht, ust_amount=0, biz_share=0,5 -> gewichtet 9,50)
    ('btx-exp-ige',      'expense', 'v-exp-at', NULL, '2026-02-15', 2, 2026,
     100.00, 100.00, 0.00, 0.19, 'rechnungseingang', 'paid', 'lexoffice', 'tr-de-igerwerb',
     'Demo-Ausgabe Innergemeinschaftlicher Erwerb AT (KZ 61)'),
    -- review_auslands_ust (LU, ust_amount<>0, land<>DE -> nicht abziehbar, Klaerung)
    ('btx-exp-ausland',  'expense', 'v-exp-lu', NULL, '2026-03-05', 3, 2026,
      55.00,  50.00,  5.00, 0.10, 'rechnungseingang', 'paid', 'lexoffice', NULL,
     'Demo-Ausgabe Auslands-USt LU (nicht abziehbar, Klaerung)'),
    -- privat_ausgeschlossen (v-10 biz_share=0: USt sichtbar, Vorsteuer 0)
    ('btx-exp-privat',   'expense', 'v-10', NULL, '2026-03-10', 3, 2026,
      59.50,  50.00,  9.50, 0.19, 'rechnungseingang', 'paid', 'lexoffice', NULL,
     'Demo-Ausgabe privat ausgeschlossen (biz_share 0, kein Vorsteuerabzug)');

-- ---------------------------------------------------------------
-- BANK_TRANSACTIONS fuer Expense-Belegtransaktionen (3 gematchte Eintraege)
-- Ergaenzt die bestehenden bt-d01..bt-d06; gibt dem Bookings-Modul mehr Varianz.
-- amount = brutto des korrespondierenden Belegs. expense_id NULL (FK zeigt auf expense-
-- Tabelle, nicht belegtransaktion - Matching via belegtransaktion.paid_via_bank_transaction_id).
-- ---------------------------------------------------------------
INSERT OR IGNORE INTO bank_transaction
    (id, date, month, year, counterparty, purpose, amount, vendor_id, expense_id, status, source_file, import_key)
VALUES
    ('bt-exp-01', '2026-01-15', 1, 2026, 'Cloud-Hosting Demo',        'Rechnung 2026-01',  119.00, 'v-01',     NULL, 'matched',   'demo_kontoauszug_2026-01.csv', 'demo-bt-exp-01'),
    ('bt-exp-02', '2026-02-10', 2, 2026, 'EU-Dienstleister Demo',     'Beratung Februar',  200.00, 'v-exp-eu', NULL, 'matched',   'demo_kontoauszug_2026-02.csv', 'demo-bt-exp-02'),
    ('bt-exp-03', '2026-03-05', 3, 2026, 'LU-Zahlungsdienstleister',  'Gebuehr Maerz',      55.00, 'v-exp-lu', NULL, 'matched',   'demo_kontoauszug_2026-03.csv', 'demo-bt-exp-03');

-- ---------------------------------------------------------------
-- AUDIT_LOG (G1e) - Demo: zeigt Anlage + Aenderung einer Buchung (Nachvollziehbarkeit).
-- Geschaeftsdaten bleiben editierbar; das Log ist append-only (Trigger).
-- ---------------------------------------------------------------
INSERT OR IGNORE INTO audit_log (id, entity_type, entity_id, action, actor, after_json, reason) VALUES
    ('al-demo-1', 'belegtransaktion', 'btx-inc-de', 'create', 'demo',
     '{"brutto":119.00,"tax_rate_id":"tr-de-19"}', 'Erloes erfasst');
INSERT OR IGNORE INTO audit_log (id, entity_type, entity_id, action, actor, before_json, after_json, reason) VALUES
    ('al-demo-2', 'belegtransaktion', 'btx-inc-de', 'update', 'demo',
     '{"brutto":119.00}', '{"brutto":119.00,"description":"Demo-Erloes Inland 19%"}', 'Beschreibung ergaenzt');

-- ---------------------------------------------------------------
-- COMPANY_PROFILE - Rechnungsdaten ergaenzen (Migration 019)
-- Synthetische Demo-Firmendaten fuer Rechnungsvorschau + PDF-Header.
-- UPDATE statt INSERT OR IGNORE (Singleton 'default' ist bereits oben angelegt).
-- ---------------------------------------------------------------
UPDATE company_profile SET
    company_name = 'Demo Einzelunternehmen',
    inhaber      = 'Max Mustermann',
    strasse      = 'Musterstraße 42',
    plz          = '10115',
    ort          = 'Berlin',
    land         = 'DE',
    email        = 'demo@beispiel.de',
    website      = 'https://demo.beispiel.de',
    iban         = 'DE89 3704 0044 0532 0130 00',
    bic          = 'COBADEFFXXX',
    bank_name    = 'Demo Bank AG'
WHERE id = 'default';

-- ---------------------------------------------------------------
-- DEMO-KUNDEN erweitern: volle Adresse fuer Rechnungsschreibung
-- ---------------------------------------------------------------
UPDATE customer SET
    email          = 'kontakt@demo-kunde.de',
    contact_person = 'Erika Muster',
    strasse        = 'Kundenstraße 7',
    plz            = '80331',
    ort            = 'München',
    ust_idnr       = 'DE111222333'
WHERE id = 'cust-demo-de';

-- ---------------------------------------------------------------
-- MANUELLE AUSGANGSRECHNUNGEN (source='manual') - Demo fuer Rechnungsschreibung
-- Zwei Beispiel-Rechnungen mit je 2 Positionen.
-- ---------------------------------------------------------------
INSERT OR IGNORE INTO belegtransaktion
    (id, type, customer_id, date, month, year, invoice_number,
     brutto, netto, ust_amount, ust_rate,
     beleg_classification, payment_status, source, description)
VALUES
    ('btx-inv-demo-01', 'income', 'cust-demo-de', '2026-04-10', 4, 2026, '2026-001',
     2380.00, 2000.00, 380.00, 0.19,
     'rechnungsausgang', 'paid', 'manual',
     'Webentwicklung April 2026'),
    ('btx-inv-demo-02', 'income', 'cust-demo-de', '2026-05-15', 5, 2026, '2026-002',
     1547.00, 1300.00, 247.00, 0.19,
     'rechnungsausgang', 'open', 'manual',
     'Beratung + Support Mai 2026');

INSERT OR IGNORE INTO belegtransaktion_position
    (id, belegtransaktion_id, position_nr, description,
     quantity, unit_price_netto, ust_rate, total_netto, total_brutto)
VALUES
    ('btp-inv01-p1', 'btx-inv-demo-01', 1, 'Frontend-Entwicklung React',
     20.0, 90.00, 0.19, 1800.00, 2142.00),
    ('btp-inv01-p2', 'btx-inv-demo-01', 2, 'Projektmanagement',
     4.0, 50.00, 0.19, 200.00, 238.00),
    ('btp-inv02-p1', 'btx-inv-demo-02', 1, 'Beratung Digitalisierung',
     8.0, 100.00, 0.19, 800.00, 952.00),
    ('btp-inv02-p2', 'btx-inv-demo-02', 2, 'Support & Wartung (pauschal)',
     1.0, 500.00, 0.19, 500.00, 595.00);
