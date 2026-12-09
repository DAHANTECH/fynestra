import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.core.database import get_v2_db
from app.main import app
from app.repositories.credential_repo import (
    DEFAULT_RECEIPT_DATABASE_URL,
    DEFAULT_RECEIPT_UPLOAD_TARGET_URL,
    get_credentials,
    set_credentials,
)
from app.repositories.receipt_repo import split_receipt_note_context
from app.services.receipt_storage import MAX_RECEIPT_UPLOAD_BYTES
from test_receipt_booking_link import _setup_db


@pytest.mark.asyncio
async def test_receipt_upload_defaults_are_persisted_via_integrations_api():
    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            list_response = await client.get('/api/integrations')
            save_response = await client.put(
                '/api/integrations/receipt_upload',
                json={'fields': {'default_document_type': 'rechnungseingang'}},
            )
            saved_credentials = await get_credentials(db, 'receipt_upload')
            invalid_response = await client.put(
                '/api/integrations/receipt_upload',
                json={'fields': {'default_document_type': 'privat'}},
            )
            clear_response = await client.put(
                '/api/integrations/receipt_upload',
                json={'fields': {'default_document_type': ''}},
            )
    finally:
        app.dependency_overrides.clear()

    assert list_response.status_code == 200
    by_service = {item['service']: item for item in list_response.json()}
    receipt_upload = by_service['receipt_upload']
    receipt_fields = {field['key']: field for field in receipt_upload['fields']}
    assert receipt_upload['configured'] is False
    assert receipt_fields['default_document_type']['key'] == 'default_document_type'
    assert receipt_fields['upload_target_folder_url']['value'] is None
    assert receipt_fields['receipt_database_folder_url']['value'] is None
    assert save_response.status_code == 200
    assert saved_credentials == {
        'upload_target_folder_url': DEFAULT_RECEIPT_UPLOAD_TARGET_URL,
        'receipt_database_folder_url': DEFAULT_RECEIPT_DATABASE_URL,
        'default_document_type': 'rechnungseingang',
    }
    assert invalid_response.status_code == 422
    assert 'default_document_type' in invalid_response.json()['detail']
    assert clear_response.status_code == 200
    assert await get_credentials(db, 'receipt_upload') == {
        'upload_target_folder_url': DEFAULT_RECEIPT_UPLOAD_TARGET_URL,
        'receipt_database_folder_url': DEFAULT_RECEIPT_DATABASE_URL,
        'default_document_type': '',
    }

    await db.close()


@pytest.mark.asyncio
async def test_documents_receipt_inbox_upload_uses_configured_local_target_folder(tmp_path: Path):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path / 'data'
    configured_target = settings.db_path.parent / 'configured-receipt-target'
    await set_credentials(db, 'receipt_upload', {'local_upload_folder_path': str(configured_target)})
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/documents/receipt-inbox',
                files=[('files', ('rechnung.pdf', b'%PDF-1.4\nconfigured target\n', 'application/pdf'))],
            )
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert response.status_code == 201
    row = await (await db.execute('SELECT file_path FROM receipt')).fetchone()
    assert row is not None
    file_path = Path(row['file_path'])
    assert file_path.parent == configured_target
    assert file_path.is_file()

    await db.close()


@pytest.mark.asyncio
async def test_documents_receipt_inbox_upload_creates_pending_receipts_and_rejects_invalid_files(tmp_path: Path):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/documents/receipt-inbox',
                data={
                    'relative_paths_json': json.dumps([
                        'Inbox/Januar/rechnung-01.pdf',
                        'Inbox/Screenshots/zahlung.png',
                        'Inbox/notiz.txt',
                    ]),
                },
                files=[
                    ('files', ('rechnung-01.pdf', b'%PDF-1.4\n%receipt\n', 'application/pdf')),
                    ('files', ('zahlung.png', b'\x89PNG\r\n\x1a\nfakepng', 'image/png')),
                    ('files', ('notiz.txt', b'plain text', 'text/plain')),
                ],
            )
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert response.status_code == 201
    payload = response.json()
    assert payload['created_count'] == 2
    assert payload['rejected_count'] == 1
    assert payload['duplicate_count'] == 0
    assert payload['total_count'] == 3
    assert payload['rejected'][0]['original_path'] == 'Inbox/notiz.txt'
    assert payload['rejected'][0]['reason'] == 'Nur PDF, PNG, JPG oder WebP werden akzeptiert'

    rows = await (await db.execute(
        'SELECT id, document_type, file_path, mime_type, file_sha256, status, notes FROM receipt ORDER BY rowid'
    )).fetchall()
    assert len(rows) == 2
    assert [row['status'] for row in rows] == ['pending', 'pending']
    assert [row['document_type'] for row in rows] == [None, None]
    assert rows[0]['mime_type'] == 'application/pdf'
    assert rows[1]['mime_type'] == 'image/png'
    assert len(rows[0]['file_sha256']) == 64
    assert len(rows[1]['file_sha256']) == 64
    assert 'Originalpfad: Inbox/Januar/rechnung-01.pdf' in rows[0]['notes']
    assert 'Originalpfad: Inbox/Screenshots/zahlung.png' in rows[1]['notes']
    assert rows[0]['file_path']
    assert rows[1]['file_path']
    assert Path(rows[0]['file_path']).is_file()
    assert Path(rows[1]['file_path']).is_file()

    await db.close()


