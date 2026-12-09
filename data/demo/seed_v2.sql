-- Vollständig erfundener Musterbetrieb: Max Mustermann, Webdesign und Onlinekurse.
-- Zeitraum: Januar 2025 bis November 2026. Nur in eine frische Demo-DB laden.
-- Geldbeträge entstehen in ganzen Cent; Steuer wird je Rechnung gerundet.
-- Dieselbe Zahlung wird über Fremdschlüssel mit Rechnung, Beleg und Ausgabe verbunden.
-- Interne Quellenkennungen sind Schemawerte, keine realen Anbieter des Musterbetriebs.
--
-- Datenquellen der Navigation (Registry und GET-Repositories geprüft):
-- Cockpit: bank_transaction, finance_account_balance, finance_data_source,
--   belegtransaktion + customer_order_snapshot (Umsatz: Shop und manuelle Rechnungen),
--   vendor/category (Betriebsausgaben), finance_tax_liability, budget_item/setting.
-- Geschäftsverlauf: Diagramm bekommt seine Werte aus /finance-cockpit/summary.
-- Overview/Ausgaben: expense, vendor, category, receipt, bank_transaction.
-- Kunden/Rechnungen/Einnahmen-Klärung: customer, customer_order_snapshot,
--   belegtransaktion, belegtransaktion_position, product, tax_rate.
-- Auswertungen/Abgeben/UVA: belegtransaktion, tax_rate, category_account_map,
--   vat_entry; DATEV-Abgleich zusätzlich datev_* (ohne externe Quellen leer).
-- Steuerpaket: dieselben Steuerdaten, bank_transaction, ustva_authority,
--   tax_filing, tax_package_run; Datei-Ablagen werden nicht vorgetäuscht.
-- Steuerkalender: company_profile, tax_filing; Fristen aus Anwendungsregeln.
-- Belege/Bankzuordnung: bank_transaction, expense, receipt; externe Importläufe
--   document_* / tax_package_* bleiben ohne echte Quelldateien leer.
-- Belegprüfung: beleg_pruefung_fall/entscheidung/quelle, Monatsbilanz aus Bank.
-- UStVA-Protokoll: ustva_authority mit ausdrücklich synthetischem Transferticket.
-- Fahrten: fahrt, tankbuchung, bank_transaction.
-- Break-Even: breakeven_firm_cost, breakeven_priv_cost, breakeven_setting.
-- Einstellungen: company_profile, custom_field_definition, custom_connection.
-- EÜR/BWA sind Platzhalter; Schnellzugriff/Finanzrechner haben keine Buchungstabelle.

BEGIN;
CREATE TEMP TABLE demo_monat AS
WITH RECURSIVE monate(d) AS (
    VALUES('2025-01-01') UNION ALL
    SELECT date(d, '+1 month') FROM monate WHERE d < '2026-11-01'
)
SELECT d, substr(d,1,7) AS periode, CAST(substr(d,1,4) AS INTEGER) AS jahr,
       CAST(substr(d,6,2) AS INTEGER) AS monat,
       CASE CAST(substr(d,6,2) AS INTEGER)
           WHEN 1 THEN 82 WHEN 2 THEN 88 WHEN 3 THEN 106 WHEN 4 THEN 98
           WHEN 5 THEN 112 WHEN 6 THEN 104 WHEN 7 THEN 76 WHEN 8 THEN 84
           WHEN 9 THEN 118 WHEN 10 THEN 128 WHEN 11 THEN 142 ELSE 116 END
       + CASE WHEN substr(d,1,4)='2026' THEN 18 ELSE 0 END AS saison
FROM monate;

INSERT INTO category (id,name,cost_type,tax_relevant,sort_order) VALUES
 ('demo-software','Software-Abos','BETRIEBSAUSG',1,1),
 ('demo-raum','Arbeitszimmer','BETRIEBSAUSG',1,2),
 ('demo-telefon','Telefon','BETRIEBSAUSG',1,3),
 ('demo-versicherung','Betriebliche Versicherung','BETRIEBSAUSG',1,4),
 ('demo-bildung','Fortbildung','BETRIEBSAUSG',1,5),
 ('demo-bewirtung','Geschäftliche Bewirtung','BETRIEBSAUSG',1,6),
 ('demo-hardware','Hardware und Bürobedarf','BETRIEBSAUSG',1,7),
 ('demo-privat','Privater Lebensunterhalt','PRIVATAUSG',0,8);

