import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_v2_db
from app.main import app
from app.repositories.booking_repo import fetch_bookings, run_document_matching, save_booking_match_review
from app.repositories.receipt_repo import ReceiptCreateInput, create_receipt


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(
        """
        CREATE TABLE category (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          cost_type TEXT NOT NULL
        );
        CREATE TABLE vendor (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          category_id TEXT,
          status TEXT NOT NULL DEFAULT 'active'
        );
        CREATE TABLE customer (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          email TEXT
        );
        CREATE TABLE customer_order_snapshot (
          id TEXT PRIMARY KEY,
          customer_id TEXT NOT NULL,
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
        CREATE TABLE expense (
          id TEXT PRIMARY KEY,
          vendor_id TEXT,
          category_id TEXT,
          amount_netto REAL NOT NULL DEFAULT 0,
          vat_rate REAL NOT NULL DEFAULT 0.19,
          date TEXT,
          month INTEGER,
          year INTEGER,
          receipt_id TEXT,
          notes TEXT,
          import_key TEXT UNIQUE
        );
        CREATE TABLE receipt (
          id TEXT PRIMARY KEY,
          vendor_id TEXT,
          document_type TEXT,
          file_path TEXT,
          mime_type TEXT,
          invoice_number TEXT,
          document_date TEXT,
          gross_amount REAL,
          vat_amount REAL,
          file_sha256 TEXT,
          source_external_id TEXT,
          status TEXT NOT NULL DEFAULT 'pending',
          notes TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE UNIQUE INDEX idx_receipt_file_sha256_unique
          ON receipt(file_sha256)
          WHERE file_sha256 IS NOT NULL;
        CREATE UNIQUE INDEX idx_receipt_source_external_id_unique
          ON receipt(source_external_id)
          WHERE source_external_id IS NOT NULL;
        CREATE TABLE document_upload_event (
          id TEXT PRIMARY KEY,
          kind TEXT NOT NULL CHECK (kind IN ('fyrst_csv_upload', 'receipt_inbox_upload')),
          source TEXT NOT NULL CHECK (source IN ('fyrst_csv', 'receipt_inbox', 'google_drive_import')),
          filename TEXT,
          file_sha256 TEXT,
          document_type TEXT,
          period_start TEXT,
          period_end TEXT,
          scan_path TEXT,
          item_count INTEGER NOT NULL DEFAULT 0,
          created_count INTEGER NOT NULL DEFAULT 0,
          duplicate_count INTEGER NOT NULL DEFAULT 0,
          rejected_count INTEGER NOT NULL DEFAULT 0,
          occurred_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE dedup_index (
          id TEXT PRIMARY KEY,
          source_sha256 TEXT NOT NULL UNIQUE,
          semantic_key TEXT,
          dedup_source TEXT NOT NULL CHECK (dedup_source IN ('backfill', 'gmail_import', 'local_receipt_import')),
          source_ref TEXT,
          beleg_nr TEXT,
          betrag TEXT,
          ziel_dateiname TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE document_source_sync_event (
          id TEXT PRIMARY KEY,
          source TEXT NOT NULL,
          action TEXT NOT NULL,
          status TEXT NOT NULL,
          period_start TEXT,
          period_end TEXT,
          item_count INTEGER NOT NULL DEFAULT 0,
          imported_count INTEGER NOT NULL DEFAULT 0,
          updated_count INTEGER NOT NULL DEFAULT 0,
          duplicate_count INTEGER NOT NULL DEFAULT 0,
          fee_count INTEGER NOT NULL DEFAULT 0,
          error_count INTEGER NOT NULL DEFAULT 0,
          message TEXT,
          occurred_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE document_payment_source_item (
          id TEXT PRIMARY KEY,
          source TEXT NOT NULL,
          external_id TEXT NOT NULL,
          occurred_at TEXT,
          gross_amount REAL,
          fee_amount REAL NOT NULL DEFAULT 0,
          net_amount REAL,
          currency TEXT,
          status TEXT,
          raw_kind TEXT,
          counterparty TEXT,
          description TEXT,
          raw_json TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT NOT NULL DEFAULT (datetime('now')),
          UNIQUE(source, external_id)
        );
        CREATE TABLE service_credential (
          service TEXT PRIMARY KEY,
          encrypted_key TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'untested',
          last_tested_at TEXT,
          last_message TEXT,
          updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE receipt_task (
          id TEXT PRIMARY KEY,
          source TEXT NOT NULL,
          bank_transaction_id TEXT,
          expense_id TEXT NOT NULL,
          vendor_id TEXT,
          status TEXT NOT NULL DEFAULT 'open',
          note TEXT,
          resolved_receipt_id TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          resolved_at TEXT,
          closed_at TEXT,
          cancel_reason TEXT
        );
        CREATE TABLE bank_transaction (
          id TEXT PRIMARY KEY,
          date TEXT,
          month INTEGER,
          year INTEGER,
          counterparty TEXT NOT NULL DEFAULT '',
          purpose TEXT NOT NULL DEFAULT '',
          amount REAL,
          direction TEXT,
          vendor_id TEXT,
          expense_id TEXT,
          status TEXT NOT NULL DEFAULT 'unmatched',
          source_file TEXT NOT NULL DEFAULT '',
          import_key TEXT UNIQUE,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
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
          reason TEXT
        );
        CREATE TABLE document_match_review (
          id TEXT PRIMARY KEY,
          bank_transaction_id TEXT NOT NULL,
          suggestion_id TEXT NOT NULL,
          status TEXT NOT NULL CHECK (status IN ('confirmed', 'rejected')),
          note TEXT,
          suggestion_kind TEXT NOT NULL CHECK (suggestion_kind IN ('payment_context', 'receipt_candidate', 'order_context')),
          suggestion_source TEXT NOT NULL CHECK (suggestion_source IN ('paypal', 'stripe', 'receipt', 'woocommerce')),
          confidence INTEGER NOT NULL CHECK (confidence BETWEEN 0 AND 100),
          receipt_id TEXT,
          order_id TEXT,
          payment_source TEXT CHECK (payment_source IS NULL OR payment_source IN ('paypal', 'stripe')),
          payment_external_id TEXT,
          amount_delta REAL,
          decided_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT NOT NULL DEFAULT (datetime('now')),
          UNIQUE(bank_transaction_id, suggestion_id)
        );
        CREATE TABLE document_match_run (
          id TEXT PRIMARY KEY,
          scope_year INTEGER,
          status TEXT NOT NULL,
          bookings_scanned INTEGER NOT NULL DEFAULT 0,
          suggestions_active INTEGER NOT NULL DEFAULT 0,
          suggestions_created INTEGER NOT NULL DEFAULT 0,
          suggestions_updated INTEGER NOT NULL DEFAULT 0,
          suggestions_stale INTEGER NOT NULL DEFAULT 0,
          error_count INTEGER NOT NULL DEFAULT 0,
          message TEXT,
          started_at TEXT NOT NULL DEFAULT (datetime('now')),
          completed_at TEXT
        );
        CREATE TABLE document_match_suggestion (
          id TEXT PRIMARY KEY,
          run_id TEXT,
          bank_transaction_id TEXT NOT NULL,
          suggestion_id TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'active',
          suggestion_kind TEXT NOT NULL,
          suggestion_source TEXT NOT NULL,
          confidence INTEGER NOT NULL,
          label TEXT NOT NULL,
          detail TEXT NOT NULL,
          amount_delta REAL,
          payment_source TEXT,
          payment_external_id TEXT,
          payment_occurred_at TEXT,
          payment_gross_amount REAL,
          payment_fee_amount REAL,
          payment_net_amount REAL,
          receipt_id TEXT,
          receipt_invoice_number TEXT,
          receipt_document_date TEXT,
          receipt_gross_amount REAL,
          receipt_file_path TEXT,
          actionable INTEGER NOT NULL DEFAULT 0,
          order_id TEXT,
          order_external_id TEXT,
          order_number TEXT,
          order_date TEXT,
          order_status TEXT,
          order_total_brutto REAL,
          order_currency TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT NOT NULL DEFAULT (datetime('now')),
          UNIQUE(bank_transaction_id, suggestion_id)
        );
        """
    )
    await db.execute(
        "INSERT INTO category (id, name, cost_type) VALUES ('cat-hosting', 'Hosting', 'BETRIEBSAUSG')"
    )
    await db.execute(
        "INSERT INTO vendor (id, name, category_id) VALUES ('ven-acme', 'ACME GmbH', 'cat-hosting')"
    )
    await db.execute(
        "INSERT INTO customer (id, name, email) VALUES ('cust-woo', 'Woo Kunde', 'woo@example.test')"
    )
    await db.commit()
    return db


