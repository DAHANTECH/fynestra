-- Quelle für CSV-Ausgabebelege. Fremdschlüssel bleiben eingeschaltet.
-- Sicherung der Belege und ihrer Löschkaskaden innerhalb der Migrationstransaktion.

CREATE TEMP TABLE backup_113_belegtransaktion AS SELECT * FROM belegtransaktion;

CREATE TEMP TABLE backup_113_belegtransaktion_position AS SELECT * FROM belegtransaktion_position;

CREATE TEMP TABLE backup_113_vat_entry AS SELECT * FROM vat_entry;

CREATE TEMP TABLE backup_113_woocommerce_warenbewegung AS SELECT * FROM woocommerce_warenbewegung;

-- Explizit leeren, damit die Migration auch ohne aktivierte Löschkaskaden gleich arbeitet.
DELETE FROM vat_entry;

DELETE FROM woocommerce_warenbewegung;

DELETE FROM belegtransaktion_position;

DROP TABLE belegtransaktion;

CREATE TABLE belegtransaktion (
    id                          TEXT PRIMARY KEY,
    type                        TEXT NOT NULL
                                CHECK (type IN ('expense', 'income', 'sonstige')),
    vendor_id                   TEXT REFERENCES vendor(id),
    customer_id                 TEXT REFERENCES customer(id),
    date                        TEXT NOT NULL,
    month                       INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    year                        INTEGER NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    invoice_number              TEXT,
    brutto                      REAL,
    netto                       REAL,
    ust_amount                  REAL,
    ust_rate                    REAL,
    currency                    TEXT NOT NULL DEFAULT 'EUR',
    description                 TEXT,
    beleg_path                  TEXT,
    beleg_classification        TEXT
                                CHECK (beleg_classification IN ('rechnungseingang', 'rechnungsausgang', 'sonstige')),
    payment_status              TEXT NOT NULL DEFAULT 'unknown'
                                CHECK (payment_status IN ('paid', 'open', 'overdue', 'unknown')),
    payment_date                TEXT,
    paid_via_bank_transaction_id TEXT REFERENCES bank_transaction(id),
    source                      TEXT NOT NULL DEFAULT 'manual'
                                CHECK (source IN ('vision', 'lexoffice', 'woocommerce', 'datev_import', 'manual', 'beleg_import')),
    external_id                 TEXT,
    needs_review                INTEGER NOT NULL DEFAULT 0 CHECK (needs_review IN (0, 1)),
    notes                       TEXT,
    created_at                  TEXT NOT NULL DEFAULT (datetime('now')), tax_rate_id TEXT REFERENCES tax_rate(id), is_cancelled INTEGER NOT NULL DEFAULT 0
    CHECK (is_cancelled IN (0, 1)), shipment_origin TEXT
    CHECK (shipment_origin IN ('DE','AT')), billing_land TEXT, realisiert_am TEXT, shipment_origin_state TEXT, tax_basis_netto REAL, tax_basis_ust REAL, teil TEXT, bezahlt_am TEXT,

    -- vendor_id und customer_id muessen exklusiv sein (XOR)
    CHECK (
        (type = 'expense'   AND vendor_id   IS NOT NULL AND customer_id IS NULL) OR
        (type = 'income'    AND customer_id IS NOT NULL AND vendor_id   IS NULL) OR
        (type = 'sonstige'  AND (vendor_id IS NOT NULL OR customer_id IS NOT NULL OR (vendor_id IS NULL AND customer_id IS NULL)))
    )
);

INSERT INTO belegtransaktion ("id", "type", "vendor_id", "customer_id", "date", "month", "year", "invoice_number", "brutto", "netto", "ust_amount", "ust_rate", "currency", "description", "beleg_path", "beleg_classification", "payment_status", "payment_date", "paid_via_bank_transaction_id", "source", "external_id", "needs_review", "notes", "created_at", "tax_rate_id", "is_cancelled", "shipment_origin", "billing_land", "realisiert_am", "shipment_origin_state", "tax_basis_netto", "tax_basis_ust", "teil", "bezahlt_am") SELECT "id", "type", "vendor_id", "customer_id", "date", "month", "year", "invoice_number", "brutto", "netto", "ust_amount", "ust_rate", "currency", "description", "beleg_path", "beleg_classification", "payment_status", "payment_date", "paid_via_bank_transaction_id", "source", "external_id", "needs_review", "notes", "created_at", "tax_rate_id", "is_cancelled", "shipment_origin", "billing_land", "realisiert_am", "shipment_origin_state", "tax_basis_netto", "tax_basis_ust", "teil", "bezahlt_am" FROM backup_113_belegtransaktion;

