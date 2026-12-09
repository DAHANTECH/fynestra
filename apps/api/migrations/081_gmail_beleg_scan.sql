-- 081_gmail_beleg_scan.sql
--
-- Gmail-Beleg-Scan (Option C, docs/steuerpaket/gmail-scan-architektur.md):
--   scan_job          = Job-Status + Vollstaendigkeit (eine Wahrheit, kein Sheet-Polling).
--   processed_message = Idempotenz-SSOT je Gmail-Nachricht/Anhang (kein Doppel-/verlorener Beleg
--                       ueber Re-Runs/ueberlappende Zeitraeume hinweg).
-- Additiv + idempotent.

CREATE TABLE IF NOT EXISTS scan_job (
    job_id            TEXT PRIMARY KEY,
    mode              TEXT NOT NULL CHECK (mode IN ('monat', 'quartal', 'zeitraum', 'retrospektiv', 'neu')),
    period_from       TEXT,   -- ISO-Datum; NULL bei retrospektiv (gesamter Bestand)
    period_to         TEXT,
    datumskriterium   TEXT NOT NULL DEFAULT 'rechnungsdatum' CHECK (datumskriterium IN ('rechnungsdatum')),
    -- 'vollstaendig' nur wenn manuell-Queue dieser Periode leer ist, sonst 'offene_klaerung' (kein Scheinnachweis).
    status            TEXT NOT NULL CHECK (status IN ('queued', 'running', 'vollstaendig', 'offene_klaerung', 'error', 'cancelled')),
    cursor            TEXT,   -- Resume-Cursor (z.B. zuletzt verarbeiteter Monat/Message) fuer Wiederaufnahme
    gesehen           INTEGER NOT NULL DEFAULT 0 CHECK (gesehen   >= 0),
    neu               INTEGER NOT NULL DEFAULT 0 CHECK (neu       >= 0),
    dubletten         INTEGER NOT NULL DEFAULT 0 CHECK (dubletten >= 0),
    verworfen         INTEGER NOT NULL DEFAULT 0 CHECK (verworfen >= 0),
    manuell           INTEGER NOT NULL DEFAULT 0 CHECK (manuell   >= 0),
    error             TEXT,
    heartbeat_at      TEXT,   -- fuer Stale-Erkennung verwaister 'running'-Jobs
    created_at        TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at        TEXT
);

CREATE INDEX IF NOT EXISTS idx_scan_job_status ON scan_job (status);

CREATE TABLE IF NOT EXISTS processed_message (
    id                TEXT PRIMARY KEY,
    gmail_message_id  TEXT NOT NULL,
    attachment_idx    INTEGER NOT NULL DEFAULT 0,
    source_sha256     TEXT,   -- Hash der Anhang-Bytes (Zweitsicherung neben dem Quell-Key)
    beleg_typ         TEXT CHECK (beleg_typ IS NULL OR beleg_typ IN ('EK', 'AR', 'EB', 'SO')),
    ziel_dateiname    TEXT,
    rechnungsdatum    TEXT,
    period_label      TEXT,   -- z.B. '2026-Q1' / '2026-03' fuer die Vollstaendigkeits-Kopplung
    -- 'claimed' = atomar reserviert VOR den Side-Effects (PDF/Drive), wird danach finalisiert.
    status            TEXT NOT NULL DEFAULT 'verarbeitet'
                          CHECK (status IN ('claimed', 'verarbeitet', 'dublette', 'verworfen', 'manuell', 'invalidiert')),
    job_id            TEXT,
    processed_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (gmail_message_id, attachment_idx)
);

CREATE INDEX IF NOT EXISTS idx_processed_message_period ON processed_message (period_label);
CREATE INDEX IF NOT EXISTS idx_processed_message_status ON processed_message (status);