async def _seed_matched_booking(db: aiosqlite.Connection, *, receipt_id: str | None = None) -> None:
    if receipt_id is not None:
        await db.execute(
            """
            INSERT INTO receipt
              (id, vendor_id, document_type, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
            VALUES (?, 'ven-acme', 'rechnungseingang', '/receipts/acme-alt.pdf', 'application/pdf', 'ACME-ALT', '2026-01-10', 14.68, 2.34, 'linked', 'Altbeleg')
            """,
            (receipt_id,),
        )
    await db.execute(
        """
        INSERT INTO expense
          (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year, receipt_id, notes)
        VALUES ('exp-acme-jan', 'ven-acme', 'cat-hosting', 12.34, 0.19, '2026-01-10', 1, 2026, ?, 'Hosting Januar')
        """,
        (receipt_id,),
    )
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, direction, vendor_id, expense_id, status, source_file)
        VALUES ('bt-acme-jan', '2026-01-10', 1, 2026, 'ACME GmbH', 'Hosting Januar', 14.68, 'outflow', 'ven-acme', 'exp-acme-jan', 'matched', 'FYRST_2026-01.csv')
        """
    )
    await db.commit()


@pytest.mark.asyncio
async def test_fetch_bookings_exposes_receipt_link_from_expense():
    db = await _setup_db()
    await _seed_matched_booking(db, receipt_id='rec-existing')

    bookings = await fetch_bookings(db, year=2026)

    assert len(bookings) == 1
    assert bookings[0].has_expense is True
    assert bookings[0].expense_id == 'exp-acme-jan'
    assert bookings[0].expense_cost_type == 'BETRIEBSAUSG'
    assert bookings[0].expense_amount_netto == 12.34
    assert bookings[0].receipt_id == 'rec-existing'
    assert bookings[0].receipt_status == 'linked'
    assert bookings[0].receipt_document_type == 'rechnungseingang'
    assert bookings[0].receipt_file_path == '/receipts/acme-alt.pdf'
    assert bookings[0].receipt_invoice_number == 'ACME-ALT'
    assert bookings[0].receipt_document_date == '2026-01-10'
    assert bookings[0].receipt_gross_amount == 14.68
    assert bookings[0].receipt_vat_amount == 2.34
    assert bookings[0].open_receipt_task_id is None
    assert bookings[0].open_receipt_task_note is None

    await db.close()


@pytest.mark.asyncio
async def test_bookings_route_exposes_receipt_evidence_fields_from_temp_db():
    db = await _setup_db()
    await _seed_matched_booking(db, receipt_id='rec-existing')

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.get('/api/bookings?year=2026')
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload[0]['id'] == 'bt-acme-jan'
    assert payload[0]['has_expense'] is True
    assert payload[0]['expense_id'] == 'exp-acme-jan'
    assert payload[0]['expense_cost_type'] == 'BETRIEBSAUSG'
    assert payload[0]['expense_amount_netto'] == 12.34
    assert payload[0]['receipt_id'] == 'rec-existing'
    assert payload[0]['receipt_document_type'] == 'rechnungseingang'
    assert payload[0]['receipt_invoice_number'] == 'ACME-ALT'
    assert payload[0]['receipt_file_path'] == '/receipts/acme-alt.pdf'
    assert payload[0]['receipt_gross_amount'] == 14.68
    assert payload[0]['receipt_vat_amount'] == 2.34
    assert payload[0]['open_receipt_task_id'] is None
    assert payload[0]['open_receipt_task_note'] is None

    await db.close()


@pytest.mark.asyncio
async def test_fetch_bookings_exposes_payment_fee_matching_suggestion_with_unlinked_receipt():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        """
        UPDATE bank_transaction
        SET counterparty = 'PayPal Europe', purpose = 'PayPal Auszahlung WooCommerce 123', amount = 96.90, direction = 'inflow'
        WHERE id = 'bt-acme-jan'
        """
    )
    await db.execute(
        """
        INSERT INTO document_payment_source_item
          (id, source, external_id, occurred_at, gross_amount, fee_amount, net_amount, currency, status, raw_kind, counterparty, description, raw_json)
        VALUES
          ('dpsi-paypal-1', 'paypal', 'pp-1', '2026-01-10T10:00:00Z', 100.0, 3.10, 96.90, 'EUR', 'S', 'T0006', 'PayPal Kunde', 'WooCommerce Bestellung 123', '{}')
        """
    )
    await db.execute(
        """
        INSERT INTO customer_order_snapshot
          (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto, currency)
        VALUES
          ('wc-order-123', 'cust-woo', 'woocommerce', '123', '123', '2026-01-10', 'completed', 1, '["Mineral"]', 100.0, 'EUR')
        """
    )
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, document_type, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES
          ('rec-woo-123', NULL, 'rechnungsausgang', '/receipts/woo-123.pdf', 'application/pdf', 'WC-123', '2026-01-10', 100.0, 15.97, 'pending', 'WooCommerce Bestellung 123')
        """
    )
    await db.commit()

    bookings = await fetch_bookings(db, year=2026)

    assert len(bookings) == 1
    suggestion = bookings[0].matching_suggestions[0]
    assert suggestion.kind == 'payment_context'
    assert suggestion.source == 'paypal'
    assert suggestion.payment_gross_amount == 100.0
    assert suggestion.payment_fee_amount == 3.1
    assert suggestion.payment_net_amount == 96.9
    assert suggestion.order_id == 'wc-order-123'
    assert suggestion.order_number == '123'
    assert suggestion.order_total_brutto == 100.0
    assert suggestion.receipt_id == 'rec-woo-123'
    assert suggestion.actionable is True
    assert suggestion.amount_delta == 0

    await db.close()


