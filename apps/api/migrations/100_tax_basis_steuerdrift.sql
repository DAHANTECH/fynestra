-- 100_tax_basis_steuerdrift.sql
--
-- Warum "Steuerdrift" bis hierher kein Bestand sein konnte.
--
-- Der Sync zählt seit dem Versandherkunft-Slice `revenue_steuerdrift`: bereits
-- eingeordnete Belege, deren Betrag sich in DIESEM Lauf geändert hat. Die Einordnung
-- bleibt dabei bewusst stehen - sie kann geprüft sein - und gilt danach für eine
-- andere Zahl. Der Zähler beschreibt also einen echten offenen Fall, aber er ist ein
-- Ereigniszähler: ein zweiter Sync ohne Betragsänderung meldet 0, obwohl derselbe
-- Beleg unverändert offen ist. Der Nutzer sah deshalb nie, wie viele Belege in diesem
-- Zustand SIND, nur wie viele es in einem einzelnen Lauf GEWORDEN sind.
--
-- Nachzählen liess sich das nicht: die Drift ist der Vergleich zwischen dem Betrag,
-- für den die Einordnung vergeben wurde, und dem heutigen. Nach dem UPDATE ist der
-- erste Wert weg, und aus dem Bestand allein lässt er sich nicht rekonstruieren.
--
-- Der naheliegende Weg wäre ein Flag `steuerdrift = 1` gewesen. Es wäre eine
-- Sackgasse: es gibt heute keinen Weg, es je wieder auf 0 zu bringen -
-- `/classification` behandelt Ausgaben nach § 13b, für Einnahmen existiert keine
-- Ansicht. Der Zähler wüchse monoton, und die Seite könnte nie wieder "geklärt"
-- zeigen. Das ist derselbe Fehler wie der Ereigniszähler, nur in die andere Richtung.
--
-- Deshalb wird nicht der Zustand gespeichert, sondern die Tatsache, aus der er folgt:
-- die Beträge, für die die Einordnung vergeben wurde. Die Drift ist dann eine
-- ableitbare Differenz und löst sich von selbst auf, sobald die Einordnung erneuert
-- wird - ohne dass irgendwer ein Flag zurücksetzen muss.
--
-- NULL heisst wie bei `shipment_origin_state` "nicht bestimmt", nicht "keine Drift".
-- Für den Altbestand ist der Einordnungsbetrag nicht mehr feststellbar, und aus NULL
-- darf kein Leser ableiten, dass die Einordnung zum heutigen Betrag passt. Die
-- Zählung weist diese Belege als eigene Lage aus.

ALTER TABLE belegtransaktion ADD COLUMN tax_basis_netto REAL;
ALTER TABLE belegtransaktion ADD COLUMN tax_basis_ust REAL;

-- ⛔ "Eingeordnet" heisst hier `tax_rate_id IS NOT NULL OR shipment_origin IS NOT NULL`,
-- und zwar wörtlich dieselbe Bedingung, die `upsert_woocommerce_order_transactions` für
-- den Ereigniszähler `revenue_steuerdrift` verwendet. Beide Felder tragen eine
-- steuerliche Aussage: die Rate direkt, die Herkunft über den AT-Ledger-Pfad, den
-- `fetch_belegliste` gerade an `tax_rate_id IS NULL` erkennt. Hinge die Basis nur an der
-- Rate, meldete der Lauf einen Driftfall, den der Bestand nicht kennt - zwei Sichten auf
-- dieselbe Menge mit verschiedenen Zahlen, also genau die zweite Wahrheit, die dieser
-- Slice beseitigen soll. Ein Test hält die Deckungsgleichheit fest.
--
-- Die Basis gehört an JEDE Vergabe einer Einordnung, nicht in die Disziplin der
-- einzelnen Schreiber. `tax_rate_id` und `shipment_origin` setzen die
-- Klassifikationsroute, mehrere Backfills und fünf Korrekturskripte; jedem davon die
-- Basis einzeln beizubringen wäre die Kopierarbeit, die schon bei den Migrationen 098
-- und 099 der falsche Weg war - und sie würde bei jedem künftigen Schreiber wieder
-- fehlen. Ein Trigger gilt auch für Code, den es noch nicht gibt.
CREATE TRIGGER IF NOT EXISTS belegtransaktion_tax_basis_insert
AFTER INSERT ON belegtransaktion
WHEN NEW.tax_rate_id IS NOT NULL OR NEW.shipment_origin IS NOT NULL
BEGIN
    UPDATE belegtransaktion
       SET tax_basis_netto = NEW.netto,
           tax_basis_ust = NEW.ust_amount
     WHERE id = NEW.id;