CREATE TEMP TABLE demo_anbieter (nr INTEGER, name TEXT, kategorie TEXT, cent INTEGER, steuersatz INTEGER, konto TEXT);
INSERT INTO demo_anbieter VALUES
 (1,'Muster Hosting','demo-software',2900,19,'acc-6837'),
 (2,'Beispiel Kursplattform','demo-software',4900,19,'acc-6837'),
 (3,'Muster Gestaltungssoftware','demo-software',3500,19,'acc-6837'),
 (4,'Beispiel Arbeitszimmervermietung','demo-raum',36000,0,'acc-6300'),
 (5,'Muster Telefonbetrieb','demo-telefon',3200,19,'acc-6805'),
 (6,'Beispiel Betriebshaftpflicht','demo-versicherung',4200,0,'acc-6300'),
 (7,'Muster Bildungswerk','demo-bildung',12500,19,'acc-6300'),
 (8,'Beispiel Gaststube','demo-bewirtung',5600,19,'acc-6300'),
 (9,'Muster Büroausstattung','demo-hardware',48000,19,'acc-6815');

INSERT INTO vendor (id,name,category_id,status,rhythm,price_netto,biz_share,land,created_at)
SELECT 'demo-v-'||nr,name,kategorie,'active',CASE WHEN nr<=6 THEN 'monthly' ELSE 'onetime' END,
       cent/100.0,1.0,'DE','2025-01-01 00:00:00' FROM demo_anbieter;
INSERT INTO category_account_map (id,category_id,account_id,ustva_kz,is_default)
SELECT 'demo-map-'||MIN(nr),kategorie,konto,CASE WHEN MAX(steuersatz)>0 THEN '66' ELSE NULL END,1
FROM demo_anbieter GROUP BY kategorie;

INSERT INTO company_profile
 (id,legal_form,ust_mode,ust_rhythm,kleinunternehmer_19,dauerfristverlaengerung_aktiv,
  oss_aktiv,gewst_active,gewst_hebesatz,skr_variant,company_name,inhaber,strasse,plz,ort,land,
  email,website,iban,bank_name,finanzamt_name,created_at)
VALUES ('default','EU','soll','m',0,0,0,1,400,'SKR04',
 'Muster Webdesign und Onlinekurse, Einzelunternehmen','Max Mustermann','Musterstraße 1',
 '12345','Musterstadt','DE','max.mustermann@example.com','https://example.com',
 'DE89370400440532013000','Musterbank','Finanzamt Musterstadt','2025-01-01 00:00:00');

INSERT INTO customer (id,name,email,contact_person,strasse,plz,ort,land,status,notes,created_at,updated_at)
WITH RECURSIVE kunden(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM kunden WHERE n<14)
SELECT printf('demo-k-%02d',n),printf('Beispiel Unternehmen %02d',n),
       printf('kunde%02d@example.com',n),'Erika Mustermann','Musterstraße '||(n+10),
       '12345','Musterstadt',CASE WHEN n=14 THEN 'NL' ELSE 'DE' END,'active',
       'Vollständig erfundener Demokunde','2025-01-01 00:00:00','2025-01-01 00:00:00'
FROM kunden;
UPDATE customer SET ust_idnr='NL000000000B00' WHERE id='demo-k-14';

-- EU-B2B-Ausgangsleistung: keine deutsche USt; NICHT §13b-Leistungsbezug.
INSERT INTO tax_rate (id,label,rate,treatment,country,ustva_kz_base,valid_from)
VALUES ('demo-rc-ausgang','EU-Dienstleistung: Steuerschuldnerschaft des Leistungsempfängers',0,'steuerfrei','NL','21','2025-01-01');
INSERT INTO product (id,name,type,unit,default_price_netto,ust_rate,product_source,created_at) VALUES
 ('demo-web','Webdesign und Betreuung','service','Projekt',1800,0.19,'manual','2025-01-01'),
 ('demo-kurs','Onlinekurs Gestaltung','digital','Kurs',120,0.19,'shop_visible','2025-01-01');

