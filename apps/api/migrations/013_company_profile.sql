-- Unternehmensprofil; persönliche Stammdaten werden je Installation hinterlegt.

CREATE TABLE company_profile (
    id                                TEXT PRIMARY KEY NOT NULL CHECK (id = 'default'),  -- Singleton (NOT NULL: SQLite-PK erlaubt sonst mehrere NULLs)
    legal_form                        TEXT NOT NULL CHECK (legal_form IN ('EU', 'GmbH')),  -- EU = Einzelunternehmen
    ust_mode                          TEXT NOT NULL CHECK (ust_mode IN ('ist', 'soll')),
    ust_rhythm                        TEXT NOT NULL CHECK (ust_rhythm IN ('m', 'q', 'n', 'kleinunternehmer')),
    kleinunternehmer_19               INTEGER NOT NULL DEFAULT 0 CHECK (kleinunternehmer_19 IN (0, 1)),
    dauerfristverlaengerung_aktiv     INTEGER NOT NULL DEFAULT 0 CHECK (dauerfristverlaengerung_aktiv IN (0, 1)),
    sondervorauszahlung_betrag        REAL,                          -- 1/11 der Vorjahres-Zahllast (bei Dauerfrist)
    oss_aktiv                         INTEGER NOT NULL DEFAULT 0 CHECK (oss_aktiv IN (0, 1)),
    -- OSS-§3c-Status getrennt (kein Sammel-Flag), siehe PRD Z.671
    threshold_exceeded_previous_year  INTEGER NOT NULL DEFAULT 0 CHECK (threshold_exceeded_previous_year IN (0, 1)),
    threshold_exceeded_current_year   INTEGER NOT NULL DEFAULT 0 CHECK (threshold_exceeded_current_year IN (0, 1)),
    waiver_active_until               TEXT,                          -- freiwilliger Verzicht §3c Abs.4 S.2 (Datum/Jahr)
    oss_pflicht_ab                    TEXT,                          -- abgeleiteter Eintrittszeitpunkt
    oss_registrierung_datum           TEXT,
    oss_wirksamkeitsquartal           TEXT,
    bzst_oss_nr                       TEXT,                          -- BZSt-OSS-Registriernummer
    gewst_active                      INTEGER NOT NULL DEFAULT 0 CHECK (gewst_active IN (0, 1)),
    gewst_hebesatz                    REAL,                          -- in Prozent (z.B. 410.0 = Berlin)
    skr_variant                       TEXT NOT NULL DEFAULT 'SKR04' CHECK (skr_variant IN ('SKR03', 'SKR04')),
    wirtschaftsjahr_start             TEXT NOT NULL DEFAULT '01-01', -- MM-TT
    wirtschaftsjahr_ende              TEXT NOT NULL DEFAULT '12-31',
    gobd_stichtag                     TEXT,                          -- NULL = keine Festschreibung; Altbelege davor = Backfill
    finanzamt_nr                      TEXT,
    bundesland                        TEXT,                          -- ISO-Kuerzel (z.B. BE) fuer Feiertage
    st_nr_de                          TEXT,
    ust_idnr                          TEXT,
    st_nr_at                          TEXT,                          -- optionale Zweitland-Pflicht (nur wenn hinterlegt)
    created_at                        TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at                        TEXT
);
