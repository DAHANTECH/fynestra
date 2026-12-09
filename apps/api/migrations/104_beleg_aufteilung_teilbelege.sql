-- 104_beleg_aufteilung_teilbelege.sql
--
-- Teilbelege für Bestellungen, die ab zwei Ländern versendet werden (Plan Versandherkunft,
-- Abschnitt 9, Option B, Slice P2-5).
--
-- Eine Bestellung mit Palette ab Österreich und Kristall ab Deutschland hat keine einzelne
-- Herkunft. Jeder Steuerleser rechnet aber mit dem Belegkopf als Einheit: ein Betrag, eine
-- Herkunft, ein Steuersatz. Statt alle Leser auf Positionen umzustellen, entsteht je Herkunft
-- ein eigener Belegkopf (Teilbeleg) mit derselben Bestell-ID und derselben Rechnungsnummer.
-- `beleg_aufteilung` hält fest, woraus die Teile stammen (Sendungen, Positionen) und auf welche
-- Bestellsumme sie sich beziehen.
--
-- Die Regeln stehen hier und nicht in den Schreibern, aus demselben Grund wie bei 098 bis 100:
-- ein Trigger gilt auch für Skripte und für Code, den es noch nicht gibt.

ALTER TABLE belegtransaktion ADD COLUMN teil TEXT;

CREATE TABLE IF NOT EXISTS beleg_aufteilung (
    source              TEXT NOT NULL,
    external_id         TEXT NOT NULL,
    -- Der Teil ist zugleich die Herkunft. Ein dritter Wert hätte keinen Meldungsweg.
    teil                TEXT NOT NULL CHECK (teil IN ('DE', 'AT')),
    -- Shiptastic-Sendungen des Teils als JSON-Liste, leer bei einer Aufteilung ohne Sendung.
    sendungs_ids        TEXT NOT NULL DEFAULT '[]',
    -- WooCommerce line_items[].id als JSON-Liste, nie die Positions-PK: der Sync baut die
    -- Positionen bei jedem Lauf neu auf.
    item_ids            TEXT NOT NULL,
    -- Versand, Gebühren und Rundungsrest liegen in diesem Teil (dem Teil mit der Palette).
    rest                INTEGER NOT NULL CHECK (rest IN (0, 1)),
    netto_cent          INTEGER NOT NULL,
    steuer_cent         INTEGER NOT NULL,
    quelle              TEXT NOT NULL CHECK (quelle IN ('sendung', 'vorläufig', 'owner')),
    zustand             TEXT NOT NULL CHECK (zustand IN ('resolved', 'verified')),
    -- Bestellsumme bei der Entscheidung. Weicht die Bestellung später davon ab, meldet der Sync
    -- eine Steuerdrift, statt die Teile still neu zu rechnen.
    bestell_netto_cent  INTEGER NOT NULL,
    bestell_steuer_cent INTEGER NOT NULL,
    entschieden_am      TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (source, external_id, teil)
);

-- Ein Beleg je Bestellung und Teil. Das ersetzt die Annahme des Syncs "eine Zeile je
-- Bestell-ID" (`external_id = ? LIMIT 1`) durch eine Regel der Datenbank. COALESCE, weil SQLite
-- NULL in einem eindeutigen Index nie als gleich ansieht: ohne ihn dürften beliebig viele
-- ungeteilte Belege dieselbe Bestellung tragen. Nur WooCommerce, dort ist die Bestell-ID die
-- Identität des Belegs. Bei bestehenden Dubletten scheitert die Migration und rollt zurück.
CREATE UNIQUE INDEX IF NOT EXISTS ux_belegtransaktion_bestellung_teil
    ON belegtransaktion (source, external_id, COALESCE(teil, ''))
 WHERE source = 'woocommerce' AND external_id IS NOT NULL;