END;

-- ⛔ Die Wertprüfung `IS NOT OLD` ist die tragende Bedingung, nicht Kosmetik.
-- `AFTER UPDATE OF <spalte>` feuert in SQLite, sobald die Spalte in der SET-Liste steht -
-- unabhängig davon, ob sich der Wert ändert. Der WooCommerce-Sync schreibt in JEDEM
-- Update sowohl `tax_rate_id = tax_rate_id` (bewusst, als sichtbare Zusage, dass er sie
-- nicht anfasst) als auch `shipment_origin = COALESCE(:geheilt_wert, shipment_origin)`.
-- Ohne die Wertprüfung zöge dieser Trigger die Basis bei jedem Sync auf den neuen Betrag
-- und löschte damit genau die Drift, die er sichtbar machen soll. Dieselbe Eigenschaft
-- von `UPDATE OF` steht in Migration 099 als bekannte Grenze des Verfalls-Triggers
-- beschrieben, dort mit umgekehrtem Vorzeichen.
--
-- ⛔ Die beiden Felder wiegen NICHT gleich schwer. Eine geänderte `tax_rate_id` IST die
-- Neuvergabe der Steuerkennzeichnung - sie gilt ab jetzt für die heutige Zahl, die Basis
-- zieht mit. Eine nachgetragene `shipment_origin` ist das nicht: der Sync heilt dort eine
-- Lücke, während die vorhandene `tax_rate_id` unangetastet bleibt (sie steht im UPDATE
-- ausdrücklich als `tax_rate_id = tax_rate_id`). Zöge die Basis dabei mit, verschwände die
-- Drift eines Belegs, dessen Kennzeichnung niemand neu geprüft hat - und der Lauf meldete
-- denselben Beleg im selben Moment als Driftfall, während der Bestand ihn als geklärt
-- zählte. Zwei Sichten, zwei Antworten.
--
-- ⛔ Der Herkunftszweig prüft deshalb `NEW.tax_rate_id IS NULL`: die Herkunft zählt nur
-- dann als Vergabe, wenn sie die TRAGENDE Einordnung des Belegs ist. Steht daneben eine
-- Rate, ist sie es, und eine nachgetragene Herkunft ändert daran nichts.
--
-- Zwei naheliegende Formulierungen sind hier falsch, beide aus dem Review:
--
--   `NEW.tax_basis_netto IS NULL` allein: ein Altbeleg trägt eine `tax_rate_id` aus der
--   Zeit vor dieser Migration und hat trotzdem keine Basis. Eine gewöhnliche
--   Herkunftsheilung stempelte dann den heutigen Betrag als bekannte Vergabebasis, obwohl
--   niemand die Kennzeichnung je betragsbezogen geprüft hat - der Beleg fiele aus
--   `steuerdrift_unbestimmt` heraus und gälte als geklärt (Runde 1, P2).
--
--   `OLD.tax_rate_id IS NULL`: das übersieht den atomaren Wechsel von der Rate auf die
--   Herkunft, `SET tax_rate_id = NULL, shipment_origin = 'AT'`. Genau den schreibt
--   scripts/book_b4_at_ledger_2025.py, wenn ein Umsatz aus der deutschen Kz.81 in den
--   AT-Ledger wandert. Dort IST die neue Herkunft die frisch vergebene Einordnung, aber
--   `OLD.tax_rate_id` war gesetzt - die Basis bliebe auf dem alten Wert stehen, und der
--   Verfalls-Trigger greift auch nicht, weil eine Herkunft ja vorhanden ist. Ein geprüfter
--   Korrekturlauf hinterliesse damit einen dauerhaft falsch gemeldeten Driftfall
--   (Runde 2, P2).
--
-- Bekannte Grenze, spiegelbildlich zu 099: eine ERNEUTE Vergabe DESSELBEN Wertes ist von
-- "nicht angefasst" nicht unterscheidbar, die Basis bleibt dann stehen und die Drift
-- gemeldet. Das ist die vorsichtige Richtung - ein offener Fall bleibt offen, statt
-- still zu verschwinden.
CREATE TRIGGER IF NOT EXISTS belegtransaktion_tax_basis_update
AFTER UPDATE OF tax_rate_id, shipment_origin ON belegtransaktion
WHEN ((NEW.tax_rate_id IS NOT OLD.tax_rate_id AND NEW.tax_rate_id IS NOT NULL)
   OR (NEW.shipment_origin IS NOT OLD.shipment_origin
       AND NEW.shipment_origin IS NOT NULL
       AND NEW.tax_rate_id IS NULL))