-- Zwei manuelle Webdesign-Rechnungen und zwei unabhängige Kursbestellungen pro Monat.
CREATE TEMP TABLE demo_rechnung AS
SELECT CASE WHEN jahr=2025 AND monat=1 AND n<=2 THEN printf('btx-inv-demo-%02d',n)
            ELSE 'demo-r-'||periode||'-'||n END AS id, m.* , n,
       CASE WHEN n<=2 THEN 'manual' ELSE 'woocommerce' END AS quelle,
       printf('demo-k-%02d',CASE WHEN jahr=2026 AND monat=5 AND n=2 THEN 14
              ELSE ((monat-1)*4+n-1+(jahr-2025)*3)%13+1 END) AS kunde,
       CASE WHEN jahr=2026 AND monat=5 AND n=2 THEN 0 ELSE 19 END AS satz,
       saison * CASE n WHEN 1 THEN 1700 WHEN 2 THEN 950 WHEN 3 THEN 2100 ELSE 1650 END AS netto_cent,
       periode||printf('-%02d',6+n*4) AS datum
FROM demo_monat m CROSS JOIN (SELECT 1 n UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4);
ALTER TABLE demo_rechnung ADD COLUMN ust_cent INTEGER;
UPDATE demo_rechnung SET ust_cent=CAST(round(netto_cent*satz/100.0) AS INTEGER);

INSERT INTO bank_transaction (id,date,month,year,counterparty,purpose,amount,status,source_file,import_key,direction,created_at)
SELECT 'bank-'||r.id,datum,monat,jahr,c.name,'Zahlung Rechnung '||r.id,
       (netto_cent+ust_cent)/100.0,'matched','musterkonto-'||periode||'.csv','bank-'||r.id,'inflow',datum
FROM demo_rechnung r JOIN customer c ON c.id=r.kunde;
INSERT INTO belegtransaktion
 (id,type,customer_id,date,month,year,invoice_number,brutto,netto,ust_amount,ust_rate,
  beleg_classification,payment_status,payment_date,paid_via_bank_transaction_id,source,
  external_id,tax_rate_id,description,billing_land,realisiert_am,created_at)
SELECT id,'income',kunde,datum,monat,jahr,printf('M-%d-%03d',jahr,(monat-1)*4+n),
       (netto_cent+ust_cent)/100.0,netto_cent/100.0,ust_cent/100.0,satz/100.0,
       'rechnungsausgang','paid',datum,'bank-'||id,quelle,id,
       CASE WHEN satz=0 THEN 'demo-rc-ausgang' ELSE 'tr-de-19' END,
       CASE WHEN satz=0 THEN 'Webdesign EU: Steuerschuldnerschaft des Leistungsempfängers'
            WHEN n<=2 THEN 'Webdesign und Betreuung '||periode ELSE 'Onlinekurse '||periode END,
       CASE WHEN satz=0 THEN 'NL' ELSE 'DE' END,datum,datum FROM demo_rechnung;
INSERT INTO belegtransaktion_position
 (id,belegtransaktion_id,product_id,position_nr,description,quantity,unit_price_netto,ust_rate,total_netto,total_brutto,created_at)
SELECT 'pos-'||id,id,CASE WHEN n<=2 THEN 'demo-web' ELSE 'demo-kurs' END,1,
       CASE WHEN n<=2 THEN 'Webdesign und Betreuung' ELSE 'Onlinekurse Gestaltung' END,
       CASE WHEN n<=2 THEN 1 ELSE 10 END,
       netto_cent/100.0/CASE WHEN n<=2 THEN 1 ELSE 10 END,satz/100.0,netto_cent/100.0,
       (netto_cent+ust_cent)/100.0,datum FROM demo_rechnung;
INSERT INTO customer_order_snapshot
 (id,customer_id,source,external_order_id,order_number,date,status,paid,products_json,total_brutto,lieferland,created_at,updated_at)
SELECT 'order-'||id,kunde,quelle,id,id,datum,'completed',1,
       '[{"name":"Onlinekurse Gestaltung","quantity":10}]',(netto_cent+ust_cent)/100.0,'DE',datum,datum
FROM demo_rechnung WHERE quelle='woocommerce';
UPDATE customer SET
 first_order_date=(SELECT MIN(date) FROM belegtransaktion b WHERE b.customer_id=customer.id),
 last_order_date=(SELECT MAX(date) FROM belegtransaktion b WHERE b.customer_id=customer.id),
 total_orders=(SELECT COUNT(*) FROM belegtransaktion b WHERE b.customer_id=customer.id),
 total_revenue_netto=(SELECT round(SUM(netto),2) FROM belegtransaktion b WHERE b.customer_id=customer.id),
 total_revenue_brutto=(SELECT round(SUM(brutto),2) FROM belegtransaktion b WHERE b.customer_id=customer.id);

