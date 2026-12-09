-- 099_shipment_origin_state.sql
--
-- Warum die Herkunft so aussieht, wie sie aussieht.
--
-- `shipment_origin` allein kann zwei Dinge nicht auseinanderhalten, die beide als
-- leeres Feld enden: "hier bewegt sich keine Ware" (Fördermitgliedschaft,
-- Zahlungsposition - leer ist richtig) und "die Herkunft liess sich nicht bestimmen"
-- (Produkt ohne Attributwert, gemischte Bestellung - leer ist eine Lücke). Ein
-- drittes kommt dazu: ein bewusst geleertes Feld, weil eine geprüfte Buchung der
-- Produktregel widerspricht, etwa bei einer belegten deutschen Ausfuhr.
--
-- Ohne diese Unterscheidung muss jeder Leser raten, und beide möglichen Annahmen
-- sind falsch. Behandelt man alles als Lücke, blockiert der Klassifikations-Guard
-- aus dem Versandherkunft-Slice auch Belege ohne Warenbewegung - eine
-- steuerpflichtige Zahlungsposition bekäme keine tax_rate_id und fehlte in der
-- UStVA. Behandelt man alles als in Ordnung, klassifiziert er unbekannte
-- Warenbewegungen automatisch als deutschen Umsatz. Beides hat der Codex-Review zum
-- Versandherkunft-Slice als P1 gemeldet, und beides war ohne dieses Feld nicht
-- gleichzeitig lösbar.
--
-- Zwei Regeln hängen an dem Feld:
--   1. Der Klassifikations-Guard blockiert nur 'unresolved', nicht 'no_goods'.
--   2. Der Resync heilt 'unresolved', sobald das Attribut gepflegt ist -
--      'verified' und 'verified_none' niemals, das sind fachliche Prüfungen.
--
-- NULL bleibt zulässig und heisst "nicht bestimmt": Belege ausserhalb von
-- WooCommerce, und Altbestand, den der Backfill nicht sicher einordnen kann. Kein
-- Leser darf aus NULL etwas ableiten - genau das war der Fehler, den dieses Feld
-- abschafft.

ALTER TABLE belegtransaktion ADD COLUMN shipment_origin_state TEXT;

-- Der Wertebereich gehört in die Datenbank, nicht in die Disziplin der Schreiber.
-- SQLite erlaubt kein nachträgliches ADD CONSTRAINT, ein Trigger leistet dasselbe
-- und gilt ebenso für Skripte und für Code, den es noch nicht gibt - dieselbe
-- Begründung wie bei Migration 098.
CREATE TRIGGER IF NOT EXISTS belegtransaktion_shipment_origin_state_insert
BEFORE INSERT ON belegtransaktion
WHEN NEW.shipment_origin_state IS NOT NULL
 AND NEW.shipment_origin_state NOT IN ('resolved', 'verified', 'verified_none',
                                       'no_goods', 'fibu_protected', 'unresolved')
BEGIN
    SELECT RAISE(ABORT, 'shipment_origin_state kennt diesen Wert nicht');
END;

CREATE TRIGGER IF NOT EXISTS belegtransaktion_shipment_origin_state_update
BEFORE UPDATE ON belegtransaktion
WHEN NEW.shipment_origin_state IS NOT NULL
 AND NEW.shipment_origin_state NOT IN ('resolved', 'verified', 'verified_none',
                                       'no_goods', 'fibu_protected', 'unresolved')
BEGIN
    SELECT RAISE(ABORT, 'shipment_origin_state kennt diesen Wert nicht');
END;

-- Zweite Invariante: die Zustände, die eine gesetzte Herkunft beschreiben, dürfen
-- nicht auf einem leeren Feld stehen, und umgekehrt. Sonst behauptet der Zustand
-- etwas, das der Wert nicht hergibt.
CREATE TRIGGER IF NOT EXISTS belegtransaktion_shipment_origin_state_stimmig_insert
BEFORE INSERT ON belegtransaktion
WHEN (NEW.shipment_origin_state IN ('resolved', 'verified') AND NEW.shipment_origin IS NULL)
  OR (NEW.shipment_origin_state IN ('verified_none', 'no_goods', 'fibu_protected', 'unresolved')
      AND NEW.shipment_origin IS NOT NULL)
