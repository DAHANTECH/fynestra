-- 116_eigene_rechnungen.sql
--
-- Eigene Rechnungen: Entwurf ohne Nummer, Nummer erst beim Finalisieren aus einem eigenen,
-- je Jahr lückenlosen Nummernkreis (FYR-JJJJ-NNNN), Storno als Gegenbeleg im selben Kreis.
--
-- Ein Entwurf ist kein Beleg: er liegt in eigenen Tabellen und zählt in keiner Auswertung.
-- Eine finalisierte Rechnung ist eine Ausgangsrechnung in belegtransaktion (type='income',
-- source='manual') mit Kopfzeile in eigene_rechnung. dokument_json hält den Rechnungsinhalt zum
-- Zeitpunkt des Finalisierens (Verkäufer, Kunde, Positionen, Summen); PDF und E-Rechnung entstehen
-- nur daraus, damit spätere Stammdatenänderungen eine ausgestellte Rechnung nie verändern.
--
-- Unveränderbarkeit: Trigger sperren Änderungen an Inhalt, Nummer und Positionen einer
-- finalisierten Rechnung sowie das Löschen. Erlaubt bleiben Zahlungsstatus und Zahltag.
-- Hinweis für spätere Migrationen: Wer belegtransaktion oder belegtransaktion_position neu aufbaut
-- (DROP/DELETE wie 113), muss die Trigger dieser Datei vorher entfernen und danach neu anlegen.
--
-- Additiv und idempotent: neue Tabellen und Trigger, keine Änderung bestehender Daten.

