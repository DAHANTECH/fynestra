-- 084_dedup_index.sql
--
-- Live-Drive-Dedup vor Upload (Architektur D - "Dedup gegen ALLE Stufen",
-- docs/steuerpaket/gmail-scan-architektur.md Abschnitt D, Plan docs/ai/dedup-plan.md).
--
-- Eigene Registry "welcher Beleg existiert bereits" - BEWUSST getrennt von processed_message
-- (das bleibt die reine Gmail-Idempotenz-SSOT je Nachricht/Anhang). Zwei verschiedene Zustaende,
-- keine Vermischung (CLAUDE.md: keine zweite Wahrheit fuer denselben Zustand).
--
-- Befuellt durch (a) einmaligen Backfill des lokalen Belegdatenbank-/Inbox-Mirrors und
-- (b) jeden erfolgreichen Gmail-Import. Vor jedem Upload wird hier geprueft.
-- Additiv + idempotent.

CREATE TABLE IF NOT EXISTS dedup_index (
    id              TEXT PRIMARY KEY,
    -- SHA-256 der Datei-Bytes = Erstsicherung (eindeutig, faengt byte-gleiche Re-Uploads).
    -- UNIQUE -> Backfill/Record idempotent via INSERT OR IGNORE.
    source_sha256   TEXT NOT NULL UNIQUE,
    -- Fachlicher Zweitschluessel 'BELEGNR|BETRAG' (faengt RE-GERENDERTE PDFs, die der SHA verfehlt).
    -- NULL, wenn er aus dem Dateinamen nicht zuverlaessig bildbar war (nur SHA greift dann).
    -- KEIN UNIQUE: Kollisionen sind erwartet (gleiche Nr+Betrag bei verschiedenen Lieferanten) ->
    -- ein semantic-only-Treffer ist ein Review-KANDIDAT, kein stiller Skip (siehe Import-Pfad).
    semantic_key    TEXT,
    dedup_source    TEXT NOT NULL CHECK (dedup_source IN ('backfill', 'gmail_import')),
    -- Provenance/Audit: Dateiname bzw. Pfad (backfill) oder 'gmail_message_id:idx' (gmail_import).
    source_ref      TEXT,
    beleg_nr        TEXT,
    betrag          TEXT,   -- kanonisch '1.234,56EUR' (Audit/Debug; der Vergleich laeuft ueber semantic_key)
    ziel_dateiname  TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

-- SHA-Lookup (Erstsicherung).
CREATE INDEX IF NOT EXISTS idx_dedup_index_sha ON dedup_index (source_sha256);
-- Semantischer Lookup; partiell, weil NULL-Keys nie verglichen werden.
CREATE INDEX IF NOT EXISTS idx_dedup_index_semkey ON dedup_index (semantic_key)
    WHERE semantic_key IS NOT NULL;