@pytest.mark.asyncio
async def test_documents_receipt_inbox_rejects_existing_content_duplicate(tmp_path: Path):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            first = await client.post(
                '/api/documents/receipt-inbox',
                data={'relative_paths_json': json.dumps(['Inbox/Juni/acme.pdf'])},
                files=[('files', ('acme.pdf', b'%PDF-1.4\nsame receipt\n', 'application/pdf'))],
            )
            second = await client.post(
                '/api/documents/receipt-inbox',
                data={'relative_paths_json': json.dumps(['Drive/Juni/acme-copy.pdf'])},
                files=[('files', ('acme-copy.pdf', b'%PDF-1.4\nsame receipt\n', 'application/pdf'))],
            )
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert first.status_code == 201
    assert second.status_code == 201
    payload = second.json()
    assert payload['created_count'] == 0
    assert payload['rejected_count'] == 1
    assert payload['duplicate_count'] == 1
    assert 'Dublettenprüfung' in payload['rejected'][0]['reason']

    row = await (await db.execute('SELECT COUNT(*) AS n FROM receipt')).fetchone()
    assert row['n'] == 1

    events = await (await db.execute(
        """
        SELECT source, created_count, duplicate_count, rejected_count
        FROM document_upload_event
        ORDER BY rowid
        """
    )).fetchall()
    assert [(row['created_count'], row['duplicate_count'], row['rejected_count']) for row in events] == [
        (1, 0, 0),
        (0, 1, 1),
    ]

    await db.close()


@pytest.mark.asyncio
async def test_documents_receipt_inbox_allows_same_plain_filename_with_different_content(tmp_path: Path):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            first = await client.post(
                '/api/documents/receipt-inbox',
                files=[('files', ('invoice.pdf', b'%PDF-1.4\nfirst invoice\n', 'application/pdf'))],
            )
            second = await client.post(
                '/api/documents/receipt-inbox',
                files=[('files', ('invoice.pdf', b'%PDF-1.4\nsecond invoice\n', 'application/pdf'))],
            )
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert first.status_code == 201
    assert first.json()['created_count'] == 1
    assert second.status_code == 201
    assert second.json()['created_count'] == 1
    assert second.json()['duplicate_count'] == 0

    rows = await (await db.execute(
        'SELECT file_sha256, source_external_id FROM receipt ORDER BY rowid'
    )).fetchall()
    assert len(rows) == 2
    assert rows[0]['file_sha256'] != rows[1]['file_sha256']
    assert rows[0]['source_external_id'] is None
    assert rows[1]['source_external_id'] is None

    await db.close()


@pytest.mark.asyncio
async def test_documents_receipt_inbox_rejects_legacy_file_duplicate_without_hash(tmp_path: Path):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path
    legacy_data = b'%PDF-1.4\nlegacy receipt\n'
    legacy_path = tmp_path / 'legacy' / 'beleg-alt.pdf'
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    legacy_path.write_bytes(legacy_data)
    await db.execute(
        """
        INSERT INTO receipt
          (id, file_path, mime_type, status, notes)
        VALUES
          ('rec-legacy', ?, 'application/pdf', 'pending', 'Inbox-Upload aus Belegzentrale. Originalpfad: Legacy/beleg-alt.pdf')
        """,
        (str(legacy_path),),
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/documents/receipt-inbox',
                data={'relative_paths_json': json.dumps(['Neu/beleg-alt.pdf'])},
                files=[('files', ('beleg-alt.pdf', legacy_data, 'application/pdf'))],
            )
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert response.status_code == 201
    payload = response.json()
    assert payload['created_count'] == 0
    assert payload['duplicate_count'] == 1
    assert 'rec-legacy' in payload['rejected'][0]['reason']

    row = await (await db.execute(
        "SELECT file_sha256 FROM receipt WHERE id = 'rec-legacy'"
    )).fetchone()
    assert len(row['file_sha256']) == 64

    await db.close()


