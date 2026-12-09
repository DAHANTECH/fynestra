-- 098_shipment_origin_keine_doppelte_steuerwahrheit.sql
--
-- Ein Beleg darf nicht gleichzeitig als österreichischer Ledger-Fall
-- (shipment_origin = 'AT') und als deutscher Umsatz (gesetzte tax_rate_id) zählen.
-- Sonst steht derselbe Umsatz in beiden Ausgangsseiten, und der Widerspruch ist in
-- keinem Bericht sichtbar: fetch_belegliste prüft die tax_rate_id VOR der
-- Ledger-Jurisdiktion, fetch_vat_ledger_view zählt die Ledger-Zeile weiter, und die
-- Lückenliste (tax_rate_id IS NULL AND NOT EXISTS vat_entry) verliert den Beleg
-- ebenfalls.
--
-- Der Trigger erzwingt die Invariante für alle Schreibpfade. Versandherkunft
-- und Rechnungssteuersatz sind unabhängig voneinander und können unterschiedliche
-- Steuergebiete betreffen. Eine Prüfung nur in einzelnen Aufrufern reicht nicht.
--
-- ABORT statt stiller Korrektur: ein Schreiber, der das versucht, hat eine falsche
-- Annahme; er soll scheitern und nicht heimlich etwas anderes schreiben.
--

-- Bestandsprüfung VOR den Triggern: die Trigger schützen nur künftige Schreibvorgänge.
-- Eine Datenbank, die die Regel bereits verletzt (etwa eine vor dieser Migration
-- beschriebene Kopie), bekäme sonst die Trigger und behielte den Widerspruch - er wäre
-- geschützt statt geheilt. Der CHECK schlägt dann fehl, die Migration läuft in einer
-- Transaktion und rollt zurück: die Datenbank sagt laut, dass sie aufgeräumt werden muss,
-- statt den Widerspruch stillschweigend zu konservieren.
CREATE TABLE _migration_098_bestandspruefung (
    ok INTEGER NOT NULL CHECK (ok = 1)
);
INSERT INTO _migration_098_bestandspruefung (ok)
SELECT CASE WHEN EXISTS (
    SELECT 1 FROM belegtransaktion
     WHERE shipment_origin = 'AT' AND tax_rate_id IS NOT NULL
) THEN 0 ELSE 1 END;
DROP TABLE _migration_098_bestandspruefung;

CREATE TRIGGER IF NOT EXISTS belegtransaktion_keine_doppelte_steuerwahrheit_insert
BEFORE INSERT ON belegtransaktion
WHEN NEW.shipment_origin = 'AT' AND NEW.tax_rate_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Beleg mit shipment_origin=AT darf keine tax_rate_id tragen (doppelte Steuerwahrheit)');
END;

CREATE TRIGGER IF NOT EXISTS belegtransaktion_keine_doppelte_steuerwahrheit_update
BEFORE UPDATE ON belegtransaktion
WHEN NEW.shipment_origin = 'AT' AND NEW.tax_rate_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Beleg mit shipment_origin=AT darf keine tax_rate_id tragen (doppelte Steuerwahrheit)');
END;
