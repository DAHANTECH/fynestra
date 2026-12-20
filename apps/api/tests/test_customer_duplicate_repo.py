import aiosqlite
import pytest

from app.repositories.customer_duplicate_repo import (
    dismiss_customer_duplicate,
    fetch_customer_duplicate_candidates,
    merge_customers,
)
from app.repositories.customer_repo import fetch_customer_by_id


async def _db():
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(
        """
        CREATE TABLE customer (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            display_name TEXT,
            email TEXT,
            contact_person TEXT,
            phone TEXT,
            ust_idnr TEXT,
            strasse TEXT,
            plz TEXT,
            ort TEXT,
            land TEXT DEFAULT 'DE',
            status TEXT NOT NULL DEFAULT 'active',
            external_source TEXT,
            external_id TEXT,
            first_order_date TEXT,
            last_order_date TEXT,
            total_orders INTEGER NOT NULL DEFAULT 0,
            total_revenue_netto REAL NOT NULL DEFAULT 0,
            total_revenue_brutto REAL NOT NULL DEFAULT 0,
            testimonial_status TEXT NOT NULL DEFAULT 'unknown',
            notes TEXT,
            url TEXT,
            sha_version_override TEXT,
            merged_into_customer_id TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE vendor (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL
        );
        CREATE TABLE customer_alias (
            id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
            alias_name TEXT NOT NULL,
            source TEXT,
            UNIQUE(customer_id, alias_name)
        );
        CREATE TABLE customer_order_snapshot (
            id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
            source TEXT NOT NULL DEFAULT 'woocommerce',
            external_order_id TEXT,
            order_number TEXT,
            date TEXT,
            status TEXT,
            paid INTEGER NOT NULL DEFAULT 0,
            products_json TEXT NOT NULL DEFAULT '[]',
            total_brutto REAL NOT NULL DEFAULT 0,
            currency TEXT NOT NULL DEFAULT 'EUR',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(source, external_order_id)
        );
        CREATE TABLE customer_testimonial_snapshot (
            id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
            source TEXT NOT NULL DEFAULT 'typeform',
            external_response_id TEXT NOT NULL,
            form_id TEXT NOT NULL,
            form_title TEXT,
            submitted_at TEXT,
            email TEXT,
            respondent_name TEXT,
            rating REAL,
            summary_text TEXT,
            answers_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(source, external_response_id, customer_id)
        );
        -- Stornopaare eigener Rechnungen (Migration 116) fließen in die Kundenaggregate ein.
        CREATE TABLE eigene_rechnung (belegtransaktion_id TEXT PRIMARY KEY, art TEXT NOT NULL, storno_von TEXT);
        CREATE TABLE belegtransaktion (
            id TEXT PRIMARY KEY,
            type TEXT NOT NULL,
            customer_id TEXT REFERENCES customer(id),
            date TEXT,
            year INTEGER NOT NULL DEFAULT 2026,
            month INTEGER NOT NULL DEFAULT 1,
            netto REAL,
            brutto REAL,
            is_cancelled INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL DEFAULT 'manual',
            external_id TEXT
        );
        CREATE TABLE customer_duplicate_review (
            id TEXT PRIMARY KEY,
            left_customer_id TEXT NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
            right_customer_id TEXT NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
            decision TEXT NOT NULL,
            winner_customer_id TEXT REFERENCES customer(id),
            reason TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(left_customer_id, right_customer_id)
        );
        CREATE TABLE audit_log (
            id TEXT PRIMARY KEY,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            action TEXT NOT NULL,
            changed_at TEXT NOT NULL DEFAULT (datetime('now')),
            actor TEXT,
            before_json TEXT,
            after_json TEXT,
            reason TEXT,
            reversal_of TEXT
        );
        """
    )
    return db


