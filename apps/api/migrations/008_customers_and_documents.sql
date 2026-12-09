-- Slice 2: Kunden, Beleg-Transaktionen, Produkte, Vendor-Aliases
--
-- Erweitert die Datenbank um:
-- 1. ALTER vendor: Tracking-Felder fuer Beleg-Quelle und Zahlungshistorie
-- 2. NEU customer: Kunden-Stammdaten (analog zu vendor, mit WC/LexOffice-Sync-Feldern)
-- 3. NEU belegtransaktion: Beleg-orientierte Rechnungen (Eingang + Ausgang)
--    NICHT zu verwechseln mit bank_transaction (= reine Bankbewegungen)
-- 4. NEU product: Produkt-Stammdaten (gekauft/verkauft)
-- 5. NEU belegtransaktion_position: Positionen pro Beleg-Transaktion
-- 6. NEU vendor_alias / customer_alias: Namens-Varianten fuer Merging
--
-- Einmalig anwendbar - wird von _run_migrations getrackt.

-- ===== 1. vendor erweitern =====
ALTER TABLE vendor ADD COLUMN external_source         TEXT;
ALTER TABLE vendor ADD COLUMN external_id             TEXT;
ALTER TABLE vendor ADD COLUMN first_seen_date         TEXT;
ALTER TABLE vendor ADD COLUMN last_seen_date          TEXT;
ALTER TABLE vendor ADD COLUMN total_payments_count    INTEGER NOT NULL DEFAULT 0;
ALTER TABLE vendor ADD COLUMN total_payments_brutto   REAL NOT NULL DEFAULT 0;

-- ===== 2. customer =====
CREATE TABLE IF NOT EXISTS customer (
    id                      TEXT PRIMARY KEY,
    name                    TEXT NOT NULL,
    display_name            TEXT,
    email                   TEXT,
    contact_person          TEXT,
    ust_idnr                TEXT,
    iban                    TEXT,
    strasse                 TEXT,
    plz                     TEXT,
    ort                     TEXT,
    land                    TEXT DEFAULT 'DE',
    status                  TEXT NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'inactive', 'blocked')),
    external_source         TEXT,
    external_id             TEXT,
    first_order_date        TEXT,
    last_order_date         TEXT,
    total_orders            INTEGER NOT NULL DEFAULT 0,
    total_revenue_netto     REAL NOT NULL DEFAULT 0,
    total_revenue_brutto    REAL NOT NULL DEFAULT 0,
    notes                   TEXT,
    url                     TEXT,
    created_at              TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at              TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_customer_status     ON customer(status);
CREATE INDEX IF NOT EXISTS idx_customer_email      ON customer(email);
CREATE INDEX IF NOT EXISTS idx_customer_extid      ON customer(external_source, external_id);
CREATE INDEX IF NOT EXISTS idx_customer_name_lower ON customer(LOWER(name));

-- ===== 3. product =====
CREATE TABLE IF NOT EXISTS product (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    type                TEXT NOT NULL DEFAULT 'physical'
                        CHECK (type IN ('physical', 'service', 'subscription', 'digital')),
    sku                 TEXT,
    category            TEXT,
    unit                TEXT NOT NULL DEFAULT 'Stk',
    default_price_netto REAL,
    ust_rate            REAL DEFAULT 0.19 CHECK (ust_rate >= 0 AND ust_rate <= 1),
    product_source      TEXT,
    external_id         TEXT,
    notes               TEXT,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_product_name  ON product(name);
CREATE INDEX IF NOT EXISTS idx_product_sku   ON product(sku);

-- ===== 4. belegtransaktion =====
CREATE TABLE IF NOT EXISTS belegtransaktion (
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
                                CHECK (source IN ('vision', 'lexoffice', 'woocommerce', 'datev_import', 'manual')),
    external_id                 TEXT,
    needs_review                INTEGER NOT NULL DEFAULT 0 CHECK (needs_review IN (0, 1)),
    notes                       TEXT,
    created_at                  TEXT NOT NULL DEFAULT (datetime('now')),

    -- vendor_id und customer_id muessen exklusiv sein (XOR)
    CHECK (
        (type = 'expense'   AND vendor_id   IS NOT NULL AND customer_id IS NULL) OR
        (type = 'income'    AND customer_id IS NOT NULL AND vendor_id   IS NULL) OR
        (type = 'sonstige'  AND (vendor_id IS NOT NULL OR customer_id IS NOT NULL OR (vendor_id IS NULL AND customer_id IS NULL)))
    )
);

CREATE INDEX IF NOT EXISTS idx_bt2_vendor       ON belegtransaktion(vendor_id);
CREATE INDEX IF NOT EXISTS idx_bt2_customer     ON belegtransaktion(customer_id);
CREATE INDEX IF NOT EXISTS idx_bt2_year         ON belegtransaktion(year);
CREATE INDEX IF NOT EXISTS idx_bt2_year_month   ON belegtransaktion(year, month);
CREATE INDEX IF NOT EXISTS idx_bt2_type         ON belegtransaktion(type);
CREATE INDEX IF NOT EXISTS idx_bt2_source       ON belegtransaktion(source);
CREATE INDEX IF NOT EXISTS idx_bt2_extid        ON belegtransaktion(source, external_id);
CREATE INDEX IF NOT EXISTS idx_bt2_beleg_path   ON belegtransaktion(beleg_path);

-- ===== 5. belegtransaktion_position =====
CREATE TABLE IF NOT EXISTS belegtransaktion_position (
    id                  TEXT PRIMARY KEY,
    belegtransaktion_id TEXT NOT NULL REFERENCES belegtransaktion(id) ON DELETE CASCADE,
    product_id          TEXT REFERENCES product(id),
    position_nr         INTEGER NOT NULL DEFAULT 1,
    description         TEXT NOT NULL,
    quantity            REAL NOT NULL DEFAULT 1,
    unit_price_netto    REAL,
    ust_rate            REAL,
    total_netto         REAL,
    total_brutto        REAL,
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_btp_bt       ON belegtransaktion_position(belegtransaktion_id);
CREATE INDEX IF NOT EXISTS idx_btp_product  ON belegtransaktion_position(product_id);

-- ===== 6. vendor_alias =====
CREATE TABLE IF NOT EXISTS vendor_alias (
    id          TEXT PRIMARY KEY,
    vendor_id   TEXT NOT NULL REFERENCES vendor(id) ON DELETE CASCADE,
    alias_name  TEXT NOT NULL,
    source      TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(vendor_id, alias_name)
);

CREATE INDEX IF NOT EXISTS idx_valias_name_lower ON vendor_alias(LOWER(alias_name));

-- ===== 7. customer_alias =====
CREATE TABLE IF NOT EXISTS customer_alias (
    id          TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
    alias_name  TEXT NOT NULL,
    source      TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(customer_id, alias_name)
);

CREATE INDEX IF NOT EXISTS idx_calias_name_lower ON customer_alias(LOWER(alias_name));