CREATE TABLE IF NOT EXISTS rechnung_entwurf (
    id                  TEXT PRIMARY KEY,
    customer_id         TEXT NOT NULL REFERENCES customer(id),
    steuerfall          TEXT NOT NULL DEFAULT 'inland'
                        CHECK (steuerfall IN ('inland', 'igl', 'ausfuhr', 'reverse_charge')),
    leistungsdatum      TEXT CHECK (leistungsdatum IS NULL OR leistungsdatum GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]'),
    titel               TEXT,
    notiz               TEXT,
    zahlungsziel_tage   INTEGER NOT NULL DEFAULT 14 CHECK (zahlungsziel_tage BETWEEN 0 AND 365),
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS rechnung_entwurf_position (
    id                  TEXT PRIMARY KEY,
    entwurf_id          TEXT NOT NULL REFERENCES rechnung_entwurf(id) ON DELETE CASCADE,
    position_nr         INTEGER NOT NULL CHECK (position_nr >= 1),
    description         TEXT NOT NULL,
    quantity            REAL NOT NULL CHECK (quantity > 0),
    einheit             TEXT NOT NULL DEFAULT 'Stk.',
    unit_price_netto    REAL NOT NULL CHECK (unit_price_netto >= 0),
    ust_rate            REAL NOT NULL CHECK (ust_rate IN (0, 0.07, 0.19)),
    UNIQUE (entwurf_id, position_nr)
);

CREATE INDEX IF NOT EXISTS idx_rep_entwurf ON rechnung_entwurf_position(entwurf_id);

-- Letzte vergebene laufende Nummer je Jahr. Wird nur in derselben Transaktion erhöht, die die
-- Rechnung anlegt: scheitert das Finalisieren, bleibt die Nummer unverbraucht.
CREATE TABLE IF NOT EXISTS rechnung_nummernkreis (
    jahr                INTEGER PRIMARY KEY CHECK (jahr BETWEEN 2000 AND 2100),
    letzte_nr           INTEGER NOT NULL CHECK (letzte_nr >= 0)
);

CREATE TABLE IF NOT EXISTS eigene_rechnung (
    belegtransaktion_id TEXT PRIMARY KEY REFERENCES belegtransaktion(id),
    nummer              TEXT NOT NULL UNIQUE
                        CHECK (nummer GLOB 'FYR-[0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9]*'),
    jahr                INTEGER NOT NULL CHECK (jahr BETWEEN 2000 AND 2100),
    laufnummer          INTEGER NOT NULL CHECK (laufnummer >= 1),
    art                 TEXT NOT NULL CHECK (art IN ('rechnung', 'storno')),
    storno_von          TEXT UNIQUE REFERENCES eigene_rechnung(belegtransaktion_id),
    steuerfall          TEXT NOT NULL
                        CHECK (steuerfall IN ('inland', 'igl', 'ausfuhr', 'reverse_charge')),
    rechnungsdatum      TEXT NOT NULL CHECK (rechnungsdatum GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]'),
    leistungsdatum      TEXT NOT NULL CHECK (leistungsdatum GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]'),
    zahlungsziel_tage   INTEGER NOT NULL CHECK (zahlungsziel_tage BETWEEN 0 AND 365),
    dokument_json       TEXT NOT NULL,
    entwurf_id          TEXT,
    finalisiert_am      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (jahr, laufnummer),
    CHECK ((art = 'storno') = (storno_von IS NOT NULL)),
    CHECK (substr(nummer, 5, 4) = CAST(jahr AS TEXT))
);

-- Archivierte Factur-X-PDF je Rechnung: einmal erzeugt, danach nie neu gerendert.
CREATE TABLE IF NOT EXISTS eigene_rechnung_dokument (
    belegtransaktion_id TEXT PRIMARY KEY REFERENCES eigene_rechnung(belegtransaktion_id),
    pdf_datei           TEXT NOT NULL,
    pdf_sha256          TEXT NOT NULL CHECK (length(pdf_sha256) = 64),
    xml_sha256          TEXT NOT NULL CHECK (length(xml_sha256) = 64),
    erzeugt_am          TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Versand nur als Entwurf (.eml); je Entwurf der SHA-256 des angehängten PDF.
CREATE TABLE IF NOT EXISTS eigene_rechnung_versand (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    belegtransaktion_id TEXT NOT NULL REFERENCES eigene_rechnung(belegtransaktion_id),
    erstellt_am         TEXT NOT NULL DEFAULT (datetime('now')),
    empfaenger          TEXT NOT NULL,
    betreff             TEXT NOT NULL,
    pdf_sha256          TEXT NOT NULL CHECK (length(pdf_sha256) = 64),
    eml_sha256          TEXT NOT NULL CHECK (length(eml_sha256) = 64)
);

CREATE INDEX IF NOT EXISTS idx_erv_beleg ON eigene_rechnung_versand(belegtransaktion_id);

CREATE TRIGGER IF NOT EXISTS eigene_rechnung_unveraenderlich
BEFORE UPDATE ON eigene_rechnung
BEGIN
    SELECT RAISE(ABORT, 'Finalisierte Rechnung ist unveränderlich (Storno als Gegenbeleg)');
END;

CREATE TRIGGER IF NOT EXISTS eigene_rechnung_nicht_loeschen
BEFORE DELETE ON eigene_rechnung
BEGIN
    SELECT RAISE(ABORT, 'Finalisierte Rechnung darf nicht gelöscht werden');
END;

CREATE TRIGGER IF NOT EXISTS eigene_rechnung_beleg_unveraenderlich
-- customer_id bleibt änderbar: die Dublettenzusammenführung hängt Belege um; Empfänger der
-- ausgestellten Rechnung bleibt der im dokument_json festgehaltene Kunde.
BEFORE UPDATE OF type, source, date, month, year, invoice_number, brutto, netto,
                 ust_amount, ust_rate, currency, is_cancelled, description
ON belegtransaktion
WHEN EXISTS (SELECT 1 FROM eigene_rechnung WHERE belegtransaktion_id = OLD.id)
BEGIN
    SELECT RAISE(ABORT, 'Finalisierte Rechnung ist unveränderlich (Storno als Gegenbeleg)');
END;

CREATE TRIGGER IF NOT EXISTS eigene_rechnung_beleg_nicht_loeschen
BEFORE DELETE ON belegtransaktion
WHEN EXISTS (SELECT 1 FROM eigene_rechnung WHERE belegtransaktion_id = OLD.id)
BEGIN
    SELECT RAISE(ABORT, 'Finalisierte Rechnung darf nicht gelöscht werden');
END;

CREATE TRIGGER IF NOT EXISTS eigene_rechnung_position_kein_insert
BEFORE INSERT ON belegtransaktion_position
WHEN EXISTS (SELECT 1 FROM eigene_rechnung WHERE belegtransaktion_id = NEW.belegtransaktion_id)
BEGIN
    SELECT RAISE(ABORT, 'Positionen einer finalisierten Rechnung sind unveränderlich');
END;

CREATE TRIGGER IF NOT EXISTS eigene_rechnung_position_kein_update
BEFORE UPDATE ON belegtransaktion_position
WHEN EXISTS (SELECT 1 FROM eigene_rechnung WHERE belegtransaktion_id = OLD.belegtransaktion_id)
BEGIN
    SELECT RAISE(ABORT, 'Positionen einer finalisierten Rechnung sind unveränderlich');
END;

CREATE TRIGGER IF NOT EXISTS eigene_rechnung_position_kein_delete
BEFORE DELETE ON belegtransaktion_position
WHEN EXISTS (SELECT 1 FROM eigene_rechnung WHERE belegtransaktion_id = OLD.belegtransaktion_id)
BEGIN
    SELECT RAISE(ABORT, 'Positionen einer finalisierten Rechnung sind unveränderlich');
END;

CREATE TRIGGER IF NOT EXISTS eigene_rechnung_dokument_einmalig
BEFORE UPDATE ON eigene_rechnung_dokument
BEGIN
    SELECT RAISE(ABORT, 'Archivierte Rechnungs-PDF ist unveränderlich');
END;

CREATE TRIGGER IF NOT EXISTS eigene_rechnung_dokument_nicht_loeschen
BEFORE DELETE ON eigene_rechnung_dokument
BEGIN
    SELECT RAISE(ABORT, 'Archivierte Rechnungs-PDF darf nicht gelöscht werden');
END;

CREATE TRIGGER IF NOT EXISTS eigene_rechnung_versand_nur_anfuegen
BEFORE UPDATE ON eigene_rechnung_versand
BEGIN
    SELECT RAISE(ABORT, 'Versandprotokoll ist nur fortschreibbar');
END;

CREATE TRIGGER IF NOT EXISTS eigene_rechnung_versand_nicht_loeschen
BEFORE DELETE ON eigene_rechnung_versand
BEGIN
    SELECT RAISE(ABORT, 'Versandprotokoll ist nur fortschreibbar');
END;
