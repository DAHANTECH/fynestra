-- 091_tax_rate_13b_kz67.sql
-- Korrektur: Vorsteuer aus § 13b-Leistungen (Reverse-Charge) gehoert in UStVA-Kennziffer 67
-- (Vorsteuerbetraege aus Leistungen i.S.d. § 13b UStG), NICHT in Kz66 (Vorsteuer aus Rechnungen
-- anderer Unternehmer, § 15 Abs. 1 Nr. 1). Die Zahllast aendert sich dadurch NICHT - nur die
-- ELSTER-konforme Feldzuordnung. Bisher trugen die § 13b-Saetze faelschlich ustva_kz_vorsteuer='66'.
UPDATE tax_rate
   SET ustva_kz_vorsteuer = '67'
 WHERE id IN ('tr-de-13b-eu', 'tr-de-13b-sonst')
   AND ustva_kz_vorsteuer = '66';
