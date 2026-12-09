from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_v2_db
from app.main import app
from test_receipt_booking_link import _setup_db


@pytest.mark.asyncio
async def test_receipts_route_exposes_upload_and_booking_context(tmp_path: Path):
    db = await _setup_db()
    receipt_path = tmp_path / 'receipt-inbox' / 'acme.pdf'
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_bytes(b'%PDF-1.4\nreceipt')

    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, document_type, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES
          (?, 'ven-acme', 'rechnungseingang', ?, 'application/pdf', 'ACME-2026-01', '2026-01-10', 14.68, 2.34, 'linked', ?)
        """,
        (
            'rec-inbox',
            str(receipt_path),
            'Inbox-Upload aus Belegzentrale. Originalpfad: Inbox/Januar/acme.pdf',
        ),
    )
    await db.execute(
        """
        INSERT INTO expense
          (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year, receipt_id, notes)
        VALUES ('exp-acme-jan', 'ven-acme', 'cat-hosting', 12.34, 0.19, '2026-01-10', 1, 2026, 'rec-inbox', 'Hosting Januar')
        """
    )
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, vendor_id, expense_id, status, source_file)
        VALUES ('bt-acme-jan', '2026-01-10', 1, 2026, 'ACME GmbH', 'Hosting Januar', -14.68, 'ven-acme', 'exp-acme-jan', 'matched', 'FYRST_2026-01.csv')
        """
    )
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, vendor_id, expense_id, status, source_file)
        VALUES ('bt-acme-stale', '2026-01-11', 1, 2026, 'ACME GmbH', 'Stale Duplicate', -14.68, 'ven-acme', 'exp-acme-jan', 'ignored', 'FYRST_2026-01.csv')
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.get('/api/receipts?status=linked&year=2026')
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 1
    assert payload[0]['vendor_name'] == 'ACME GmbH'
    assert payload[0]['document_type'] == 'rechnungseingang'
    assert payload[0]['mime_type'] == 'application/pdf'
    assert payload[0]['notes'] is None
    assert payload[0]['upload_context'] == {
        'source': 'receipt_inbox',
        'original_path': 'Inbox/Januar/acme.pdf',
        'review_receipt_id': None,
    }
    assert payload[0]['booking_context'] == {
        'booking_id': 'bt-acme-jan',
        'expense_id': 'exp-acme-jan',
        'booking_date': '2026-01-10',
        'counterparty': 'ACME GmbH',
        'purpose': 'Hosting Januar',
        'amount': -14.68,
        'status': 'matched',
    }

    await db.close()