@pytest.mark.asyncio
async def test_documents_receipt_inbox_rejects_batch_content_duplicate(tmp_path: Path):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/documents/receipt-inbox',
                data={'relative_paths_json': json.dumps(['A/beleg.pdf', 'B/beleg-kopie.pdf'])},
                files=[
                    ('files', ('beleg.pdf', b'%PDF-1.4\nidentical\n', 'application/pdf')),
                    ('files', ('beleg-kopie.pdf', b'%PDF-1.4\nidentical\n', 'application/pdf')),
                ],
            )
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert response.status_code == 201
    payload = response.json()
    assert payload['created_count'] == 1
    assert payload['rejected_count'] == 1
    assert payload['duplicate_count'] == 1
    assert 'bereits in dieser Auswahl' in payload['rejected'][0]['reason']

    row = await (await db.execute('SELECT COUNT(*) AS n FROM receipt')).fetchone()
    assert row['n'] == 1

    await db.close()


@pytest.mark.asyncio
async def test_documents_upload_status_returns_persisted_receipt_inbox_upload(tmp_path: Path):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            before = await client.get('/api/documents/upload-status')
            upload = await client.post(
                '/api/documents/receipt-inbox',
                data={
                    'document_type': 'rechnungseingang',
                    'relative_paths_json': json.dumps(['Inbox/Juni/canva.pdf']),
                },
                files=[('files', ('canva.pdf', b'%PDF-1.4\ncanva\n', 'application/pdf'))],
            )
            after = await client.get('/api/documents/upload-status')
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert before.status_code == 200
    before_sources = {item['source']: item for item in before.json()['sources']}
    assert before_sources['receipt_inbox']['last_upload_at'] is None

    assert upload.status_code == 201
    assert after.status_code == 200
    sources = {item['source']: item for item in after.json()['sources']}
    receipt_status = sources['receipt_inbox']
    assert receipt_status['last_upload_at'] is not None
    assert receipt_status['document_type'] == 'rechnungseingang'
    assert receipt_status['period_start'] is None
    assert receipt_status['period_end'] is None
    assert receipt_status['scan_path'] is None
    assert receipt_status['created_count'] == 1
    assert receipt_status['duplicate_count'] == 0
    assert receipt_status['rejected_count'] == 0

    await db.close()


@pytest.mark.asyncio
async def test_documents_receipt_inbox_upload_can_presort_document_type(tmp_path: Path):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/documents/receipt-inbox',
                data={
                    'document_type': 'rechnungsausgang',
                    'relative_paths_json': json.dumps(['Ausgang/woo-rechnung.pdf']),
                },
                files=[
                    ('files', ('woo-rechnung.pdf', b'%PDF-1.4\n%receipt\n', 'application/pdf')),
                ],
            )
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert response.status_code == 201
    payload = response.json()
    assert payload['created_count'] == 1
    assert payload['created'][0]['document_type'] == 'rechnungsausgang'

    row = await (await db.execute(
        'SELECT document_type, status FROM receipt ORDER BY rowid DESC LIMIT 1'
    )).fetchone()
    assert row['document_type'] == 'rechnungsausgang'
    assert row['status'] == 'pending'

    await db.close()


@pytest.mark.asyncio
async def test_documents_receipt_inbox_rejects_mismatched_relative_path_count():
    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/documents/receipt-inbox',
                data={'relative_paths_json': json.dumps(['nur-ein-pfad.pdf'])},
                files=[
                    ('files', ('eins.pdf', b'%PDF-1.4\n1', 'application/pdf')),
                    ('files', ('zwei.pdf', b'%PDF-1.4\n2', 'application/pdf')),
                ],
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert 'Anzahl der relativen Pfade' in response.json()['detail']

    await db.close()