@pytest.mark.asyncio
async def test_run_document_matching_persists_suggestions_without_auto_linking():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        """
        UPDATE bank_transaction
        SET counterparty = 'PayPal Europe', purpose = 'PayPal Auszahlung WooCommerce 123', amount = 96.90, direction = 'inflow'
        WHERE id = 'bt-acme-jan'
        """
    )
    await db.execute(
        """
        INSERT INTO document_payment_source_item
          (id, source, external_id, occurred_at, gross_amount, fee_amount, net_amount, currency, status, raw_kind, counterparty, description, raw_json)
        VALUES
          ('dpsi-paypal-run', 'paypal', 'pp-run', '2026-01-10T10:00:00Z', 100.0, 3.10, 96.90, 'EUR', 'S', 'T0006', 'PayPal Kunde', 'WooCommerce Bestellung 123', '{}')
        """
    )
    await db.execute(
        """
        INSERT INTO customer_order_snapshot
          (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto, currency)
        VALUES
          ('wc-order-run', 'cust-woo', 'woocommerce', '123', '123', '2026-01-10', 'completed', 1, '["Mineral"]', 100.0, 'EUR')
        """
    )
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, document_type, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES
          ('rec-run', NULL, 'rechnungsausgang', '/receipts/run.pdf', 'application/pdf', 'WC-123', '2026-01-10', 100.0, 15.97, 'pending', 'WooCommerce Bestellung 123')
        """
    )
    await db.commit()

    result = await run_document_matching(db, year=2026)

    assert result.status == 'success'
    assert result.bookings_scanned == 1
    assert result.suggestions_active == 1
    assert result.suggestions_created == 1
    assert result.suggestions_updated == 0
    persisted = await (await db.execute('SELECT * FROM document_match_suggestion WHERE bank_transaction_id = ?', ('bt-acme-jan',))).fetchone()
    expense = await (await db.execute('SELECT receipt_id FROM expense WHERE id = ?', ('exp-acme-jan',))).fetchone()
    audit = await (await db.execute("SELECT entity_type, reason FROM audit_log WHERE entity_type = 'document_match_run'")).fetchone()
    assert persisted['suggestion_id'] == 'payment:paypal:pp-run'
    assert persisted['status'] == 'active'
    assert persisted['payment_external_id'] == 'pp-run'
    assert persisted['receipt_id'] == 'rec-run'
    assert persisted['actionable'] == 1
    assert expense['receipt_id'] is None
    assert audit['entity_type'] == 'document_match_run'
    assert 'Keine automatische Belegverknuepfung' in audit['reason']

    bookings = await fetch_bookings(db, year=2026)

    assert bookings[0].matching_suggestions[0].id == 'payment:paypal:pp-run'
    assert bookings[0].matching_suggestions[0].receipt_id == 'rec-run'

    await db.close()


@pytest.mark.asyncio
async def test_run_document_matching_updates_existing_and_marks_stale_suggestions():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, document_type, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES
          ('rec-stale', 'ven-acme', 'rechnungseingang', '/receipts/stale.pdf', 'application/pdf', 'ACME-STALE', '2026-01-10', 14.68, 2.34, 'pending', 'Erster Kandidat')
        """
    )
    await db.commit()

    first = await run_document_matching(db, year=2026)
    assert first.suggestions_created == 1

    await db.execute("UPDATE receipt SET status = 'linked' WHERE id = 'rec-stale'")
    await db.commit()

    second = await run_document_matching(db, year=2026)

    assert second.status == 'noop'
    assert second.suggestions_active == 0
    assert second.suggestions_stale == 1
    stale = await (await db.execute(
        "SELECT status FROM document_match_suggestion WHERE bank_transaction_id = ? AND suggestion_id = ?",
        ('bt-acme-jan', 'receipt:rec-stale'),
    )).fetchone()
    bookings = await fetch_bookings(db, year=2026)
    assert stale['status'] == 'stale'
    assert bookings[0].matching_suggestions == []

    await db.close()


