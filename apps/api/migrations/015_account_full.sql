-- Ergänzende Konten des SKR04-Kontenrahmens.

INSERT OR IGNORE INTO account (id, account_number, name, type, skr_variant, is_active) VALUES
    -- Erloese (Einnahmen-Geruest EU-B2C/OSS)
    ('acc-4400', '4400', 'Erloese 19 % USt',                                           'ertrag', 'SKR04', 1),
    ('acc-4320', '4320', 'Erloese aus im anderen EU-Land steuerpfl. sonstigen Leistungen', 'ertrag', 'SKR04', 1),
    ('acc-4120', '4120', 'Steuerfreie Umsaetze § 4 Nr. 1a UStG',                        'ertrag', 'SKR04', 1),
    ('acc-4125', '4125', 'Steuerfreie innergemeinschaftliche Lieferungen § 4 Nr. 1b UStG', 'ertrag', 'SKR04', 1),
    ('acc-4200', '4200', 'Erloese (ohne USt-Spezifizierung)',                          'ertrag', 'SKR04', 1),
    -- Wareneinsatz / Fremdleistung / EU-Einkauf
    ('acc-5200', '5200', 'Wareneingang',                                               'aufwand', 'SKR04', 1),
    ('acc-5400', '5400', 'Wareneingang (separat gefuehrt)',                            'aufwand', 'SKR04', 1),
    ('acc-5100', '5100', 'Einkauf Roh-, Hilfs- und Betriebsstoffe',                    'aufwand', 'SKR04', 1),
    ('acc-5900', '5900', 'Fremdleistungen',                                            'aufwand', 'SKR04', 1),
    ('acc-5925', '5925', 'Leistungen ausl. Unternehmer 19 % VSt/USt (Reverse Charge)', 'aufwand', 'SKR04', 1),
    ('acc-5923', '5923', 'Sonstige Leistungen EU-Unternehmer (Reverse Charge)',        'aufwand', 'SKR04', 1),
    -- Betriebsaufwand
    ('acc-6600', '6600', 'Werbekosten',                                                'aufwand', 'SKR04', 1),
    ('acc-6800', '6800', 'Porto',                                                      'aufwand', 'SKR04', 1),
    ('acc-6740', '6740', 'Ausgangsfrachten',                                           'aufwand', 'SKR04', 1),
    ('acc-6710', '6710', 'Verpackungsmaterial',                                        'aufwand', 'SKR04', 1),
    ('acc-6810', '6810', 'Telefax und Internetkosten',                                 'aufwand', 'SKR04', 1),
    ('acc-6845', '6845', 'Werkzeuge und Kleingeraete',                                 'aufwand', 'SKR04', 1),
    ('acc-6821', '6821', 'Fortbildungskosten',                                         'aufwand', 'SKR04', 1),
    ('acc-6825', '6825', 'Rechts- und Beratungskosten',                               'aufwand', 'SKR04', 1),
    ('acc-6640', '6640', 'Bewirtungskosten',                                           'aufwand', 'SKR04', 1),
    ('acc-6570', '6570', 'Sonstige Kfz-Kosten',                                        'aufwand', 'SKR04', 1),
    ('acc-6850', '6850', 'Sonstiger Betriebsbedarf',                                   'aufwand', 'SKR04', 1),
    ('acc-6855', '6855', 'Nebenkosten des Geldverkehrs',                               'aufwand', 'SKR04', 1),
    -- Privat / Steuer / Durchlauf
    ('acc-2200', '2200', 'Privateinlagen',                                             'privat',  'SKR04', 1),
    ('acc-1406', '1406', 'Abziehbare Vorsteuer 19 %',                                  'bestand', 'SKR04', 1),
    ('acc-3806', '3806', 'Umsatzsteuer 19 %',                                          'bestand', 'SKR04', 1),
    ('acc-1370', '1370', 'Durchlaufende Posten',                                       'bestand', 'SKR04', 1),
    ('acc-1486', '1486', 'Verrechnungskonto Gewinnermittlung § 4/3',                   'bestand', 'SKR04', 1);