@pytest.mark.asyncio
async def test_fetch_customer_duplicate_candidates_prefers_buyer_for_same_email():
    db = await _db()
    await db.executemany(
        """
        INSERT INTO customer
            (id, name, display_name, email, phone, strasse, plz, ort, land, status, external_source, external_id, first_order_date, last_order_date, total_orders, total_revenue_brutto, testimonial_status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('cust_buyer', 'Max Mustermann', None, 'same@example.com', '+45123', 'Musterweg 7', '9493', 'Musterort', 'DK', 'woocommerce', 'wc_1', '2025-10-06', '2026-06-08', 2, 720.00, 'unknown'),
            ('cust_seed', 'Mustermann, Max', None, 'same@example.com', '+45123', 'Musterweg 7', '9493', 'Musterort', 'DK', 'partner_seed', 'seed_1', None, None, 0, 0, 'unknown'),
        ],
    )
    await db.executemany(
        "INSERT INTO customer_alias (id, customer_id, alias_name, source) VALUES (?, ?, ?, ?)",
        [
            ('a1', 'cust_buyer', 'Max Mustermann', 'seed'),
            ('a2', 'cust_seed', 'Mustermann, Max', 'seed'),
        ],
    )
    await db.commit()

    results = await fetch_customer_duplicate_candidates(db)

    assert len(results) == 1
    assert results[0].suggested_primary_customer_id == 'cust_buyer'
    assert 'email_exact' in results[0].reasons
    assert 'address_exact' in results[0].reasons
    await db.close()


@pytest.mark.asyncio
async def test_dismiss_customer_duplicate_hides_pair_from_review():
    db = await _db()
    await db.executemany(
        """
        INSERT INTO customer
            (id, name, email, phone, plz, ort, land, status, external_source, external_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
        """,
        [
            ('cust_1', 'Erika Musterfrau', 'erika@example.com', '+49111', '12345', 'Berlin', 'DE', 'woocommerce', 'wc_1'),
            ('cust_2', 'Musterfrau, Erika', 'erika@example.com', '+49111', '12345', 'Berlin', 'DE', 'partner_seed', 'seed_1'),
        ],
    )
    await db.commit()

    before = await fetch_customer_duplicate_candidates(db)
    assert len(before) == 1

    result = await dismiss_customer_duplicate(db, 'cust_1', 'cust_2', reason='bereits geprüft')
    await db.commit()

    after = await fetch_customer_duplicate_candidates(db)
    assert result.decision == 'keep_separate'
    assert after == []

    customer = await fetch_customer_by_id(db, 'cust_1')
    assert customer is not None
    assert customer.review_history[0].kind == 'duplicate'
    assert customer.review_history[0].action == 'Dublette getrennt belassen'
    assert 'eigenständiger Kontakt' in customer.review_history[0].detail
    await db.close()


@pytest.mark.asyncio
async def test_merged_customer_duplicate_hides_pair_from_review():
    db = await _db()
    await db.executemany(
        """
        INSERT INTO customer
            (id, name, email, phone, plz, ort, land, status, external_source, external_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
        """,
        [
            ('cust_1', 'Maria MusterkundeC', 'maria@example.com', '+43699', '6850', 'Musterort', 'AT', 'woocommerce', 'wc_1'),
            ('cust_2', 'MusterkundeC, Maria', 'maria@example.com', '+43699', '6850', 'Musterort', 'AT', 'partner_seed', 'seed_1'),
        ],
    )
    await db.execute(
        """
        INSERT INTO customer_duplicate_review
            (id, left_customer_id, right_customer_id, decision, winner_customer_id, reason)
        VALUES
            ('review_1', 'cust_1', 'cust_2', 'merged', 'cust_1', 'bereits automatisch zusammengeführt')
        """
    )
    await db.commit()

    results = await fetch_customer_duplicate_candidates(db)

    assert results == []
    await db.close()


@pytest.mark.asyncio
async def test_merge_customers_moves_related_rows_and_marks_secondary_merged():
    db = await _db()
    await db.executemany(
        """
        INSERT INTO customer
            (id, name, display_name, email, contact_person, phone, strasse, plz, ort, land, status, external_source, external_id, first_order_date, last_order_date, total_orders, total_revenue_brutto, testimonial_status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('cust_primary', 'Erika Maria Musterfrau', 'Erika Maria Musterfrau', 'erika@example.com', 'Erika', '', '', '', '', 'ES', 'woocommerce', 'wc_erika', '2024-05-22', '2026-06-11', 2, 238.0, 'received', 'bestehend'),
            ('cust_secondary', 'Musterfrau, Erika Maria', None, 'erika@example.com', 'Beispiel Hotel', '+4900000001001', 'Musterstraße 8', '12555', 'Berlin', 'DE', 'partner_seed', 'seed_erika', None, None, 0, 0, 'unknown', 'seed'),
        ],
    )
    await db.execute(
        """
        INSERT INTO customer_order_snapshot
            (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto)
        VALUES ('order_1', 'cust_secondary', 'woocommerce', '70010', '910000101', '2025-10-06', 'completed', 1, '[]', 720.00)
        """
    )
    await db.execute(
        """
        INSERT INTO customer_testimonial_snapshot
            (id, customer_id, source, external_response_id, form_id, form_title, submitted_at, email, respondent_name, rating, summary_text, answers_json)
        VALUES ('testimonial_1', 'cust_secondary', 'typeform', 'resp_1', 'form_1', 'Erfahrungsberichte', '2026-01-01T10:00:00', 'erika@example.com', 'Erika', 5, 'Top', '[]')
        """
    )
    await db.execute(
        """
        INSERT INTO belegtransaktion
            (id, type, customer_id, date, year, month, netto, brutto, is_cancelled)
        VALUES ('income_1', 'income', 'cust_secondary', '2026-06-11', 2026, 6, 200.00, 238.0, 0)
        """
    )
    await db.execute(
        "INSERT INTO customer_alias (id, customer_id, alias_name, source) VALUES ('alias_1', 'cust_secondary', 'Musterfrau, Erika Maria', 'seed')"
    )
    await db.commit()

    result = await merge_customers(db, 'cust_primary', 'cust_secondary', reason='gleiche Käuferin')
    await db.commit()

    primary = await (await db.execute("SELECT * FROM customer WHERE id='cust_primary'")).fetchone()
    secondary = await (await db.execute("SELECT * FROM customer WHERE id='cust_secondary'")).fetchone()
    moved_order = await (await db.execute("SELECT customer_id FROM customer_order_snapshot WHERE id='order_1'")).fetchone()
    moved_testimonial = await (await db.execute("SELECT customer_id FROM customer_testimonial_snapshot WHERE id='testimonial_1'")).fetchone()
    moved_income = await (await db.execute("SELECT customer_id FROM belegtransaktion WHERE id='income_1'")).fetchone()
    alias_count = await (await db.execute("SELECT COUNT(*) AS n FROM customer_alias WHERE customer_id='cust_primary'")).fetchone()
    review = await (await db.execute("SELECT decision, winner_customer_id FROM customer_duplicate_review")).fetchone()

    assert result.decision == 'merged'
    assert primary['phone'] == '+4900000001001'
    assert primary['strasse'] == 'Musterstraße 8'
    assert 'Zusammengeführt aus Musterfrau, Erika Maria' in primary['notes']
    assert secondary['merged_into_customer_id'] == 'cust_primary'
    assert secondary['status'] == 'inactive'
    assert moved_order['customer_id'] == 'cust_primary'
    assert moved_testimonial['customer_id'] == 'cust_primary'
    assert moved_income['customer_id'] == 'cust_primary'
    assert alias_count['n'] >= 2
    assert review['decision'] == 'merged'
    assert review['winner_customer_id'] == 'cust_primary'

    customer = await fetch_customer_by_id(db, 'cust_primary')
    assert customer is not None
    assert customer.review_history[0].kind == 'duplicate'
    assert customer.review_history[0].action == 'Dublette zusammengeführt'
    assert 'Hauptkontakt' in customer.review_history[0].detail
    await db.close()