@pytest.mark.asyncio
async def test_bookings_route_runs_document_matching_from_temp_db():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, document_type, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES
          ('rec-route-run', 'ven-acme', 'rechnungseingang', '/receipts/route-run.pdf', 'application/pdf', 'ACME-RUN', '2026-01-10', 14.68, 2.34, 'pending', 'Route Run')
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/bookings/matching-run', json={'year': 2026})
            bookings_response = await client.get('/api/bookings?year=2026')
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload['status'] == 'success'
    assert payload['bookings_scanned'] == 1
    assert payload['suggestions_active'] == 1
    assert payload['suggestions_created'] == 1
    bookings_payload = bookings_response.json()
    assert bookings_payload[0]['matching_suggestions'][0]['id'] == 'receipt:rec-route-run'
    assert bookings_payload[0]['matching_suggestions'][0]['actionable'] is True

    await db.close()


@pytest.mark.asyncio
async def test_review_booking_match_suggestion_persists_decision_without_auto_linking():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        """
        UPDATE bank_transaction
        SET counterparty = 'PayPal Europe', purpose = 'PayPal Auszahlung WooCommerce 123', amount = 96.90, direction = 'inflow'
        WHERE id = 'bt-acme-jan'
        """
    )
    await db.execute(
        """
        INSERT INTO document_payment_source_item
          (id, source, external_id, occurred_at, gross_amount, fee_amount, net_amount, currency, status, raw_kind, counterparty, description, raw_json)
        VALUES
          ('dpsi-paypal-review', 'paypal', 'pp-review', '2026-01-10T10:00:00Z', 100.0, 3.10, 96.90, 'EUR', 'S', 'T0006', 'PayPal Kunde', 'WooCommerce Bestellung 123', '{}')
        """
    )
    await db.execute(
        """
        INSERT INTO customer_order_snapshot
          (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto, currency)
        VALUES
          ('wc-order-review', 'cust-woo', 'woocommerce', '123', '123', '2026-01-10', 'completed', 1, '["Mineral"]', 100.0, 'EUR')
        """
    )
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, document_type, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES
          ('rec-review', NULL, 'rechnungsausgang', '/receipts/review.pdf', 'application/pdf', 'WC-123', '2026-01-10', 100.0, 15.97, 'pending', 'WooCommerce Bestellung 123')
        """
    )
    await db.commit()

    result = await save_booking_match_review(
        db,
        booking_id='bt-acme-jan',
        suggestion_id='payment:paypal:pp-review',
        status='confirmed',
        note='passt nach Sichtprüfung',
    )

    assert result.note == 'Vorschlag wurde bestätigt.'
    suggestion = result.booking.matching_suggestions[0]
    assert suggestion.review_status == 'confirmed'
    assert suggestion.review_note == 'passt nach Sichtprüfung'
    assert suggestion.receipt_id == 'rec-review'
    expense = await (await db.execute('SELECT receipt_id FROM expense WHERE id = ?', ('exp-acme-jan',))).fetchone()
    receipt = await (await db.execute('SELECT status FROM receipt WHERE id = ?', ('rec-review',))).fetchone()
    review = await (await db.execute('SELECT * FROM document_match_review WHERE bank_transaction_id = ?', ('bt-acme-jan',))).fetchone()
    audits = await (await db.execute('SELECT entity_type, action, reason FROM audit_log ORDER BY changed_at')).fetchall()
    assert expense['receipt_id'] is None
    assert receipt['status'] == 'pending'
    assert review['status'] == 'confirmed'
    assert review['suggestion_kind'] == 'payment_context'
    assert review['suggestion_source'] == 'paypal'
    assert review['receipt_id'] == 'rec-review'
    assert review['payment_external_id'] == 'pp-review'
    assert audits[-1]['entity_type'] == 'document_match_review'
    assert audits[-1]['action'] == 'create'
    assert 'Keine automatische Belegverknuepfung' in audits[-1]['reason']

    await db.close()


@pytest.mark.asyncio
async def test_review_booking_match_suggestion_rejects_stale_or_unknown_suggestion():
    db = await _setup_db()
    await _seed_matched_booking(db)

    with pytest.raises(ValueError, match='nicht mehr aktuell'):
        await save_booking_match_review(
            db,
            booking_id='bt-acme-jan',
            suggestion_id='receipt:does-not-exist',
            status='confirmed',
        )

    await db.close()


@pytest.mark.asyncio
async def test_bookings_route_reviews_matching_suggestion_from_temp_db():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, document_type, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES
          ('rec-route-review', 'ven-acme', 'rechnungseingang', '/receipts/route-review.pdf', 'application/pdf', 'ACME-REVIEW', '2026-01-10', 14.68, 2.34, 'pending', 'Route Review')
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/bookings/bt-acme-jan/match-review',
                json={
                    'suggestion_id': 'receipt:rec-route-review',
                    'status': 'rejected',
                    'note': 'falsche Rechnung',
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload['note'] == 'Vorschlag wurde abgelehnt.'
    suggestion = payload['booking']['matching_suggestions'][0]
    assert suggestion['id'] == 'receipt:rec-route-review'
    assert suggestion['review_status'] == 'rejected'
    assert suggestion['review_note'] == 'falsche Rechnung'
    assert payload['booking']['matching_review_status'] == 'rejected'

    await db.close()


@pytest.mark.asyncio
async def test_fetch_bookings_exposes_direct_woocommerce_order_context_with_receipt():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        """
        UPDATE bank_transaction
        SET counterparty = 'WooCommerce Payments', purpose = 'Shop Bestellung 456', amount = 119.0, direction = 'inflow'
        WHERE id = 'bt-acme-jan'
        """
    )
    await db.execute(
        """
        INSERT INTO customer_order_snapshot
          (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto, currency)
        VALUES
          ('wc-order-456', 'cust-woo', 'woocommerce', '456', '456', '2026-01-10', 'processing', 1, '["Workshop"]', 119.0, 'EUR')
        """
    )
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, document_type, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES
          ('rec-woo-456', NULL, 'rechnungsausgang', '/receipts/woo-456.pdf', 'application/pdf', 'WC-456', '2026-01-10', 119.0, 19.0, 'pending', 'Shop Bestellung 456')
        """
    )
    await db.commit()

    bookings = await fetch_bookings(db, year=2026)

    suggestion = bookings[0].matching_suggestions[0]
    assert suggestion.kind == 'order_context'
    assert suggestion.source == 'woocommerce'
    assert suggestion.order_id == 'wc-order-456'
    assert suggestion.order_number == '456'
    assert suggestion.order_total_brutto == 119.0
    assert suggestion.receipt_id == 'rec-woo-456'
    assert suggestion.actionable is True
    assert suggestion.amount_delta == 0

    await db.close()