-- Ein Teilbeleg braucht seine Aufteilungszeile mit demselben Betrag auf den Cent, und seine
-- Herkunft ist sein Teil. Ein ungeteilter Beleg und Teilbelege derselben Bestellung schliessen
-- sich aus, sonst stünde der Umsatz doppelt in den Kennzahlen. Die Prüfung läuft für jede
-- Zeile mit Bestell-ID in beide Richtungen: ein neuer Teilbeleg neben einem ungeteilten Beleg
-- scheitert ebenso wie ein neuer ungeteilter Beleg neben Teilbelegen.
CREATE TRIGGER IF NOT EXISTS belegtransaktion_teilbeleg_insert
BEFORE INSERT ON belegtransaktion
WHEN NEW.teil IS NOT NULL OR NEW.external_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Teilbeleg: teil kennt nur DE und AT')
     WHERE NEW.teil IS NOT NULL AND NEW.teil NOT IN ('DE', 'AT');
    SELECT RAISE(ABORT, 'Teilbeleg: die Herkunft muss dem Teil entsprechen')
     WHERE NEW.teil IS NOT NULL AND NEW.shipment_origin IS NOT NEW.teil;
    SELECT RAISE(ABORT, 'Teilbeleg ohne passende Aufteilung (Teil oder Betrag auf den Cent)')
     WHERE NEW.teil IS NOT NULL AND NOT EXISTS (
         SELECT 1 FROM beleg_aufteilung a
          WHERE a.source = NEW.source AND a.external_id = NEW.external_id AND a.teil = NEW.teil
            AND a.netto_cent = CAST(ROUND(NEW.netto * 100) AS INTEGER)
            AND a.steuer_cent = CAST(ROUND(NEW.ust_amount * 100) AS INTEGER));
    SELECT RAISE(ABORT, 'Bestellung hätte einen ungeteilten Beleg und Teilbelege zugleich')
     WHERE EXISTS (
         SELECT 1 FROM belegtransaktion b
          WHERE b.source = NEW.source AND b.external_id = NEW.external_id
            AND (b.teil IS NULL) <> (NEW.teil IS NULL));
END;

-- Dieselben Regeln beim Ändern. `UPDATE OF` feuert, sobald eine der Spalten in der SET-Liste
-- steht, auch ohne Wertänderung; die Prüfungen sind dann einfach erfüllt. Ein Teilbeleg wird
-- nie wieder ungeteilt: sonst trüge eine Zeile den Teilbetrag als ganze Bestellung.
CREATE TRIGGER IF NOT EXISTS belegtransaktion_teilbeleg_update
BEFORE UPDATE OF teil, source, external_id, netto, ust_amount, shipment_origin ON belegtransaktion
WHEN NEW.teil IS NOT NULL OR OLD.teil IS NOT NULL OR NEW.external_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Teilbeleg lässt sich nicht in einen ungeteilten Beleg zurückverwandeln')
     WHERE OLD.teil IS NOT NULL AND NEW.teil IS NULL;
    SELECT RAISE(ABORT, 'Teilbeleg: teil kennt nur DE und AT')
     WHERE NEW.teil IS NOT NULL AND NEW.teil NOT IN ('DE', 'AT');
    SELECT RAISE(ABORT, 'Teilbeleg: die Herkunft muss dem Teil entsprechen')
     WHERE NEW.teil IS NOT NULL AND NEW.shipment_origin IS NOT NEW.teil;
    SELECT RAISE(ABORT, 'Teilbeleg ohne passende Aufteilung (Teil oder Betrag auf den Cent)')
     WHERE NEW.teil IS NOT NULL AND NOT EXISTS (
         SELECT 1 FROM beleg_aufteilung a
          WHERE a.source = NEW.source AND a.external_id = NEW.external_id AND a.teil = NEW.teil
            AND a.netto_cent = CAST(ROUND(NEW.netto * 100) AS INTEGER)
            AND a.steuer_cent = CAST(ROUND(NEW.ust_amount * 100) AS INTEGER));
    SELECT RAISE(ABORT, 'Bestellung hätte einen ungeteilten Beleg und Teilbelege zugleich')
     WHERE EXISTS (
         SELECT 1 FROM belegtransaktion b
          WHERE b.id <> NEW.id AND b.source = NEW.source AND b.external_id = NEW.external_id
            AND (b.teil IS NULL) <> (NEW.teil IS NULL));