@pytest.mark.asyncio
async def test_documents_receipt_inbox_rejects_invalid_document_type(tmp_path: Path):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/documents/receipt-inbox',
                data={
                    'document_type': 'privat',
                    'relative_paths_json': json.dumps(['beleg.pdf']),
                },
                files=[
                    ('files', ('beleg.pdf', b'%PDF-1.4\n%receipt\n', 'application/pdf')),
                ],
            )
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert response.status_code == 422

    await db.close()


@pytest.mark.asyncio
async def test_documents_google_drive_inbox_scan_imports_and_persists_status(tmp_path: Path):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path
    drive_root = tmp_path / 'GoogleDriveInbox'
    (drive_root / 'Juni').mkdir(parents=True)
    (drive_root / 'Juni' / 'canva.pdf').write_bytes(b'%PDF-1.4\ncanva drive\n')
    (drive_root / 'Juni' / 'screen.png').write_bytes(b'\x89PNG\r\n\x1a\nscreen')
    (drive_root / 'Juni' / 'notiz.txt').write_text('kein beleg', encoding='utf-8')

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/documents/google-drive-inbox/scan',
                params={'folder_path': str(drive_root), 'document_type': 'rechnungseingang'},
            )
            status = await client.get('/api/documents/upload-status')
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert response.status_code == 200
    payload = response.json()
    assert payload['created_count'] == 2
    assert payload['duplicate_count'] == 0
    assert payload['rejected_count'] == 1
    assert payload['total_count'] == 3
    assert payload['rejected'][0]['original_path'] == 'Google Drive Inbox/Juni/notiz.txt'
    assert payload['rejected'][0]['reason'] == 'Nur PDF, PNG, JPG oder WebP werden akzeptiert'

    rows = await (await db.execute(
        'SELECT document_type, file_path, mime_type, file_sha256, source_external_id, notes FROM receipt ORDER BY rowid'
    )).fetchall()
    assert len(rows) == 2
    assert [row['document_type'] for row in rows] == ['rechnungseingang', 'rechnungseingang']
    assert all(row['source_external_id'].startswith('google_drive_local:') for row in rows)
    assert all(Path(row['file_path']).is_file() for row in rows)
    note_context, user_notes = split_receipt_note_context(rows[0]['notes'])
    assert note_context is not None
    assert note_context.source == 'google_drive_import'
    assert note_context.original_path == 'Google Drive Inbox/Juni/canva.pdf'
    assert note_context.external_id == rows[0]['source_external_id']
    assert user_notes is None

    sources = {item['source']: item for item in status.json()['sources']}
    drive_status = sources['google_drive_import']
    assert drive_status['last_upload_at'] is not None
    assert drive_status['last_filename'] == 'GoogleDriveInbox'
    assert drive_status['document_type'] == 'rechnungseingang'
    assert drive_status['scan_path'] == str(drive_root)
    assert drive_status['item_count'] == 3
    assert drive_status['created_count'] == 2
    assert drive_status['duplicate_count'] == 0
    assert drive_status['rejected_count'] == 1

    await db.close()


@pytest.mark.asyncio
async def test_documents_google_drive_inbox_scan_uses_configured_local_path(tmp_path: Path):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path
    drive_root = tmp_path / 'ConfiguredDriveInbox'
    drive_root.mkdir()
    (drive_root / 'configured.pdf').write_bytes(b'%PDF-1.4\nconfigured drive receipt\n')
    await set_credentials(db, 'google_drive', {'local_receipt_inbox_path': str(drive_root)})
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/documents/google-drive-inbox/scan')
            status = await client.get('/api/documents/upload-status')
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert response.status_code == 200
    assert response.json()['created_count'] == 1
    sources = {item['source']: item for item in status.json()['sources']}
    assert sources['google_drive_import']['scan_path'] == str(drive_root)

    await db.close()