@pytest.mark.asyncio
async def test_fetch_bookings_ignores_unpaid_and_non_eur_woocommerce_order_context():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        """
        UPDATE bank_transaction
        SET counterparty = 'WooCommerce Payments', purpose = 'Shop Bestellung 789', amount = 119.0, direction = 'inflow'
        WHERE id = 'bt-acme-jan'
        """
    )
    await db.executemany(
        """
        INSERT INTO customer_order_snapshot
          (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto, currency)
        VALUES
          (?, 'cust-woo', 'woocommerce', ?, ?, '2026-01-10', ?, ?, '[]', 119.0, ?)
        """,
        [
            ('wc-order-unpaid', '789-unpaid', '789-unpaid', 'pending', 0, 'EUR'),
            ('wc-order-usd', '789-usd', '789-usd', 'completed', 1, 'USD'),
        ],
    )
    await db.commit()

    bookings = await fetch_bookings(db, year=2026)

    assert bookings[0].matching_suggestions == []

    await db.close()


@pytest.mark.asyncio
async def test_fetch_bookings_requires_woocommerce_order_identifier_hit():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        """
        UPDATE bank_transaction
        SET counterparty = 'WooCommerce Payments', purpose = 'Shop Auszahlung ohne Ordernummer', amount = 119.0, direction = 'inflow'
        WHERE id = 'bt-acme-jan'
        """
    )
    await db.executemany(
        """
        INSERT INTO customer_order_snapshot
          (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto, currency)
        VALUES
          (?, 'cust-woo', 'woocommerce', ?, ?, '2026-01-10', 'completed', 1, '[]', 119.0, 'EUR')
        """,
        [
            ('wc-order-123', '123', '123'),
            ('wc-order-124', '124', '124'),
        ],
    )
    await db.commit()

    bookings = await fetch_bookings(db, year=2026)

    assert bookings[0].matching_suggestions == []

    await db.close()


