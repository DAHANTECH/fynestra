-- 096 - Backfill von belegtransaktion.realisiert_am für bereits realisierte Bestandszeilen
-- (Codex-Review-Befund P2, Runde 5; korrigiert P1+P2, Runde 6: das ursprüngliche SQL-Prädikat
-- bildete die beiden Python-Realisierungsprädikate nicht deckungsgleich ab).
--
-- Migration 095 führte den Marker ein, aber nur zukünftige Schreibpfade (Sync/manuelle
-- Rechnung) setzen ihn - bestehende, schon heute realisierte Belege blieben NULL und würden
-- bei einem KÜNFTIGEN Storno fälschlich NICHT als Berichtigung erscheinen. Additiv und
-- idempotent (realisiert_am IS NULL), keine Änderung an payment_status/is_cancelled.
--
-- Das Prädikat MUSS semantisch exakt income_realisierungs_filter's WooCommerce-Zweig
-- (tax_report_repo.py) UND den Runde-5-Schreibpfaden entsprechen (_is_realisiert in
-- woocommerce_customer_sync.py, update_payment_status in invoice_repo.py) - SQL kann die
-- Python-Helper nicht importieren, daher hier als dokumentierte Kopie mit denselben
-- Spalten-/Join-Namen wie income_realisierungs_filter:
--   - Zweig A (MIT customer_order_snapshot-Zeile): status='completed' UND paid=1 - dieselben
--     zwei Bedingungen wie income_realisierungs_filter's EXISTS(...) und _is_realisiert(status).
--   - Zweig B (OHNE customer_order_snapshot-Zeile): payment_status='paid' - derselbe Fallback
--     wie income_realisierungs_filter's snapshot_fallback_paid/_paid_without_snapshot_predicate
--     (P1, Runde 3) UND der Weg, über den update_payment_status (P1-b, Runde 5) manuelle
--     Rechnungen markiert, da für sie nie eine Snapshot-Zeile existiert (die Tabelle wird nur
--     vom WooCommerce-Sync befüllt) - Zweig B deckt sie deshalb automatisch mit ab, ohne
--     explizit nach source zu unterscheiden.
-- Runde-6-Fix: Zweig A fehlte zuvor die paid=1-Bedingung (markierte fälschlich completed+
-- unbezahlte Snapshot-Zeilen), Zweig B war fälschlich auf source='manual' verengt (übersah
-- WooCommerce-Belege OHNE Snapshot-Zeile, obwohl genau die den P1-Fallback brauchen).
--
-- Bekannte Grenze (unverändert seit Migration 095): bereits stornierte Belege (is_cancelled=1)
-- werden bewusst NICHT backgefüllt - ihr aktueller Snapshot-/payment_status spiegelt nur den
-- Post-Storno-Zustand, nicht den Realisierungsstand davor.

UPDATE belegtransaktion
   SET realisiert_am = datetime('now')
 WHERE realisiert_am IS NULL
   AND type = 'income'
   AND is_cancelled = 0
   AND (
       EXISTS (
           SELECT 1 FROM customer_order_snapshot o
            WHERE o.external_order_id = belegtransaktion.external_id
              AND o.source = belegtransaktion.source
              AND LOWER(COALESCE(o.status, '')) = 'completed'
              AND COALESCE(o.paid, 0) = 1
       )
       OR (
           NOT EXISTS (
               SELECT 1 FROM customer_order_snapshot o2
                WHERE o2.external_order_id = belegtransaktion.external_id
                  AND o2.source = belegtransaktion.source
           )
           AND belegtransaktion.payment_status = 'paid'
       )
   );