-- Acht laufende Ausgaben je Monat, Hardware in März und September.
-- Arbeitszimmermiete und Versicherung ohne Vorsteuer. Bewirtung mit voller
-- ausgewiesener Vorsteuer; die ertragsteuerliche Kürzung bleibt Anwendungslogik.
CREATE TEMP TABLE demo_ausgabe AS
SELECT 'demo-e-'||periode||'-'||nr AS id, m.*, a.*,
       cent + CASE WHEN jahr=2026 THEN cent/10 ELSE 0 END
       + CASE WHEN nr=7 THEN (monat%4)*1700 WHEN nr=8 THEN (monat%3)*850 ELSE 0 END AS netto_cent,
       periode||printf('-%02d',nr+1) AS datum
FROM demo_monat m CROSS JOIN demo_anbieter a WHERE nr<=8 OR monat IN (3,9);
ALTER TABLE demo_ausgabe ADD COLUMN ust_cent INTEGER;
UPDATE demo_ausgabe SET ust_cent=CAST(round(netto_cent*steuersatz/100.0) AS INTEGER);
INSERT INTO receipt (id,vendor_id,invoice_number,document_date,gross_amount,vat_amount,status,notes,document_type,created_at,updated_at)
SELECT 'beleg-'||id,'demo-v-'||nr,id,datum,(netto_cent+ust_cent)/100.0,ust_cent/100.0,
       'linked','Erfundener Belegdatensatz; keine externe Originaldatei','rechnungseingang',datum,datum FROM demo_ausgabe;
INSERT INTO expense (id,vendor_id,category_id,amount_netto,vat_rate,date,month,year,receipt_id,notes,import_key,created_at)
SELECT id,'demo-v-'||nr,kategorie,netto_cent/100.0,steuersatz/100.0,datum,monat,jahr,'beleg-'||id,
       'Erfundene Betriebsausgabe '||periode,id,datum FROM demo_ausgabe;
INSERT INTO bank_transaction
 (id,date,month,year,counterparty,purpose,amount,vendor_id,expense_id,status,source_file,import_key,direction,created_at)
SELECT 'bank-'||id,datum,monat,jahr,name,'Rechnung '||id,(netto_cent+ust_cent)/100.0,'demo-v-'||nr,id,
       'matched','musterkonto-'||periode||'.csv','bank-'||id,'outflow',datum FROM demo_ausgabe;
INSERT INTO belegtransaktion
 (id,type,vendor_id,date,month,year,invoice_number,brutto,netto,ust_amount,ust_rate,
  beleg_classification,payment_status,payment_date,paid_via_bank_transaction_id,source,description,created_at)
SELECT id,'expense','demo-v-'||nr,datum,monat,jahr,id,(netto_cent+ust_cent)/100.0,netto_cent/100.0,ust_cent/100.0,
       steuersatz/100.0,'rechnungseingang','paid',datum,'bank-'||id,'datev_import',name||' '||periode,datum
FROM demo_ausgabe;

INSERT INTO vat_entry (id,belegtransaktion_id,jurisdiction,kennzahl,bemessung,steuer,role,period_year,period_quarter,created_at)
SELECT 'vat-'||id,id,'DE',CASE WHEN satz=0 THEN '21' ELSE '81' END,netto_cent/100.0,ust_cent/100.0,
       'output',jahr,(monat+2)/3,datum FROM demo_rechnung;
INSERT INTO vat_entry (id,belegtransaktion_id,jurisdiction,kennzahl,bemessung,steuer,role,period_year,period_quarter,created_at)
SELECT 'vat-'||id,id,'DE','66',netto_cent/100.0,ust_cent/100.0,'input',jahr,(monat+2)/3,datum
FROM demo_ausgabe WHERE ust_cent>0;

-- Private Planung, getrennt von den Betriebsausgaben.
INSERT INTO breakeven_priv_cost (id,name,amt,position,created_at) VALUES
 ('demo-priv-1','Miete Musterwohnung',850,1,'2025-01-01'),
 ('demo-priv-2','Lebensmittel',320,2,'2025-01-01'),
 ('demo-priv-3','Strom',65,3,'2025-01-01'),
 ('demo-priv-4','Krankenversicherung',390,4,'2025-01-01'),
 ('demo-priv-5','Private Haftpflicht',12,5,'2025-01-01'),
 ('demo-priv-6','Freizeit und Rücklage',180,6,'2025-01-01');
