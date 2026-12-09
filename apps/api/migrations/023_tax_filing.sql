-- 023_tax_filing.sql  (tax_filing - Abgabe-/Erledigt-Status als schlankes Overlay)
--
-- Status-Overlay UEBER die deterministisch berechneten Fristen (apps/web/src/lib/feiertage
-- + pages/tax-calendar/fristen.ts). Diese Tabelle speichert NICHT die Fristen selbst:
-- es gibt bewusst KEINE due_date-Spalte als zweite Wahrheit. Die Faelligkeit bleibt
-- einzige Wahrheit in fristen.ts; hier liegt nur der menschliche Abgabe-/Zahlungs-Status
-- je Frist, verbunden per strukturiertem Idempotenz-Schluessel (country+kind+Periode).
--
-- Warum kein volles PRD:412-tax_calendar_event-Modell: Der Steuerkalender (0cc11f8)
-- berechnet die Fristen client-seitig aus company_profile. Ein materialisiertes Event
-- mit due_date-Spalte + Reconcile/superseded waere eine zweite Datums-Wahrheit; die
-- tax_ledger-FK (PRD:411) haette keinen Gegenpart (kein Zahlungs-Modell existiert).
--
-- GoBD ohne Materialisierung (das wertvolle PRD:412-Detail bleibt erhalten):
-- faellig_at_filing + rule_version halten die zum Markier-Zeitpunkt gueltige Frist fest.
-- Weicht die spaeter neu berechnete Frist davon ab (neuer Feiertagssatz, geaenderte
-- §108-Auslegung), ist der Datumsdrift erkennbar - kein stiller Datumswechsel. Jede
-- Statusaenderung wird zusaetzlich in audit_log (017) protokolliert (ADR-015: Audit
-- statt Lock - die Belege/Buchungen bleiben editierbar, das Protokoll ist append-only).
--
-- Status-Vokabular kind-abhaengig (Fachregel): 'eingereicht' fuer UVA/OSS
-- (Abgabe an die Behoerde), 'bezahlt' fuer GewSt-Vorauszahlung (eine Zahlung laut
-- Vorauszahlungsbescheid, keine Abgabe). "offen" = keine Zeile (kein Default-Spam).

CREATE TABLE tax_filing (
    id                TEXT PRIMARY KEY,
    -- Strukturierter Idempotenz-Schluessel, vom Backend aus den Strukturfeldern gebaut,
    -- z.B. 'DE:uva:2025:M12', 'DE:oss:2026:Q1', 'DE:gewst_vz:2026:Q1'. UNIQUE -> ein
    -- Status je Frist, Upsert per Schluessel.
    idempotenz_key    TEXT NOT NULL UNIQUE,
    country           TEXT NOT NULL DEFAULT 'DE' CHECK (country IN ('DE', 'AT')),
    kind              TEXT NOT NULL CHECK (kind IN ('uva', 'oss', 'gewst_vz')),
    period_year       INTEGER NOT NULL,
    period_kind       TEXT NOT NULL CHECK (period_kind IN ('monat', 'quartal')),
    period_index      INTEGER NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('eingereicht', 'bezahlt')),
    erledigt_am       TEXT NOT NULL,                 -- Datum der Abgabe/Zahlung (ISO YYYY-MM-DD)
    faellig_at_filing TEXT,                          -- zum Markier-Zeitpunkt berechnete Frist (GoBD-Drift-Anker)
    rule_version      TEXT,                          -- Feiertags-/Regel-Version (Drift-Kontext)
    nachweis_ref      TEXT,                          -- optional: ELSTER-Transferticket / BOP-Bestaetigung
    note              TEXT,
    created_at        TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at        TEXT,
    -- Periodenindex passend zur Granularitaet (Monat 1..12, Quartal 1..4).
    CHECK (
        (period_kind = 'monat'   AND period_index BETWEEN 1 AND 12)
        OR (period_kind = 'quartal' AND period_index BETWEEN 1 AND 4)
    ),
    -- Status-Vokabular kind-abhaengig erzwingen (Backstop zur Repo-Logik).
    -- (Der kind<->period_kind-CHECK "OSS/GewSt nur quartalsweise" kommt additiv in
    --  Migration 024 - 023 wurde auf manchen Instanzen bereits ohne ihn angewandt und
    --  darf nicht nachtraeglich editiert werden.)
    CHECK (
        (kind IN ('uva', 'oss') AND status = 'eingereicht')
        OR (kind = 'gewst_vz' AND status = 'bezahlt')
    )
);
CREATE INDEX idx_tax_filing_year ON tax_filing(period_year);