@pytest.mark.asyncio
async def test_fetch_bookings_does_not_treat_generic_order_word_as_identifier():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        """
        UPDATE bank_transaction
        SET counterparty = 'WooCommerce Payments', purpose = 'Order payout', amount = 119.0, direction = 'inflow'
        WHERE id = 'bt-acme-jan'
        """
    )
    await db.executemany(
        """
        INSERT INTO customer_order_snapshot
          (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto, currency)
        VALUES
          (?, 'cust-woo', 'woocommerce', ?, ?, '2026-01-10', 'completed', 1, '[]', 119.0, 'EUR')
        """,
        [
            ('wc_order_123', '123', '123'),
            ('wc_order_124', '124', '124'),
        ],
    )
    await db.commit()

    bookings = await fetch_bookings(db, year=2026)

    assert bookings[0].matching_suggestions == []

    await db.close()


@pytest.mark.asyncio
async def test_fetch_bookings_scores_woocommerce_identifier_before_candidate_limit():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        """
        UPDATE bank_transaction
        SET counterparty = 'WooCommerce Payments', purpose = 'Shop Bestellung 206', amount = 119.0, direction = 'inflow'
        WHERE id = 'bt-acme-jan'
        """
    )
    await db.executemany(
        """
        INSERT INTO customer_order_snapshot
          (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto, currency, updated_at)
        VALUES
          (?, 'cust-woo', 'woocommerce', ?, ?, '2026-01-10', 'completed', 1, '[]', 119.0, 'EUR', ?)
        """,
        [
            ('wc-order-201', '201', '201', '2026-01-16'),
            ('wc-order-202', '202', '202', '2026-01-15'),
            ('wc-order-203', '203', '203', '2026-01-14'),
            ('wc-order-204', '204', '204', '2026-01-13'),
            ('wc-order-205', '205', '205', '2026-01-12'),
            ('wc-order-206', '206', '206', '2026-01-11'),
        ],
    )
    await db.commit()

    bookings = await fetch_bookings(db, year=2026)

    suggestion = bookings[0].matching_suggestions[0]
    assert suggestion.kind == 'order_context'
    assert suggestion.order_id == 'wc-order-206'
    assert suggestion.order_number == '206'

    await db.close()


@pytest.mark.asyncio
async def test_fetch_bookings_uses_short_numeric_woocommerce_order_identifier():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        """
        UPDATE bank_transaction
        SET counterparty = 'WooCommerce Payments', purpose = 'Shop Bestellung 123', amount = 119.0, direction = 'inflow'
        WHERE id = 'bt-acme-jan'
        """
    )
    await db.executemany(
        """
        INSERT INTO customer_order_snapshot
          (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto, currency)
        VALUES
          (?, 'cust-woo', 'woocommerce', ?, ?, '2026-01-10', 'completed', 1, '[]', 119.0, 'EUR')
        """,
        [
            ('wc-order-123', '123', '123'),
            ('wc-order-124', '124', '124'),
        ],
    )
    await db.commit()

    bookings = await fetch_bookings(db, year=2026)

    suggestion = bookings[0].matching_suggestions[0]
    assert suggestion.kind == 'order_context'
    assert suggestion.order_id == 'wc-order-123'
    assert suggestion.order_number == '123'

    await db.close()


@pytest.mark.asyncio
async def test_fetch_bookings_ignores_non_eur_payment_source_suggestions():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        """
        UPDATE bank_transaction
        SET counterparty = 'PayPal Europe', purpose = 'PayPal Auszahlung WooCommerce 123', amount = 96.90, direction = 'inflow'
        WHERE id = 'bt-acme-jan'
        """
    )
    await db.executemany(
        """
        INSERT INTO document_payment_source_item
          (id, source, external_id, occurred_at, gross_amount, fee_amount, net_amount, currency, status, raw_kind, counterparty, description, raw_json)
        VALUES
          (?, 'paypal', ?, '2026-01-10T10:00:00Z', ?, ?, 96.90, ?, 'S', 'T0006', ?, ?, '{}')
        """,
        [
            ('dpsi-paypal-usd', 'pp-usd', 100.0, 3.10, 'USD', 'USD Kunde', 'WooCommerce Bestellung USD'),
            ('dpsi-paypal-eur', 'pp-eur', 100.0, 3.10, 'EUR', 'PayPal Kunde', 'WooCommerce Bestellung EUR'),
        ],
    )
    await db.commit()

    bookings = await fetch_bookings(db, year=2026)

    assert [suggestion.payment_external_id for suggestion in bookings[0].matching_suggestions] == ['pp-eur']

    await db.close()