@pytest.mark.asyncio
async def test_receipt_patch_updates_metadata_renames_file_and_audits(tmp_path: Path):
    db = await _setup_db()
    receipt_path = tmp_path / 'receipt-inbox' / 'upload-raw.pdf'
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_bytes(b'%PDF-1.4\nreceipt')

    await db.execute(
        """
        INSERT INTO receipt
          (id, file_path, mime_type, status, notes)
        VALUES (?, ?, 'application/pdf', 'pending', 'Inbox-Upload aus Belegzentrale. Originalpfad: Inbox/upload-raw.pdf')
        """,
        ('rec-pending', str(receipt_path)),
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.patch(
                '/api/receipts/rec-pending',
                json={
                    'vendor_id': 'ven-acme',
                    'document_type': 'rechnungseingang',
                    'document_date': '2026-01-15',
                    'invoice_number': 'RE-15',
                    'gross_amount': 119.0,
                    'vat_amount': 19.0,
                    'notes': 'User-Review-Kommentar',
                    'status': 'verified',
                    'rename_filename': '2026-01-15_eingang_acme_119-00.pdf',
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    renamed_path = Path(payload['file_path'])
    assert payload['status'] == 'verified'
    assert payload['vendor_id'] == 'ven-acme'
    assert payload['document_type'] == 'rechnungseingang'
    assert payload['vendor_name'] == 'ACME GmbH'
    assert payload['invoice_number'] == 'RE-15'
    assert payload['gross_amount'] == 119.0
    assert payload['vat_amount'] == 19.0
    assert payload['notes'] == 'User-Review-Kommentar'
    assert payload['upload_context'] == {
        'source': 'receipt_inbox',
        'original_path': 'Inbox/upload-raw.pdf',
        'review_receipt_id': None,
    }
    assert renamed_path.name == '2026-01-15_eingang_acme_119-00.pdf'
    assert renamed_path.is_file()
    assert not receipt_path.exists()

    row = await (await db.execute(
        'SELECT vendor_id, document_type, file_path, status, document_date, invoice_number, gross_amount, vat_amount, notes FROM receipt WHERE id = ?',
        ('rec-pending',),
    )).fetchone()
    audit = await (await db.execute(
        "SELECT action, entity_type, reason FROM audit_log WHERE entity_id = 'rec-pending' ORDER BY rowid DESC LIMIT 1"
    )).fetchone()

    assert row['vendor_id'] == 'ven-acme'
    assert row['document_type'] == 'rechnungseingang'
    assert row['file_path'] == str(renamed_path)
    assert row['status'] == 'verified'
    assert row['document_date'] == '2026-01-15'
    assert row['invoice_number'] == 'RE-15'
    assert row['gross_amount'] == 119.0
    assert row['vat_amount'] == 19.0
    assert row['notes'] == 'Inbox-Upload aus Belegzentrale. Originalpfad: Inbox/upload-raw.pdf\n\nUser-Review-Kommentar'
    assert audit['action'] == 'update'
    assert audit['entity_type'] == 'receipt'
    assert 'Beleg-Review-Queue' in audit['reason']

    await db.close()


@pytest.mark.asyncio
async def test_receipt_link_booking_route_links_existing_pending_receipt_to_open_expense(tmp_path: Path):
    db = await _setup_db()
    receipt_path = tmp_path / 'receipt-inbox' / 'candidate.pdf'
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_bytes(b'%PDF-1.4\ncandidate')

    await db.execute(
        """
        INSERT INTO receipt
          (id, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES (?, ?, 'application/pdf', 'RE-ASSIGN', '2026-01-10', 14.68, 2.34, 'pending', ?)
        """,
        (
            'rec-candidate',
            str(receipt_path),
            'Quellenimport aus Belegsuche.\nQuelle: google_drive_import\nOriginalpfad: Google Drive/Acme.pdf\nReview-Receipt: rec-origin',
        ),
    )
    await db.execute(
        """
        INSERT INTO expense
          (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year, receipt_id, notes)
        VALUES ('exp-acme-open', 'ven-acme', 'cat-hosting', 12.34, 0.19, '2026-01-10', 1, 2026, NULL, 'Hosting Januar')
        """
    )
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, vendor_id, expense_id, status, source_file)
        VALUES ('bt-acme-open', '2026-01-10', 1, 2026, 'ACME GmbH', 'Hosting Januar', -14.68, 'ven-acme', 'exp-acme-open', 'matched', 'FYRST_2026-01.csv')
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
                '/api/receipts/rec-candidate/link-booking',
                json={'booking_id': 'bt-acme-open'},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload['receipt']['status'] == 'linked'
    assert payload['receipt']['vendor_id'] == 'ven-acme'
    assert payload['receipt']['upload_context'] == {
        'source': 'google_drive_import',
        'original_path': 'Google Drive/Acme.pdf',
        'review_receipt_id': 'rec-origin',
    }
    assert payload['receipt']['booking_context']['booking_id'] == 'bt-acme-open'

    expense = await (await db.execute(
        'SELECT receipt_id FROM expense WHERE id = ?',
        ('exp-acme-open',),
    )).fetchone()
    assert expense['receipt_id'] == 'rec-candidate'

    await db.close()