INSERT INTO breakeven_firm_cost
 (id,name,category,m25,m26,position,vst,ctrl,mkey,freq_override,month_amounts,created_at)
SELECT 'demo-fix-'||nr,name,kategorie,round(cent*(100+steuersatz)/10000.0,2),
       round((cent+cent/10)*(100+steuersatz)/10000.0,2),nr,steuersatz>0,'pflicht','demo-v-'||nr,'mon',
       json_object('25',json((SELECT json_group_array(round((netto_cent+ust_cent)/100.0,2))
           FROM demo_ausgabe e WHERE e.nr=a.nr AND e.jahr=2025)),
                   '26',json((SELECT json_group_array(round((netto_cent+ust_cent)/100.0,2))
           FROM demo_ausgabe e WHERE e.nr=a.nr AND e.jahr=2026))), '2025-01-01'
FROM demo_anbieter a WHERE nr<=6;
UPDATE budget_setting SET manual_income=3200,created_at='2025-01-01' WHERE id='default';
INSERT INTO breakeven_audit_marker (version,applied_at) VALUES ('audit-2026-06','2025-01-01');
UPDATE budget_item SET amount=CASE label WHEN 'Miete' THEN 850 WHEN 'Lebensmittel' THEN 320
 WHEN 'Auto' THEN 120 WHEN 'Strom' THEN 65 ELSE amount END,created_at='2025-01-01';
INSERT INTO bank_transaction (id,date,month,year,counterparty,purpose,amount,status,source_file,import_key,direction,created_at)
SELECT 'demo-entnahme-'||periode,periode||'-25',monat,jahr,'Max Mustermann',
       'Privatentnahme Lebensunterhalt',1900+(jahr-2025)*150,'ignored','musterkonto-'||periode||'.csv',
       'demo-entnahme-'||periode,'outflow',periode||'-25' FROM demo_monat;

-- Fahrten mit privatem Pkw und Kilometerpauschale. Tankungen sind privat,
-- keine zusätzliche Betriebsausgabe und kein Vorsteuerabzug.
INSERT INTO fahrt (id,datum,abfahrt,ankunft,start,ziel,km,zweck,betrieblich,quelle,created_at,updated_at)
SELECT 'demo-fahrt-'||periode||'-'||n,periode||printf('-%02d',10+n),'09:00','10:15',
 'Musterstraße 1, 12345 Musterstadt','Beispielweg 2, 12345 Beispielstadt',
 36+monat*2+n*8,'Kundentermin Webdesign, Hin- und Rückfahrt',1,'manuell',periode||'-15',periode||'-15'
FROM demo_monat CROSS JOIN (SELECT 1 n UNION ALL SELECT 2);
INSERT INTO bank_transaction (id,date,month,year,counterparty,purpose,amount,status,source_file,import_key,direction,created_at)
SELECT 'demo-tank-'||periode,periode||'-15',monat,jahr,'Muster Tankstelle','Private Tankung',
       45+monat*2+(jahr-2025)*5,'ignored','musterkonto-'||periode||'.csv','demo-tank-'||periode,'outflow',periode||'-15'
FROM demo_monat;
INSERT INTO tankbuchung (id,datum,buchungstag,ort,anbieter,plz,betrag,quelle,bank_transaction_id,klassifikation,notiz,created_at,updated_at)
SELECT 'demo-tank-'||periode,periode||'-15',periode||'-15','Musterstadt','Muster Tankstelle','12345',
       45+monat*2+(jahr-2025)*5,'bank','demo-tank-'||periode,'privat',
       'Privater Pkw; betriebliche Fahrten über Kilometerpauschale',periode||'-15',periode||'-15' FROM demo_monat;

-- Monats-USt aus denselben Rechnungen und Eingangsbelegen. Zahlung im Folgemonat;
-- November 2026 bleibt offen, da der Datenbestand am 30.11.2026 endet.
CREATE TEMP TABLE demo_ust AS
SELECT m.*, (SELECT SUM(ust_cent) FROM demo_rechnung r WHERE r.periode=m.periode) AS ausgang,
       (SELECT SUM(ust_cent) FROM demo_ausgabe e WHERE e.periode=m.periode) AS vorsteuer,
       (SELECT SUM(netto_cent) FROM demo_rechnung r WHERE r.periode=m.periode AND satz=19) AS basis