END;

-- Summe der Teile gleich Bestellsumme auf den Cent. SQLite prüft Trigger je Zeile und kennt
-- keine aufgeschobene Prüfung bis zum Commit: nach dem ersten von zwei Teilen stimmt die Summe
-- zwangsläufig noch nicht. Geprüft wird deshalb, sobald zu jeder Aufteilungszeile ein
-- Teilbeleg steht. Die Aufteilung ist dann abgeschlossen (siehe unten), und jeder weitere
-- Schreibvorgang an einem Teilbetrag muss die Summe halten. Stornierte Teile zählen mit: ein
-- Storno trifft immer alle Teile gemeinsam und lässt die Beträge stehen.
CREATE TRIGGER IF NOT EXISTS belegtransaktion_teile_summe_insert
AFTER INSERT ON belegtransaktion
WHEN NEW.teil IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Summe der Teilbelege weicht von der Bestellsumme ab')
      FROM beleg_aufteilung a
     WHERE a.source = NEW.source AND a.external_id = NEW.external_id AND a.teil = NEW.teil
       AND (SELECT COUNT(*) FROM belegtransaktion b
             WHERE b.source = NEW.source AND b.external_id = NEW.external_id
               AND b.teil IS NOT NULL)
         = (SELECT COUNT(*) FROM beleg_aufteilung x
             WHERE x.source = NEW.source AND x.external_id = NEW.external_id)
       AND ((SELECT SUM(CAST(ROUND(b.netto * 100) AS INTEGER)) FROM belegtransaktion b
              WHERE b.source = NEW.source AND b.external_id = NEW.external_id
                AND b.teil IS NOT NULL) IS NOT a.bestell_netto_cent
         OR (SELECT SUM(CAST(ROUND(b.ust_amount * 100) AS INTEGER)) FROM belegtransaktion b
              WHERE b.source = NEW.source AND b.external_id = NEW.external_id
                AND b.teil IS NOT NULL) IS NOT a.bestell_steuer_cent);
END;

CREATE TRIGGER IF NOT EXISTS belegtransaktion_teile_summe_update
AFTER UPDATE OF teil, source, external_id, netto, ust_amount ON belegtransaktion
WHEN NEW.teil IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Summe der Teilbelege weicht von der Bestellsumme ab')
      FROM beleg_aufteilung a
     WHERE a.source = NEW.source AND a.external_id = NEW.external_id AND a.teil = NEW.teil
       AND (SELECT COUNT(*) FROM belegtransaktion b
             WHERE b.source = NEW.source AND b.external_id = NEW.external_id
               AND b.teil IS NOT NULL)
         = (SELECT COUNT(*) FROM beleg_aufteilung x
             WHERE x.source = NEW.source AND x.external_id = NEW.external_id)
       AND ((SELECT SUM(CAST(ROUND(b.netto * 100) AS INTEGER)) FROM belegtransaktion b
              WHERE b.source = NEW.source AND b.external_id = NEW.external_id
                AND b.teil IS NOT NULL) IS NOT a.bestell_netto_cent
         OR (SELECT SUM(CAST(ROUND(b.ust_amount * 100) AS INTEGER)) FROM belegtransaktion b
              WHERE b.source = NEW.source AND b.external_id = NEW.external_id
                AND b.teil IS NOT NULL) IS NOT a.bestell_steuer_cent);
END;