INSERT INTO belegtransaktion_position ("id", "belegtransaktion_id", "product_id", "position_nr", "description", "quantity", "unit_price_netto", "ust_rate", "total_netto", "total_brutto", "created_at") SELECT "id", "belegtransaktion_id", "product_id", "position_nr", "description", "quantity", "unit_price_netto", "ust_rate", "total_netto", "total_brutto", "created_at" FROM backup_113_belegtransaktion_position;

INSERT INTO vat_entry ("id", "belegtransaktion_id", "position_id", "jurisdiction", "kennzahl", "bemessung", "steuer", "role", "fall", "period_year", "period_quarter", "created_at") SELECT "id", "belegtransaktion_id", "position_id", "jurisdiction", "kennzahl", "bemessung", "steuer", "role", "fall", "period_year", "period_quarter", "created_at" FROM backup_113_vat_entry;

INSERT INTO woocommerce_warenbewegung ("id", "order_id", "belegtransaktion_id", "sendung_id", "date_sent", "herkunft", "lieferland", "item_ids", "netto_cent", "steuer_cent", "fehlende_ust_netto_cent", "pruefhinweis") SELECT "id", "order_id", "belegtransaktion_id", "sendung_id", "date_sent", "herkunft", "lieferland", "item_ids", "netto_cent", "steuer_cent", "fehlende_ust_netto_cent", "pruefhinweis" FROM backup_113_woocommerce_warenbewegung;

CREATE INDEX idx_belegtransaktion_tax_rate ON belegtransaktion(tax_rate_id);

CREATE INDEX idx_bt2_beleg_path   ON belegtransaktion(beleg_path);

CREATE INDEX idx_bt2_customer     ON belegtransaktion(customer_id);

CREATE INDEX idx_bt2_extid        ON belegtransaktion(source, external_id);

CREATE INDEX idx_bt2_is_cancelled ON belegtransaktion(is_cancelled);

CREATE INDEX idx_bt2_source       ON belegtransaktion(source);

CREATE INDEX idx_bt2_type         ON belegtransaktion(type);

CREATE INDEX idx_bt2_vendor       ON belegtransaktion(vendor_id);

CREATE INDEX idx_bt2_year         ON belegtransaktion(year);

CREATE INDEX idx_bt2_year_month   ON belegtransaktion(year, month);

CREATE UNIQUE INDEX ux_belegtransaktion_bestellung_teil
    ON belegtransaktion (source, external_id, COALESCE(teil, ''))
 WHERE source = 'woocommerce' AND external_id IS NOT NULL;

CREATE TRIGGER belegtransaktion_keine_doppelte_steuerwahrheit_insert
BEFORE INSERT ON belegtransaktion
WHEN NEW.shipment_origin = 'AT' AND NEW.tax_rate_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Beleg mit shipment_origin=AT darf keine tax_rate_id tragen (doppelte Steuerwahrheit)');
END;

CREATE TRIGGER belegtransaktion_keine_doppelte_steuerwahrheit_update
BEFORE UPDATE ON belegtransaktion
WHEN NEW.shipment_origin = 'AT' AND NEW.tax_rate_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Beleg mit shipment_origin=AT darf keine tax_rate_id tragen (doppelte Steuerwahrheit)');
END;

CREATE TRIGGER belegtransaktion_shipment_origin_state_insert
BEFORE INSERT ON belegtransaktion
WHEN NEW.shipment_origin_state IS NOT NULL
 AND NEW.shipment_origin_state NOT IN ('resolved', 'verified', 'verified_none',
                                       'no_goods', 'fibu_protected', 'unresolved')
