-- 102 - Nutzerentscheidungen im Steuerpaket als Datenmodell (Epic Übertragungsprotokoll-Upload,
-- Teilauftrag 2, Spezifikation docs/steuerpaket/spec-übertragungsprotokoll-upload.md).
--
-- Bisher standen Nutzerentscheidungen und handgeprüfte Belegfakten nur in
-- data/prüfstand_<Monat>.json im Datev-Repo und kamen erst beim Paketbau als Blätter ins Paket.
-- FYNESTRA wusste davon nichts: ein offener Punkt mit Versandhindernis hielt den Paketbau hier
-- nicht an. Ab jetzt ist diese Tabelle der eine Speicherort; die Paketsperre
-- (prüfe_offene_punkte) liest sie.
--
-- Beide Tabellen gelten je Monat und nur für das deutsche Paket. Der AT-Pfad hat eigenes Recht
-- und eigene Pakete; eine Erweiterung kommt als eigene Migration, statt heute Werte zuzulassen,
-- die nichts sperren würden.

CREATE TABLE IF NOT EXISTS tax_package_klaerung (
    id               TEXT PRIMARY KEY,
    country          TEXT NOT NULL DEFAULT 'DE' CHECK (country IN ('DE')),
    period_year      INTEGER NOT NULL CHECK (period_year BETWEEN 2000 AND 2100),
    period_kind      TEXT NOT NULL DEFAULT 'monat' CHECK (period_kind IN ('monat')),
    period_index     INTEGER NOT NULL CHECK (period_index BETWEEN 1 AND 12),
    -- Reihenfolge im Blatt Klärungsbedarf. Ohne sie wäre der Import nicht zeilengleich
    -- zurückzulesen, und das Paket ordnete die Punkte bei jedem Bau anders.
    position         INTEGER NOT NULL,
    punkt            TEXT NOT NULL CHECK (length(trim(punkt)) > 0),
    status           TEXT NOT NULL CHECK (status IN ('OFFEN', 'ERLEDIGT', 'HINWEIS')),
    -- Nur bei OFFEN wirksam. Bewusst unabhängig vom Status gespeichert: wird ein erledigter
    -- Punkt wieder geöffnet, sperrt er wie vorher, statt still als "kein Hindernis" zurückzukommen.
    versandhindernis INTEGER NOT NULL DEFAULT 1 CHECK (versandhindernis IN (0, 1)),
    sachverhalt      TEXT NOT NULL DEFAULT '',
    nächster_schritt TEXT NOT NULL DEFAULT '',
    -- ISO-Datum (YYYY-MM-DD) der Entscheidung oder Erledigung, im Blatt als TT.MM.JJJJ hinter
    -- dem Status ("ERLEDIGT 10.09.2026").
    -- IS statt =: date() liefert für Ungültiges NULL, und ein CHECK mit NULL gilt als erfüllt.
    entschieden_am   TEXT CHECK (entschieden_am IS NULL
                                 OR (length(entschieden_am) = 10
                                     AND date(entschieden_am) IS entschieden_am)),
    -- Klammerzusatz hinter dem Status im Blatt ("in DATEV, DATEV-ID erfasst"). Eigenes Feld,
    -- damit der Status selbst ein festes Vokabular bleibt und der Text trotzdem nicht verloren geht.
    status_zusatz    TEXT NOT NULL DEFAULT '',
    -- Herkunft: 'import:<Dateiname>' oder 'maske'.
    quelle           TEXT NOT NULL,
    deleted_at       TEXT,
    created_at       TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at       TEXT
);

-- Ein Punkt je Monat höchstens einmal lebendig. Eine weich gelöschte Zeile blockiert den Namen
-- nicht; der Import erkennt sie trotzdem und belebt sie nicht wieder.
CREATE UNIQUE INDEX IF NOT EXISTS uq_tax_package_klaerung_punkt
    ON tax_package_klaerung (country, period_year, period_kind, period_index, punkt)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_tax_package_klaerung_periode
    ON tax_package_klaerung (period_year, period_index);


-- Handgeprüfte Belegfakten je Beleg (Blatt Belegfakten). Alle Spalten der Quelle werden
-- übernommen, damit der Import ohne Verlust ist; Beträge bleiben Text, weil sie hier Fakten des
-- Dokuments sind und nirgends in eine Rechnung eingehen.
CREATE TABLE IF NOT EXISTS tax_package_belegfakt (
    id                 TEXT PRIMARY KEY,
    country            TEXT NOT NULL DEFAULT 'DE' CHECK (country IN ('DE')),
    period_year        INTEGER NOT NULL CHECK (period_year BETWEEN 2000 AND 2100),
    period_kind        TEXT NOT NULL DEFAULT 'monat' CHECK (period_kind IN ('monat')),
    period_index       INTEGER NOT NULL CHECK (period_index BETWEEN 1 AND 12),
    position           INTEGER NOT NULL,
    -- DATEV-Beleg-GUID.
    beleg_id           TEXT NOT NULL CHECK (length(trim(beleg_id)) > 0),
    rechnungsdatum     TEXT,
    aussteller         TEXT,
    rechnungsnummer    TEXT,
    brutto             TEXT,
    währung            TEXT,
    steuer_im_dokument TEXT,
    steuerwährung      TEXT,
    einordnung         TEXT NOT NULL DEFAULT '',
    dokumentnachweis   TEXT,
    steuerfreigabe     TEXT NOT NULL DEFAULT '',
    prüfhinweis        TEXT NOT NULL DEFAULT '',
    quelle             TEXT NOT NULL,
    deleted_at         TEXT,
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at         TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_tax_package_belegfakt_beleg
    ON tax_package_belegfakt (country, period_year, period_kind, period_index, beleg_id)
    WHERE deleted_at IS NULL;
