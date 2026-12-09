from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.routes import receipts as receipts_route
from app.core.config import settings
from app.core.database import get_v2_db
from app.main import app
from app.repositories.receipt_repo import split_receipt_note_context
from app.services.receipt_source_search import (
    ReceiptSourceImportPayload,
    ReceiptSourceSearchContext,
    ReceiptSourceSearchHit,
    ReceiptSourceSearchResult,
    build_search_terms,
)
from test_receipt_booking_link import _setup_db


def test_build_search_terms_prefers_real_receipt_context_without_duplicates():
    context = ReceiptSourceSearchContext(
        receipt_id='rec-1',
        vendor_name='Canva Pty Ltd',
        invoice_number='RE-2026-15',
        gross_amount=119.0,
        original_path='Inbox/Juni/Canva Rechnung.pdf',
        file_path='/tmp/receipt-inbox/Canva Rechnung.pdf',
    )

    terms = build_search_terms(context)

    assert [term.label for term in terms] == ['Rechnungsnummer', 'Lieferant', 'Dateiname', 'Betrag']
    assert [term.value for term in terms] == ['RE-2026-15', 'Canva Pty Ltd', 'Canva Rechnung', '119,00']


@pytest.mark.asyncio
async def test_receipt_source_search_route_returns_real_search_result_shape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()
    receipt_path = tmp_path / 'receipt-inbox' / 'canva.pdf'
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_bytes(b'%PDF-1.4\nreceipt')

    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES
          (?, 'ven-acme', ?, 'application/pdf', 'RE-2026-15', '2026-06-17', 119.0, 19.0, 'pending', ?)
        """,
        (
            'rec-source',
            str(receipt_path),
            'Inbox-Upload aus Belegzentrale. Originalpfad: Inbox/Juni/Canva Rechnung.pdf',
        ),
    )
    await db.execute(
        """
        INSERT INTO expense
          (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year, receipt_id, notes)
        VALUES ('exp-canva-1', 'ven-acme', 'cat-hosting', 100.0, 0.19, '2026-06-17', 6, 2026, 'rec-source', 'Canva Pro')
        """
    )
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, vendor_id, expense_id, status, source_file)
        VALUES ('bt-canva-1', '2026-06-17', 6, 2026, 'Canva Pty Ltd', 'Canva Pro', -119.0, 'ven-acme', 'exp-canva-1', 'matched', 'FYRST_2026-06.csv')
        """
    )
    await db.commit()

    captured: dict[str, object] = {}

    async def fake_get_credentials(_db, service: str):
        captured['credentials_service'] = service
        return {'email': 'max@example.com', 'app_password': 'test-app-password'}

    async def fake_search(service: str, credentials: dict, context: ReceiptSourceSearchContext):
        captured['service'] = service
        captured['credentials'] = credentials
        captured['context'] = context
        return ReceiptSourceSearchResult(
            service='gmail',
            scope_label='Trefferkandidaten aus Gmail',
            scope_terms=['Rechnungsnummer: RE-2026-15', 'Lieferant: ACME GmbH'],
            warning='Nur Test',
            hits=[
                ReceiptSourceSearchHit(
                    id='mail-1',
                    title='Rechnung RE-2026-15',
                    subtitle='billing@absender02.example.com',
                    matched_on='Rechnungsnummer',
                    occurred_at='2026-06-17',
                    open_url='https://mail.google.com/mail/u/0/#search/RE-2026-15',
                    mime_type=None,
                    import_supported=False,
                    import_reason='Nur Test',
                ),
            ],
        )

    monkeypatch.setattr(receipts_route, 'get_credentials', fake_get_credentials)
    monkeypatch.setattr(receipts_route, 'search_receipt_source', fake_search)

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.get('/api/receipts/rec-source/source-search?service=gmail')
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload['service'] == 'gmail'
    assert payload['hits'][0]['title'] == 'Rechnung RE-2026-15'
    assert captured['credentials_service'] == 'gmail'
    assert captured['service'] == 'gmail'
    assert captured['credentials'] == {'email': 'max@example.com', 'app_password': 'test-app-password'}
    context = captured['context']
    assert isinstance(context, ReceiptSourceSearchContext)
    assert context.invoice_number == 'RE-2026-15'
    assert context.original_path == 'Inbox/Juni/Canva Rechnung.pdf'
    assert context.booking_counterparty == 'Canva Pty Ltd'
    assert context.gross_amount == 119.0

    await db.close()