@pytest.mark.asyncio
async def test_fetch_bookings_respects_direction_for_payment_and_receipt_suggestions():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        """
        UPDATE bank_transaction
        SET counterparty = 'PayPal Europe', purpose = 'PayPal Auszahlung WooCommerce 123', amount = 96.90, direction = 'outflow'
        WHERE id = 'bt-acme-jan'
        """
    )
    await db.execute(
        """
        INSERT INTO document_payment_source_item
          (id, source, external_id, occurred_at, gross_amount, fee_amount, net_amount, currency, status, raw_kind, counterparty, description, raw_json)
        VALUES
          ('dpsi-paypal-outflow-guard', 'paypal', 'pp-outflow-guard', '2026-01-10T10:00:00Z', 100.0, 3.10, 96.90, 'EUR', 'S', 'T0006', 'PayPal Kunde', 'WooCommerce Bestellung 123', '{}')
        """
    )
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, document_type, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES
          ('rec-sales-wrong-side', NULL, 'rechnungsausgang', '/receipts/wrong-side.pdf', 'application/pdf', 'WC-123', '2026-01-10', 96.90, 15.47, 'pending', 'Ausgangsrechnung falsche Richtung')
        """
    )
    await db.commit()

    bookings = await fetch_bookings(db, year=2026)

    assert bookings[0].matching_suggestions == []

    await db.close()


@pytest.mark.asyncio
async def test_bookings_route_exposes_matching_suggestions_from_temp_db():
    db = await _setup_db()
    await _seed_matched_booking(db)
    await db.execute(
        "UPDATE bank_transaction SET counterparty = 'Stripe Payments', purpose = 'Stripe payout', amount = 48.55, direction = 'inflow' WHERE id = 'bt-acme-jan'"
    )
    await db.execute(
        """
        INSERT INTO document_payment_source_item
          (id, source, external_id, occurred_at, gross_amount, fee_amount, net_amount, currency, status, raw_kind, counterparty, description, raw_json)
        VALUES
          ('dpsi-stripe-1', 'stripe', 'txn_1', '2026-01-11', 50.0, 1.45, 48.55, 'EUR', 'available', 'charge', 'Kunde', 'Stripe Checkout Order 50', '{}')
        """
    )
    await db.execute(
        """
        INSERT INTO customer_order_snapshot
          (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto, currency)
        VALUES
          ('wc-order-50', 'cust-woo', 'woocommerce', '50', '50', '2026-01-11', 'completed', 1, '["Digital"]', 50.0, 'EUR')
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.get('/api/bookings?year=2026')
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload[0]['matching_suggestions'][0]['source'] == 'stripe'
    assert payload[0]['matching_suggestions'][0]['payment_gross_amount'] == 50.0
    assert payload[0]['matching_suggestions'][0]['payment_fee_amount'] == 1.45
    assert payload[0]['matching_suggestions'][0]['payment_net_amount'] == 48.55
    assert payload[0]['matching_suggestions'][0]['order_id'] == 'wc-order-50'
    assert payload[0]['matching_suggestions'][0]['order_number'] == '50'
    assert payload[0]['matching_suggestions'][0]['order_total_brutto'] == 50.0
    assert payload[0]['matching_suggestions'][0]['actionable'] is False

    await db.close()


@pytest.mark.asyncio
async def test_fetch_bookings_hides_stale_expense_receipt_on_unmatched_booking():
    db = await _setup_db()
    await _seed_matched_booking(db, receipt_id='rec-existing')
    await db.execute(
        """
        UPDATE bank_transaction
        SET status = 'unmatched'
        WHERE id = 'bt-acme-jan'
        """
    )
    await db.commit()

    bookings = await fetch_bookings(db, year=2026)

    assert len(bookings) == 1
    assert bookings[0].has_expense is False
    assert bookings[0].vendor_name is None
    assert bookings[0].expense_id is None
    assert bookings[0].expense_cost_type is None
    assert bookings[0].expense_amount_netto is None
    assert bookings[0].receipt_id is None
    assert bookings[0].receipt_status is None
    assert bookings[0].receipt_document_type is None
    assert bookings[0].receipt_invoice_number is None
    assert bookings[0].open_receipt_task_id is None
    assert bookings[0].open_receipt_task_note is None

    await db.close()


@pytest.mark.asyncio
async def test_fetch_bookings_exposes_open_receipt_task_for_matched_open_expense():
    db = await _setup_db()
    await _seed_matched_booking(db, receipt_id=None)
    await db.execute(
        """
        INSERT INTO receipt_task
          (id, source, bank_transaction_id, expense_id, vendor_id, status, note)
        VALUES ('rt-acme', 'fyrst_matching', 'bt-acme-jan', 'exp-acme-jan', 'ven-acme', 'open', 'Beleg fehlt')
        """
    )
    await db.commit()

    bookings = await fetch_bookings(db, year=2026)

    assert len(bookings) == 1
    assert bookings[0].receipt_id is None
    assert bookings[0].open_receipt_task_id == 'rt-acme'
    assert bookings[0].open_receipt_task_note == 'Beleg fehlt'

    await db.close()


