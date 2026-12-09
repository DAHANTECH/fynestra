-- 094 - Transaktionsbezogenes Rechnungsadress-Land je Beleg (Codex-Review-Befund P1-1).
-- shipment_origin wurde bereits nach billing.country DIESER Order gesetzt, aber
-- classify_vat_fall/rebuild_vat_entries klassifizierten weiter nach customer.land (dem
-- Kundenstamm) - "billing gewinnt" war damit nur halb umgesetzt: ein DE-Kunde mit AT-Order
-- landete fälschlich in Fall 3 (Kz.81) statt Fall 2 (Kz.022). billing_land trägt das Land
-- DIESER Order (aus billing.country beim Sync befüllt); rebuild_vat_entries nutzt
-- COALESCE(b.billing_land, c.land) als Zielland - Order-Billing hat Vorrang vor dem
-- Kundenstamm (dieselbe Präzedenz wie bei shipment_origin, s. woocommerce_customer_sync.py).
ALTER TABLE belegtransaktion ADD COLUMN billing_land TEXT;