@pytest.mark.asyncio
async def test_receipt_source_import_route_creates_new_pending_drive_candidate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path
    receipt_path = tmp_path / 'receipt-inbox' / 'existing.pdf'
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_bytes(b'%PDF-1.4\nexisting')

    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES
          ('rec-current', 'ven-acme', ?, 'application/pdf', 'RE-ALT-1', '2026-06-17', 119.0, 19.0, 'pending', ?)
        """,
        (str(receipt_path), 'Inbox-Upload aus Belegzentrale. Originalpfad: Inbox/Juni/existing.pdf'),
    )
    await db.commit()

    async def fake_get_credentials(_db, service: str):
        assert service == 'google_drive'
        return {
            'client_id': 'demo-client.apps.googleusercontent.com',
            'client_secret': 'demo-secret',
            'refresh_token': 'demo-refresh-token',
        }

    async def fake_import_google_drive_hit(_credentials: dict, hit_id: str):
        assert hit_id == 'drive-file-1'
        return ReceiptSourceImportPayload(
            service='google_drive',
            hit_id='drive-file-1',
            filename='Canva Rechnung.pdf',
            original_path='Google Drive/Canva Rechnung.pdf',
            mime_type='application/pdf',
            data=b'%PDF-1.4\nimported',
        )

    monkeypatch.setattr(receipts_route, 'get_credentials', fake_get_credentials)
    monkeypatch.setattr(receipts_route, 'import_google_drive_hit', fake_import_google_drive_hit)

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/receipts/rec-current/source-import',
                json={'service': 'google_drive', 'hit_id': 'drive-file-1'},
            )
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert response.status_code == 200
    payload = response.json()
    assert payload['imported_receipt']['status'] == 'pending'
    assert payload['imported_receipt']['upload_context'] == {
        'source': 'google_drive_import',
        'original_path': 'Google Drive/Canva Rechnung.pdf',
        'review_receipt_id': 'rec-current',
    }
    assert 'neuer pending Belegkandidat' in payload['note']

    rows = await (await db.execute(
        'SELECT id, file_path, mime_type, file_sha256, source_external_id, status, notes FROM receipt ORDER BY rowid'
    )).fetchall()
    assert len(rows) == 2
    imported = rows[1]
    assert imported['id'] == payload['imported_receipt']['id']
    assert imported['mime_type'] == 'application/pdf'
    assert len(imported['file_sha256']) == 64
    assert imported['source_external_id'] == 'google_drive:drive-file-1'
    assert imported['status'] == 'pending'
    assert Path(imported['file_path']).is_file()

    note_context, user_notes = split_receipt_note_context(imported['notes'])
    assert note_context is not None
    assert note_context.source == 'google_drive_import'
    assert note_context.original_path == 'Google Drive/Canva Rechnung.pdf'
    assert note_context.external_id == 'google_drive:drive-file-1'
    assert note_context.review_receipt_id == 'rec-current'
    assert user_notes is None

    event = await (await db.execute(
        """
        SELECT source, filename, file_sha256, item_count, created_count, duplicate_count, rejected_count
        FROM document_upload_event
        ORDER BY rowid DESC
        LIMIT 1
        """
    )).fetchone()
    assert event['source'] == 'google_drive_import'
    assert event['filename'] == 'Canva Rechnung.pdf'
    assert event['file_sha256'] == imported['file_sha256']
    assert event['item_count'] == 1
    assert event['created_count'] == 1
    assert event['duplicate_count'] == 0
    assert event['rejected_count'] == 0

    await db.close()


@pytest.mark.asyncio
async def test_receipt_source_import_rejects_drive_content_duplicate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path
    receipt_path = tmp_path / 'receipt-inbox' / 'existing.pdf'
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    duplicate_data = b'%PDF-1.4\nimported duplicate'
    receipt_path.write_bytes(duplicate_data)

    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, file_path, mime_type, file_sha256, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES
          ('rec-current', 'ven-acme', ?, 'application/pdf', NULL, 'RE-ALT-1', '2026-06-17', 119.0, 19.0, 'pending', ?)
        """,
        (str(receipt_path), 'Inbox-Upload aus Belegzentrale. Originalpfad: Inbox/Juni/existing.pdf'),
    )
    from app.services.receipt_storage import receipt_content_sha256
    await db.execute(
        """
        INSERT INTO receipt
          (id, file_path, mime_type, file_sha256, status, notes)
        VALUES
          ('rec-duplicate', ?, 'application/pdf', ?, 'pending', 'Inbox-Upload aus Belegzentrale. Originalpfad: Inbox/Juni/imported.pdf')
        """,
        (str(receipt_path), receipt_content_sha256(duplicate_data)),
    )
    await db.commit()

    async def fake_get_credentials(_db, service: str):
        assert service == 'google_drive'
        return {
            'client_id': 'demo-client.apps.googleusercontent.com',
            'client_secret': 'demo-secret',
            'refresh_token': 'demo-refresh-token',
        }

    async def fake_import_google_drive_hit(_credentials: dict, hit_id: str):
        assert hit_id == 'drive-file-2'
        return ReceiptSourceImportPayload(
            service='google_drive',
            hit_id='drive-file-2',
            filename='Canva Kopie.pdf',
            original_path='Google Drive/Canva Kopie.pdf',
            mime_type='application/pdf',
            data=duplicate_data,
        )

    monkeypatch.setattr(receipts_route, 'get_credentials', fake_get_credentials)
    monkeypatch.setattr(receipts_route, 'import_google_drive_hit', fake_import_google_drive_hit)

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/receipts/rec-current/source-import',
                json={'service': 'google_drive', 'hit_id': 'drive-file-2'},
            )
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert response.status_code == 422
    assert 'bereits als Beleg vorhanden' in response.json()['detail']

    row = await (await db.execute('SELECT COUNT(*) AS n FROM receipt')).fetchone()
    assert row['n'] == 2
    event_count = await (await db.execute('SELECT COUNT(*) AS n FROM document_upload_event')).fetchone()
    assert event_count['n'] == 0

    await db.close()