BEGIN
    SELECT RAISE(ABORT, 'shipment_origin_state passt nicht zu shipment_origin');
END;

-- Beim UPDATE greift die Prüfung nur, wenn der Zustand in DIESEM Statement gesetzt
-- wird. Schreiber, die nur die Herkunft ändern, bleiben damit kompatibel.
-- Die gemeinsame Prüfung schützt alle Schreibpfade einheitlich.
CREATE TRIGGER IF NOT EXISTS belegtransaktion_shipment_origin_state_stimmig_update
BEFORE UPDATE ON belegtransaktion
WHEN NEW.shipment_origin_state IS NOT OLD.shipment_origin_state
 AND ((NEW.shipment_origin_state IN ('resolved', 'verified') AND NEW.shipment_origin IS NULL)
   OR (NEW.shipment_origin_state IN ('verified_none', 'no_goods', 'fibu_protected', 'unresolved')
       AND NEW.shipment_origin IS NOT NULL))
BEGIN
    SELECT RAISE(ABORT, 'shipment_origin_state passt nicht zu shipment_origin');
END;

-- Wer die Herkunft ändert, ohne den Zustand mitzuziehen, hinterlässt einen Zustand, der
-- etwas über einen Wert behauptet, den es so nicht mehr gibt. Statt das zu verbieten -
-- die fünf Schreiber oben tun es aus guten Gründen und wissen den neuen Zustand nicht -
-- wird der Zustand hier auf NULL gesetzt: "nicht bestimmt". Das ist die ehrliche Antwort
-- und genau der Zustand, aus dem kein Leser etwas ableiten darf. Der nächste Sync oder
-- ein Backfill trägt ihn wieder ein.
--
-- Rekursion ist kein Thema: SQLite hat `recursive_triggers` per Default aus (geprüft),
-- das innere UPDATE löst die Trigger also nicht erneut aus. Die Bedingung
-- `NEW.shipment_origin_state IS OLD.shipment_origin_state` sorgt zusätzlich dafür, dass
-- ein Statement, das beides setzt (Sync-Heilung, Backfill), hier nicht landet.
--
-- ⛔ Bekannte Grenze dieser Bedingung: sie erkennt "der Schreiber hat den Zustand
-- mitgezogen" am geänderten WERT, nicht daran, ob das Statement die Spalte gesetzt hat -
-- SQLite kann eine UPDATE-Spaltenliste in `WHEN` nicht abfragen. Schriebe ein Statement
-- die Herkunft von AT auf DE und dabei denselben Zustand `resolved`, verfiele der Zustand
-- trotzdem auf NULL (Codex-Review 25.08.2026, Runde 4, P1-4).
--
-- Erreichbar ist dieser Pfad nicht: es gibt genau zwei Schreiber des Zustands, und keiner
-- kann ihn auslösen. Der Backfill lässt die Herkunft unangetastet
-- (`SET shipment_origin_state = ? WHERE ... AND shipment_origin_state IS NULL`), und die
-- Sync-Revalidierung greift nur auf LEERER Herkunft (`REVALIDIERBAR`) - dort kann die
-- Herkunft sich nur von NULL auf einen Wert ändern, und dabei wechselt der Zustand
-- zwingend mit (`unresolved`/`no_goods`/`fibu_protected` -> `resolved`). Käme ein dritter Schreiber
-- dazu, der Herkunft und gleichbleibenden Zustand zusammen setzt, gehört diese Bedingung
-- vorher überprüft. Der Ausfall wäre gutartig: der Zustand verfiele auf NULL, und NULL ist
-- der Zustand, aus dem kein Leser etwas ableiten darf - der Beleg wird gesperrt, nicht
-- falsch klassifiziert.
CREATE TRIGGER IF NOT EXISTS belegtransaktion_shipment_origin_state_verfaellt
AFTER UPDATE OF shipment_origin ON belegtransaktion
WHEN NEW.shipment_origin IS NOT OLD.shipment_origin
 AND NEW.shipment_origin_state IS OLD.shipment_origin_state
 AND NEW.shipment_origin_state IS NOT NULL
BEGIN
    UPDATE belegtransaktion SET shipment_origin_state = NULL WHERE id = NEW.id;
END;