FROM demo_monat m;
INSERT INTO bank_transaction (id,date,month,year,counterparty,purpose,amount,status,source_file,import_key,direction,created_at)
SELECT 'demo-ust-'||periode,date(d,'+1 month','+9 days'),CAST(strftime('%m',date(d,'+1 month')) AS INTEGER),
       CAST(strftime('%Y',date(d,'+1 month')) AS INTEGER),'Finanzamt Musterstadt','Umsatzsteuer '||periode,
       (ausgang-vorsteuer)/100.0,'ignored','musterkonto-'||strftime('%Y-%m',date(d,'+1 month'))||'.csv',
       'demo-ust-'||periode,'outflow',date(d,'+1 month','+9 days')
FROM demo_ust WHERE periode<'2026-11';
INSERT INTO bank_transaction (id,date,month,year,counterparty,purpose,amount,status,source_file,import_key,direction,created_at)
SELECT 'demo-est-'||periode,periode||'-10',monat,jahr,'Finanzamt Musterstadt',
       'Einkommensteuer Vorauszahlung Q'||((monat+2)/3)||' '||jahr,
       900+(jahr-2025)*200,'ignored','musterkonto-'||periode||'.csv','demo-est-'||periode,'outflow',periode||'-10'
FROM demo_monat WHERE monat IN (3,6,9,12);
INSERT INTO finance_tax_liability (id,tax_year,kind,period_label,period_quarter,due_date,amount,source_label,confidence,notes,created_at)
SELECT 'demo-est-'||periode,jahr,'est',jahr||'-Q'||((monat+2)/3),(monat+2)/3,periode||'-10',
       900+(jahr-2025)*200,'Erfundener Vorauszahlungsbescheid','high','Nur synthetische Demodaten',periode||'-01'
FROM demo_monat WHERE monat IN (3,6,9,12);
INSERT INTO ustva_authority
 (id,period_label,period_year,period_kind,period_month,period_start,period_end,source_kind,finality,
  source_label,source_file,source_sha256,filed_at,confidence,kz81_base,kz81_tax,kz37_summe_ust,
  kz66_vorsteuer,kz83_zahllast,transferticket,eingang_server_at,provenance_json,imported_at)
SELECT 'demo-uva-'||periode,periode,jahr,'month',monat,d,date(d,'+1 month','-1 day'),
       'ustva_filed','final','Erfundenes Demo-Protokoll','demo-protokoll-'||periode||'.pdf','',
       date(d,'+1 month','+8 days'),'high',basis/100.0,ausgang/100.0,ausgang/100.0,
       vorsteuer/100.0,(ausgang-vorsteuer)/100.0,'DEMO-'||periode,date(d,'+1 month','+8 days')||'T10:00:00',
       '{"demo":true,"hinweis":"Erfunden; keine echte Übermittlung, keine Originaldatei"}',date(d,'+1 month','+8 days')
FROM demo_ust WHERE periode<'2026-11';
INSERT INTO tax_filing (id,idempotenz_key,country,kind,period_year,period_kind,period_index,status,erledigt_am,eingereicht_am,bezahlt_am,note,created_at)
SELECT 'demo-filing-'||periode,'DE:uva:'||jahr||':M'||monat,'DE','uva',jahr,'monat',monat,'bezahlt',
       date(d,'+1 month','+9 days'),date(d,'+1 month','+8 days'),date(d,'+1 month','+9 days'),
       'Erfundene Demo-Meldung; kein echter Versand',date(d,'+1 month','+9 days')
FROM demo_ust WHERE periode<'2026-11';

-- Anfangssaldo plus alle Bewegungen: explizite Jahressalden verhindern eine
-- Abhängigkeit von produktiven Bankdateinamen bei der Saldo-Fortschreibung.
INSERT INTO finance_account_balance (id,account_label,iban,period_start,period_end,balance_date,balance,source_file,import_key,created_at)
VALUES ('demo-saldo-start','Musterbank Hauptkonto','DE89370400440532013000',
        '2025-01-01','2025-01-01','2025-01-01',12000,'musterkonto-anfang.csv','demo-saldo-start','2025-01-01');
