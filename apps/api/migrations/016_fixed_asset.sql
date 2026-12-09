-- Anlagevermögen und Abschreibungen.

CREATE TABLE fixed_asset (
    id                  TEXT PRIMARY KEY,
    asset_number        TEXT,
    bezeichnung         TEXT NOT NULL,
    anschaffungsdatum   TEXT NOT NULL,                  -- YYYY-MM-DD
    ak_hk_netto         REAL NOT NULL CHECK (ak_hk_netto >= 0),  -- Anschaffungs-/Herstellungskosten netto
    nutzungsdauer_jahre INTEGER NOT NULL CHECK (nutzungsdauer_jahre >= 1),
    afa_methode         TEXT NOT NULL DEFAULT 'linear' CHECK (afa_methode IN ('linear', 'degressiv')),
    gwg_typ             TEXT NOT NULL DEFAULT 'kein' CHECK (gwg_typ IN ('kein', 'sofort', 'sammelposten')),
    account_id          TEXT REFERENCES account(id),    -- Anlage-/Abschreibungskonto (nullable in v1)
    biz_share           REAL NOT NULL DEFAULT 1.0 CHECK (biz_share >= 0 AND biz_share <= 1),
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Materialisierte AfA-Reihe (festschreibbar, GoBD): NICHT bei jedem reports-Aufruf neu
-- gerechnet. Korrektur eines festgeschriebenen Jahres nur ueber reversal_of (Folgejahr),
-- nie stiller Overwrite (PRD Z.669).
CREATE TABLE fixed_asset_afa (
    id                TEXT PRIMARY KEY,
    fixed_asset_id    TEXT NOT NULL REFERENCES fixed_asset(id),
    jahr              INTEGER NOT NULL,
    afa_betrag        REAL NOT NULL,
    restbuchwert_ende REAL NOT NULL,
    regel_version     TEXT,                              -- z.B. 'linear/ND5'
    is_locked         INTEGER NOT NULL DEFAULT 0 CHECK (is_locked IN (0, 1)),
    reversal_of       TEXT REFERENCES fixed_asset_afa(id)
);
CREATE INDEX idx_fa_afa_asset ON fixed_asset_afa(fixed_asset_id);
-- Hoechstens eine aktive (nicht-reversal) AfA-Zeile je Anlagegut/Jahr.
CREATE UNIQUE INDEX idx_fa_afa_asset_jahr ON fixed_asset_afa(fixed_asset_id, jahr) WHERE reversal_of IS NULL;

-- Sammelposten-Pool (§ 6 Abs. 2a EStG, 250,01-1.000 EUR netto, 5 Jahre/20%).
-- Schema vorhanden; die Pool-Mechanik (5 feste Jahresraten als fixed_asset_afa) ist
-- Forward-Extension (v1 nutzt Sofort-GWG bis 800).
CREATE TABLE gwg_pool (
    id         TEXT PRIMARY KEY,
    pool_jahr  INTEGER NOT NULL UNIQUE,
    summe_ak   REAL NOT NULL DEFAULT 0,
    account_id TEXT REFERENCES account(id)
);