@pytest.mark.asyncio
async def test_documents_google_drive_inbox_scan_rejects_large_file_before_import(tmp_path: Path):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path
    drive_root = tmp_path / 'DriveInbox'
    drive_root.mkdir()
    large_file = drive_root / 'too-large.pdf'
    with large_file.open('wb') as handle:
        handle.truncate(MAX_RECEIPT_UPLOAD_BYTES + 1)

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/documents/google-drive-inbox/scan', params={'folder_path': str(drive_root)})
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert response.status_code == 200
    payload = response.json()
    assert payload['created_count'] == 0
    assert payload['duplicate_count'] == 0
    assert payload['rejected_count'] == 1
    assert payload['total_count'] == 1
    assert payload['rejected'][0]['reason'] == 'Datei zu gross (max 20 MB)'

    row = await (await db.execute('SELECT COUNT(*) AS n FROM receipt')).fetchone()
    assert row['n'] == 0

    await db.close()


@pytest.mark.asyncio
async def test_documents_google_drive_inbox_scan_is_idempotent(tmp_path: Path):
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path
    drive_root = tmp_path / 'DriveInbox'
    drive_root.mkdir()
    (drive_root / 'acme.pdf').write_bytes(b'%PDF-1.4\nsame drive receipt\n')

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            first = await client.post('/api/documents/google-drive-inbox/scan', params={'folder_path': str(drive_root)})
            second = await client.post('/api/documents/google-drive-inbox/scan', params={'folder_path': str(drive_root)})
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert first.status_code == 200
    assert first.json()['created_count'] == 1
    assert second.status_code == 200
    payload = second.json()
    assert payload['created_count'] == 0
    assert payload['duplicate_count'] == 1
    assert payload['rejected_count'] == 1
    assert 'Dublettenprüfung' in payload['rejected'][0]['reason']

    row = await (await db.execute('SELECT COUNT(*) AS n FROM receipt')).fetchone()
    assert row['n'] == 1
    event = await (await db.execute(
        """
        SELECT source, scan_path, item_count, created_count, duplicate_count, rejected_count
        FROM document_upload_event
        ORDER BY rowid DESC
        LIMIT 1
        """
    )).fetchone()
    assert event['source'] == 'google_drive_import'
    assert event['scan_path'] == str(drive_root)
    assert event['item_count'] == 1
    assert event['created_count'] == 0
    assert event['duplicate_count'] == 1
    assert event['rejected_count'] == 1

    sync_event = await (await db.execute(
        """
        SELECT source, action, status, item_count, imported_count, duplicate_count, error_count
        FROM document_source_sync_event
        ORDER BY rowid DESC
        LIMIT 1
        """
    )).fetchone()
    assert sync_event['source'] == 'google_drive'
    assert sync_event['action'] == 'scan_drive_inbox'
    assert sync_event['status'] == 'noop'
    assert sync_event['item_count'] == 1
    assert sync_event['imported_count'] == 0
    assert sync_event['duplicate_count'] == 1
    assert sync_event['error_count'] == 0

    await db.close()


@pytest.mark.asyncio
async def test_documents_receipt_inbox_upload_records_dedup_index_local_receipt_import(tmp_path: Path):
    # F3: ein lokal importierter Beleg wird im dedup_index registriert (dedup_source
    # 'local_receipt_import'), damit ein spaeterer Gmail-Import ihn per SHA als Dublette erkennt.
    db = await _setup_db()
    original_data_dir = settings.fynestra_data_dir
    settings.fynestra_data_dir = tmp_path

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/documents/receipt-inbox',
                data={'relative_paths_json': json.dumps(['Inbox/Juni/acme.pdf'])},
                files=[('files', ('acme.pdf', b'%PDF-1.4\nF3 receipt bytes\n', 'application/pdf'))],
            )
    finally:
        app.dependency_overrides.clear()
        settings.fynestra_data_dir = original_data_dir

    assert response.status_code == 201
    assert response.json()['created_count'] == 1

    receipt_sha = (await (await db.execute('SELECT file_sha256 FROM receipt')).fetchone())[0]
    rows = await (await db.execute(
        'SELECT source_sha256, dedup_source, source_ref FROM dedup_index')).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == receipt_sha
    assert rows[0][1] == 'local_receipt_import'
    # source_ref zeigt auf die receipt-id (Provenance)
    receipt_id = (await (await db.execute('SELECT id FROM receipt')).fetchone())[0]
    assert rows[0][2] == receipt_id

    # find_duplicate erkennt den Beleg jetzt per SHA (das schliesst den Gap).
    from app.repositories import dedup_index_repo
    kind, _ = await dedup_index_repo.find_duplicate(db, source_sha256=receipt_sha, semantic_key=None)
    assert kind == 'sha'

    await db.close()