INSERT INTO finance_account_balance (id,account_label,iban,period_start,period_end,balance_date,balance,source_file,import_key,created_at)
SELECT 'demo-saldo-'||jahr,'Musterbank Hauptkonto','DE89370400440532013000',jahr||'-01-01',ende,ende,
       round(12000+(SELECT SUM(CASE direction WHEN 'inflow' THEN amount ELSE -amount END)
                       FROM bank_transaction WHERE date<=ende),2),
       'musterkonto-'||jahr||'.csv','demo-saldo-'||jahr,ende
FROM (SELECT 2025 jahr,'2025-12-31' ende UNION ALL SELECT 2026,'2026-11-30');
INSERT INTO finance_data_source (id,source_type,source_label,source_file,period_start,period_end,data_domain,confidence,import_status,notes,created_at)
SELECT 'demo-quelle-'||jahr||'-'||domain,'db','Erfundener Musterbetrieb','data/demo/seed_v2.sql',
       jahr||'-01-01',CASE jahr WHEN 2025 THEN '2025-12-31' ELSE '2026-11-30' END,domain,'high','imported',
       'Synthetische Daten, kein produktiver Import','2025-01-01'
FROM (SELECT 2025 jahr UNION ALL SELECT 2026)
CROSS JOIN (SELECT 'bank_transactions' domain UNION ALL SELECT 'revenue' UNION ALL SELECT 'business_expenses'
 UNION ALL SELECT 'receipts' UNION ALL SELECT 'fixed_costs' UNION ALL SELECT 'private_fixed_costs');

INSERT INTO beleg_pruefung_fall
 (id,art,beleg_ids_json,dateien_json,frage,optionen_json,periode_von,periode_bis,status,vollziehbar,hinweis,erstellt_am)
SELECT 'demo-fall-'||periode,'fachlich','[]','[]','Sind Anlass und Teilnehmer der Bewirtung dokumentiert?',
       '["Nachweis ergänzen","Bereits dokumentiert","Rückfrage"]',periode,periode,'offen',0,
       'Erfundener Prüffall zur Rechnung demo-e-'||periode||'-8; keine externe Originaldatei',periode||'-28'
FROM demo_monat WHERE monat IN (3,6,9,11);

DROP TABLE demo_ust;
DROP TABLE demo_ausgabe;
DROP TABLE demo_rechnung;
DROP TABLE demo_anbieter;
DROP TABLE demo_monat;
COMMIT;

-- Jahresendrechner: frei erfundener Plan, keine Empfehlung und keine Echtdaten.
INSERT INTO jahresendrechner_plan (jahr, daten) VALUES (2026, '{"jahr": 2026, "kontostand": 60000, "gewinnOhneEntscheidungen": 90000, "vorauszahlungenEst": 12000, "vorauszahlungenGewst": 6000, "krankenkasseJahr": 10000, "abzugsanteilKrankenkasse": 1, "sonderausgabenPauschale": 0, "hebesatz": 400, "weitereOffeneSteuern": 2000, "familienLizenz": {"betragJahr": 4000, "empfaengerUebrigesZvE": 20000}, "zusatzAbschreibung": 2000, "investitionsabzug": 5000, "material": 3000, "materialAktiv": true, "puffer": 5000, "entnahmeMonat": 2000, "krankenkasseMonat": 800, "fixkostenMonat": 1000, "lizenzMonat": 0, "vorsorgeMonat": 200, "etfMonat": 300, "ueberschussPlanMonat": 8000, "ueberschussRuhigMonat": 4000, "vorauszahlungenFolgejahr": {"gewstQuartal": 2000, "estQuartal": 3000, "ustSondervorauszahlung": 1000}, "gewstRuecklage": true, "estRuecklage": true, "vzLueckeRuecklage": true, "positionen": [{"id": "demo-messe", "name": "Messestand Frühjahr", "betrag": 4000, "art": "ausgabe", "pflicht": true, "an": true, "wann": "folgejahr"}, {"id": "demo-software", "name": "Software-Jahreslizenz", "betrag": 1000, "art": "ausgabe", "pflicht": false, "an": true, "wann": "jetzt"}, {"id": "demo-umzug", "name": "Privater Umzug", "betrag": 3000, "art": "privat", "pflicht": false, "an": true, "wann": "folgejahr"}]}');