BEGIN
    UPDATE belegtransaktion
       SET tax_basis_netto = NEW.netto,
           tax_basis_ust = NEW.ust_amount
     WHERE id = NEW.id;
END;

-- Fällt die Einordnung ganz weg, fällt die Basis mit. Sonst behauptete sie etwas über
-- eine Vergabe, die es nicht mehr gibt - dieselbe Begründung wie beim Verfalls-Trigger
-- für `shipment_origin_state` in Migration 099. Ein Beleg ohne jede Einordnung ist kein
-- Driftfall, sondern ein unklassifizierter Beleg, und der gehört in die
-- Lückenbetrachtung, nicht in die Driftzählung.
CREATE TRIGGER IF NOT EXISTS belegtransaktion_tax_basis_verfaellt
AFTER UPDATE OF tax_rate_id, shipment_origin ON belegtransaktion
WHEN NEW.tax_rate_id IS NULL AND NEW.shipment_origin IS NULL
 AND (OLD.tax_rate_id IS NOT NULL OR OLD.shipment_origin IS NOT NULL)
BEGIN
    UPDATE belegtransaktion
       SET tax_basis_netto = NULL,
           tax_basis_ust = NULL
     WHERE id = NEW.id;
END;

-- Rekursion ist wie bei 099 kein Thema: SQLite hat `recursive_triggers` per Default aus
-- Das innere UPDATE löst die Trigger deshalb nicht
-- erneut aus. Zusätzlich nennt keines der inneren Statements `tax_rate_id` oder
-- `shipment_origin`, sodass selbst bei eingeschalteten rekursiven Triggern kein
-- passendes `UPDATE OF` entstünde. Die BEFORE-Trigger aus 099 blieben ebenfalls
-- folgenlos: sie prüfen `shipment_origin_state`, den die inneren Statements nicht ändern.
--
-- ⛔ KEIN Backfill, und auch kein Nachtrag durch den Sync. Für die bereits eingeordneten
-- WooCommerce-Belege ist der Einordnungsbetrag nicht mehr feststellbar. Den heutigen Betrag
-- einzutragen wäre die Behauptung "die Einordnung passt zur heutigen Zahl" - genau die
-- Annahme, die dieses Feld abschaffen soll; sie hätte jede Altdrift stillgelegt, auch in
-- bereits abgestimmten Buchungsjahren. Den letzten bekannten Betrag vor
-- einer erkannten Änderung einzutragen wäre ebenso eine Vermutung: hatte der Beleg schon
-- vorher einen ungezählten Wechsel, stimmt auch dieser Wert nicht, und ein Betrag, der auf
-- den ursprünglichen Vergabewert zurückwandert, erzeugte damit eine erfundene Drift. Die Basis füllt sich ausschliesslich dort, wo eine Einordnung
-- tatsächlich vergeben wird. Bis dahin gilt der Beleg als `steuerdrift_unbestimmt`, und
-- genau so weist die Zählung ihn aus.