@pytest.mark.asyncio
async def test_create_receipt_with_matched_booking_links_expense_resolves_task_and_audits():
    db = await _setup_db()
    await _seed_matched_booking(db, receipt_id=None)
    await db.execute(
        """
        INSERT INTO receipt_task
          (id, source, bank_transaction_id, expense_id, vendor_id, status, note)
        VALUES ('rt-acme', 'fyrst_matching', 'bt-acme-jan', 'exp-acme-jan', 'ven-acme', 'open', 'Beleg fehlt')
        """
    )
    await db.commit()

    receipt = await create_receipt(
        db,
        ReceiptCreateInput(
            booking_id='bt-acme-jan',
            document_type='rechnungseingang',
            document_date='2026-01-10',
            gross_amount=14.68,
            vat_amount=2.34,
            notes='Nachgereicht aus Belegzentrale',
        ),
    )

    expense = await (await db.execute(
        'SELECT receipt_id FROM expense WHERE id = ?',
        ('exp-acme-jan',),
    )).fetchone()
    task = await (await db.execute(
        'SELECT status, resolved_receipt_id, closed_at FROM receipt_task WHERE id = ?',
        ('rt-acme',),
    )).fetchone()
    audit_types = [
        row['entity_type']
        for row in await (await db.execute(
            'SELECT entity_type FROM audit_log ORDER BY rowid'
        )).fetchall()
    ]
    bookings = await fetch_bookings(db, year=2026)

    assert receipt.status == 'linked'
    assert receipt.vendor_id == 'ven-acme'
    assert receipt.document_type == 'rechnungseingang'
    assert receipt.booking_link_status == 'linked'
    assert expense['receipt_id'] == receipt.id
    assert task['status'] == 'resolved'
    assert task['resolved_receipt_id'] == receipt.id
    assert task['closed_at'] is not None
    assert audit_types == ['expense', 'receipt', 'receipt_task']
    assert bookings[0].receipt_id == receipt.id
    assert bookings[0].receipt_status == 'linked'
    assert bookings[0].receipt_document_type == 'rechnungseingang'

    await db.close()


@pytest.mark.asyncio
async def test_create_receipt_with_unmatched_booking_creates_pending_without_fake_link():
    db = await _setup_db()
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, direction, status, source_file)
        VALUES ('bt-open', '2026-02-01', 2, 2026, 'Unbekannt', 'Noch offen', 42.0, 'outflow', 'unmatched', 'FYRST_2026-02.csv')
        """
    )
    await db.commit()

    receipt = await create_receipt(
        db,
        ReceiptCreateInput(
            booking_id='bt-open',
            document_date='2026-02-01',
            gross_amount=42.0,
            notes='Nur Bankkontext, noch keine Expense',
        ),
    )
    audits = await (await db.execute('SELECT COUNT(*) AS n FROM audit_log')).fetchone()

    assert receipt.status == 'pending'
    assert receipt.booking_link_status == 'not_linked_no_expense'
    assert audits['n'] == 0

    await db.close()


@pytest.mark.asyncio
async def test_create_receipt_with_existing_expense_receipt_blocks_without_orphan():
    db = await _setup_db()
    await _seed_matched_booking(db, receipt_id='rec-existing')
    before_count = await (await db.execute('SELECT COUNT(*) AS n FROM receipt')).fetchone()

    with pytest.raises(ValueError, match='bereits einen Receipt-Link'):
        await create_receipt(
            db,
            ReceiptCreateInput(
                booking_id='bt-acme-jan',
                document_date='2026-01-10',
                gross_amount=14.68,
            ),
        )

    after_count = await (await db.execute('SELECT COUNT(*) AS n FROM receipt')).fetchone()

    assert after_count['n'] == before_count['n']

    await db.close()


@pytest.mark.asyncio
async def test_create_receipt_rolls_back_insert_when_link_validation_fails():
    db = await _setup_db()
    await _seed_matched_booking(db, receipt_id=None)
    await db.execute(
        "INSERT INTO vendor (id, name, category_id) VALUES ('ven-other', 'Andere GmbH', 'cat-hosting')"
    )
    await db.commit()
    before_count = await (await db.execute('SELECT COUNT(*) AS n FROM receipt')).fetchone()

    with pytest.raises(ValueError, match='anderen Lieferanten'):
        await create_receipt(
            db,
            ReceiptCreateInput(
                booking_id='bt-acme-jan',
                vendor_id='ven-other',
                document_date='2026-01-10',
                gross_amount=14.68,
            ),
        )

    after_count = await (await db.execute('SELECT COUNT(*) AS n FROM receipt')).fetchone()
    expense = await (await db.execute(
        'SELECT receipt_id FROM expense WHERE id = ?',
        ('exp-acme-jan',),
    )).fetchone()

    assert after_count['n'] == before_count['n']
    assert expense['receipt_id'] is None

    await db.close()