BEGIN
    SELECT RAISE(ABORT, 'shipment_origin_state kennt diesen Wert nicht');
END;

CREATE TRIGGER belegtransaktion_shipment_origin_state_stimmig_insert
BEFORE INSERT ON belegtransaktion
WHEN (NEW.shipment_origin_state IN ('resolved', 'verified') AND NEW.shipment_origin IS NULL)
  OR (NEW.shipment_origin_state IN ('verified_none', 'no_goods', 'fibu_protected', 'unresolved')
      AND NEW.shipment_origin IS NOT NULL)
BEGIN
    SELECT RAISE(ABORT, 'shipment_origin_state passt nicht zu shipment_origin');
END;

CREATE TRIGGER belegtransaktion_shipment_origin_state_stimmig_update
BEFORE UPDATE ON belegtransaktion
WHEN NEW.shipment_origin_state IS NOT OLD.shipment_origin_state
 AND ((NEW.shipment_origin_state IN ('resolved', 'verified') AND NEW.shipment_origin IS NULL)
   OR (NEW.shipment_origin_state IN ('verified_none', 'no_goods', 'fibu_protected', 'unresolved')
       AND NEW.shipment_origin IS NOT NULL))
BEGIN
    SELECT RAISE(ABORT, 'shipment_origin_state passt nicht zu shipment_origin');
END;

CREATE TRIGGER belegtransaktion_shipment_origin_state_update
BEFORE UPDATE ON belegtransaktion
WHEN NEW.shipment_origin_state IS NOT NULL
 AND NEW.shipment_origin_state NOT IN ('resolved', 'verified', 'verified_none',
                                       'no_goods', 'fibu_protected', 'unresolved')
BEGIN
    SELECT RAISE(ABORT, 'shipment_origin_state kennt diesen Wert nicht');
END;

CREATE TRIGGER belegtransaktion_shipment_origin_state_verfaellt
AFTER UPDATE OF shipment_origin ON belegtransaktion
WHEN NEW.shipment_origin IS NOT OLD.shipment_origin
 AND NEW.shipment_origin_state IS OLD.shipment_origin_state
 AND NEW.shipment_origin_state IS NOT NULL
BEGIN
    UPDATE belegtransaktion SET shipment_origin_state = NULL WHERE id = NEW.id;
END;

CREATE TRIGGER belegtransaktion_tax_basis_insert
AFTER INSERT ON belegtransaktion
WHEN NEW.tax_rate_id IS NOT NULL OR NEW.shipment_origin IS NOT NULL
BEGIN
    UPDATE belegtransaktion
       SET tax_basis_netto = NEW.netto,
           tax_basis_ust = NEW.ust_amount
     WHERE id = NEW.id;
END;

CREATE TRIGGER belegtransaktion_tax_basis_update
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

CREATE TRIGGER belegtransaktion_tax_basis_verfaellt
AFTER UPDATE OF tax_rate_id, shipment_origin ON belegtransaktion
WHEN NEW.tax_rate_id IS NULL AND NEW.shipment_origin IS NULL
 AND (OLD.tax_rate_id IS NOT NULL OR OLD.shipment_origin IS NOT NULL)
BEGIN
    UPDATE belegtransaktion
       SET tax_basis_netto = NULL,
           tax_basis_ust = NULL
     WHERE id = NEW.id;
END;

CREATE TRIGGER belegtransaktion_teilbeleg_insert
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

CREATE TRIGGER belegtransaktion_teilbeleg_löschen
BEFORE DELETE ON belegtransaktion
WHEN OLD.teil IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Teilbeleg lässt sich nicht löschen, die Aufteilung ist entschieden');
END;

CREATE TRIGGER belegtransaktion_teilbeleg_update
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

CREATE TRIGGER belegtransaktion_teile_summe_insert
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

CREATE TRIGGER belegtransaktion_teile_summe_update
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

DROP TABLE backup_113_woocommerce_warenbewegung;

DROP TABLE backup_113_vat_entry;

DROP TABLE backup_113_belegtransaktion_position;

DROP TABLE backup_113_belegtransaktion;
