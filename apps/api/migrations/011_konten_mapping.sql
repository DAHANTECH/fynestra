-- Kontenrahmen und Zuordnung der Kategorien.

CREATE TABLE account (
    id             TEXT PRIMARY KEY,
    account_number TEXT NOT NULL,                     -- 4-stellig (SKR03/04)
    name           TEXT NOT NULL,
    type           TEXT NOT NULL CHECK (type IN ('aufwand', 'ertrag', 'privat', 'bestand')),
    skr_variant    TEXT NOT NULL DEFAULT 'SKR04' CHECK (skr_variant IN ('SKR03', 'SKR04')),
    is_active      INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);
CREATE UNIQUE INDEX idx_account_nr_variant ON account(account_number, skr_variant);

CREATE TABLE category_account_map (
    id          TEXT PRIMARY KEY,
    category_id TEXT NOT NULL REFERENCES category(id),
    account_id  TEXT NOT NULL REFERENCES account(id),
    ustva_kz    TEXT,                                 -- UStVA-Kennziffer; NULL = nicht UStVA-relevant (privat)
    is_default  INTEGER NOT NULL DEFAULT 1 CHECK (is_default IN (0, 1))
);
CREATE INDEX idx_cam_category ON category_account_map(category_id);
-- Hoechstens EIN Default je Kategorie (Single Source des Mappings).
CREATE UNIQUE INDEX idx_cam_one_default ON category_account_map(category_id) WHERE is_default = 1;

-- SKR04-Konten-Referenzdaten (nur die fuer das v1-/Demo-Mapping benoetigten).
INSERT OR IGNORE INTO account (id, account_number, name, type, skr_variant, is_active) VALUES
    ('acc-6837', '6837', 'Aufwendungen für die zeitlich befristete Überlassung von Rechten (Lizenzen, Konzessionen)', 'aufwand', 'SKR04', 1),
    ('acc-6805', '6805', 'Telefon',                                       'aufwand', 'SKR04', 1),
    ('acc-6815', '6815', 'Bürobedarf',                                    'aufwand', 'SKR04', 1),
    ('acc-6673', '6673', 'Reisekosten Unternehmer (Fahrtkosten)',         'aufwand', 'SKR04', 1),
    ('acc-6680', '6680', 'Reisekosten Unternehmer (Übernachtungs- und Reisenebenkosten)', 'aufwand', 'SKR04', 1),
    ('acc-6300', '6300', 'Sonstige betriebliche Aufwendungen',            'aufwand', 'SKR04', 1),
    ('acc-2100', '2100', 'Privatentnahmen allgemein',                     'privat',  'SKR04', 1);