-- Eine Aufteilung entsteht vollständig vor ihren Teilbelegen: alle Zeilen mit derselben
-- Bestellsumme, genau ein Teil mit dem Rest, und keine neue Zeile mehr, sobald Teilbelege
-- stehen (sonst verschöbe sich der Zeitpunkt der Summenprüfung).
CREATE TRIGGER IF NOT EXISTS beleg_aufteilung_insert
BEFORE INSERT ON beleg_aufteilung
BEGIN
    SELECT RAISE(ABORT, 'Aufteilung: alle Teile einer Bestellung brauchen dieselbe Bestellsumme')
     WHERE EXISTS (
         SELECT 1 FROM beleg_aufteilung a
          WHERE a.source = NEW.source AND a.external_id = NEW.external_id
            AND (a.bestell_netto_cent IS NOT NEW.bestell_netto_cent
                 OR a.bestell_steuer_cent IS NOT NEW.bestell_steuer_cent));
    SELECT RAISE(ABORT, 'Aufteilung: nur ein Teil trägt den Rest')
     WHERE NEW.rest = 1 AND EXISTS (
         SELECT 1 FROM beleg_aufteilung a
          WHERE a.source = NEW.source AND a.external_id = NEW.external_id AND a.rest = 1);
    SELECT RAISE(ABORT, 'Aufteilung: die Teilbelege stehen schon, die Aufteilung ist abgeschlossen')
     WHERE EXISTS (
         SELECT 1 FROM belegtransaktion b
          WHERE b.source = NEW.source AND b.external_id = NEW.external_id AND b.teil IS NOT NULL);
END;

-- Eine entschiedene Aufteilung überschreibt kein Lauf. Nur der Zustand darf wechseln (etwa
-- auf `verified` nach einer Prüfung); eine andere Aufteilung ist eine neue Entscheidung.
CREATE TRIGGER IF NOT EXISTS beleg_aufteilung_unveränderlich
BEFORE UPDATE ON beleg_aufteilung
WHEN NEW.source IS NOT OLD.source OR NEW.external_id IS NOT OLD.external_id
  OR NEW.teil IS NOT OLD.teil OR NEW.sendungs_ids IS NOT OLD.sendungs_ids
  OR NEW.item_ids IS NOT OLD.item_ids OR NEW.rest IS NOT OLD.rest
  OR NEW.netto_cent IS NOT OLD.netto_cent OR NEW.steuer_cent IS NOT OLD.steuer_cent
  OR NEW.quelle IS NOT OLD.quelle OR NEW.bestell_netto_cent IS NOT OLD.bestell_netto_cent
  OR NEW.bestell_steuer_cent IS NOT OLD.bestell_steuer_cent
BEGIN
    SELECT RAISE(ABORT, 'Aufteilung ist unveränderlich, nur der Zustand darf wechseln');
END;

CREATE TRIGGER IF NOT EXISTS beleg_aufteilung_löschen
BEFORE DELETE ON beleg_aufteilung
WHEN EXISTS (
    SELECT 1 FROM belegtransaktion b
     WHERE b.source = OLD.source AND b.external_id = OLD.external_id AND b.teil = OLD.teil)
BEGIN
    SELECT RAISE(ABORT, 'Aufteilung mit Teilbeleg lässt sich nicht löschen');
END;

-- Ebenso kein Teilbeleg ohne seine Aufteilung: fiele ein Teil weg, verschwände sein Umsatz aus
-- jedem Leser, während die Aufteilung weiter zwei Teile behauptet. Ein Storno setzt
-- `is_cancelled` und löscht nicht. Eine Aufteilung zurückzunehmen ist ein eigener Schritt, den
-- es heute nicht gibt (adversarischer Review P2-5, P2).
CREATE TRIGGER IF NOT EXISTS belegtransaktion_teilbeleg_löschen
BEFORE DELETE ON belegtransaktion
WHEN OLD.teil IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Teilbeleg lässt sich nicht löschen, die Aufteilung ist entschieden');
END;
