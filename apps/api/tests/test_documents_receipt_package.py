import io
from pathlib import Path
import tempfile
import zipfile

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_v2_db
from app.main import app
from test_receipt_booking_link import _setup_db


@pytest.mark.asyncio
async def test_documents_receipt_package_exports_local_files_and_manifest():
    db = await _setup_db()
    with tempfile.TemporaryDirectory() as tmpdir:
        receipt_path = Path(tmpdir) / 'receipt-acme.pdf'
        receipt_path.write_bytes(b'%PDF-1.4\n%test receipt\n')

        await db.execute(
            """
            INSERT INTO receipt
              (id, vendor_id, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
            VALUES
              ('rec-local', 'ven-acme', ?, 'application/pdf', 'ACME-2026-01', '2026-01-10', 14.68, 2.34, 'linked', 'Exportierbar'),
              ('rec-missing', 'ven-acme', '/definitely/missing.pdf', 'application/pdf', 'ACME-2026-02', '2026-02-10', 9.99, 1.60, 'linked', 'Datei fehlt')
            """,
            (str(receipt_path),),
        )
        await db.execute(
            """
            INSERT INTO expense
              (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year, receipt_id, notes)
            VALUES
              ('exp-local', 'ven-acme', 'cat-hosting', 12.34, 0.19, '2026-01-10', 1, 2026, 'rec-local', 'Hosting Januar'),
              ('exp-missing', 'ven-acme', 'cat-hosting', 8.39, 0.19, '2026-02-10', 2, 2026, 'rec-missing', 'Hosting Februar')
            """
        )
        await db.execute(
            """
            INSERT INTO bank_transaction
              (id, date, month, year, counterparty, purpose, amount, vendor_id, expense_id, status, source_file)
            VALUES
              ('bt-local', '2026-01-10', 1, 2026, '=ACME GmbH', 'Hosting Januar', 14.68, 'ven-acme', 'exp-local', 'matched', 'FYRST_2026-01.csv'),
              ('bt-missing-file', '2026-02-10', 2, 2026, 'ACME GmbH', 'Hosting Februar', 9.99, 'ven-acme', 'exp-missing', 'matched', 'FYRST_2026-02.csv'),
              ('bt-open', '2026-03-10', 3, 2026, 'Unbekannt', 'Noch offen', 42.00, NULL, NULL, 'unmatched', 'FYRST_2026-03.csv')
            """
        )
        await db.commit()

        async def override_v2_db():
            yield db

        app.dependency_overrides[get_v2_db] = override_v2_db
        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url='http://test') as client:
                response = await client.post('/api/documents/receipt-package', json={
                    'booking_ids': ['bt-local', 'bt-missing-file', 'bt-open'],
                    'year': 2026,
                    'scope': 'selected',
                    'scope_context': 'default',
                })
        finally:
            app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers['content-type'] == 'application/zip'
    assert response.headers['x-fynestra-exported-receipts'] == '1'
    assert response.headers['x-fynestra-missing-receipts'] == '1'
    assert response.headers['x-fynestra-unresolved-receipts'] == '1'

    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = set(archive.namelist())

    assert 'README.txt' in names
    assert 'manifest.csv' in names
    exported = [name for name in names if name.startswith('belege/')]
    assert len(exported) == 1
    assert exported[0].endswith('.pdf')
    assert archive.read(exported[0]).startswith(b'%PDF-1.4')

    manifest = archive.read('manifest.csv').decode('utf-8')
    assert manifest.startswith('\ufeff')
    assert 'Belegstatus' in manifest
    assert 'Exportdatei' in manifest
    assert 'Receipt-Dateipfad' in manifest
    assert 'Beleg verknüpft und exportiert' in manifest
    assert 'Beleg verknüpft, Datei nicht exportiert' in manifest
    assert 'Noch nicht zugeordnet' in manifest
    assert 'exported_local_file' in manifest
    assert 'file_not_found' in manifest
    assert 'missing_receipt_link' in manifest
    assert 'bt-local' in manifest
    assert 'bt-missing-file' in manifest
    assert 'bt-open' in manifest
    assert "'=ACME GmbH" in manifest

    readme = archive.read('README.txt').decode('utf-8')
    assert 'Umfang: 3 ausgewählte Kontobewegungen' in readme
    assert 'Exportierte Belege: 1' in readme
    assert 'Fehlende Receipt-Dateien: 1' in readme
    assert 'Nicht auflösbare Pfade oder Web-Links: 1' in readme
    assert 'manifest.csv zeigt getrennt' in readme

    await db.close()


@pytest.mark.asyncio
async def test_documents_receipt_package_rejects_empty_selection():
    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/documents/receipt-package', json={
                'booking_ids': [],
                'year': 2026,
                'scope': 'filtered',
                'scope_context': 'default',
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert 'mindestens eine Kontobewegung' in response.json()['detail']

    await db.close()


@pytest.mark.asyncio
async def test_documents_receipt_package_rejects_stale_selection():
    db = await _setup_db()
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, vendor_id, expense_id, status, source_file)
        VALUES
          ('bt-only', '2026-04-10', 4, 2026, 'ACME GmbH', 'Abo April', 19.99, NULL, NULL, 'unmatched', 'FYRST_2026-04.csv')
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/documents/receipt-package', json={
                'booking_ids': ['bt-only', 'bt-missing'],
                'year': 2026,
                'scope': 'selected',
                'scope_context': 'default',
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert 'nicht mehr aktuell' in response.json()['detail']

    await db.close()


@pytest.mark.asyncio
async def test_documents_receipt_package_rejects_year_mismatch():
    db = await _setup_db()
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, vendor_id, expense_id, status, source_file)
        VALUES
          ('bt-2025', '2025-12-20', 12, 2025, 'Legacy GmbH', 'Altjahr', 11.00, NULL, NULL, 'unmatched', 'FYRST_2025-12.csv')
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/documents/receipt-package', json={
                'booking_ids': ['bt-2025'],
                'year': 2026,
                'scope': 'year',
                'scope_context': 'default',
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert 'außerhalb des gewählten Jahres' in response.json()['detail']

    await db.close()


@pytest.mark.asyncio
async def test_documents_receipt_package_uses_import_focus_scope_label():
    db = await _setup_db()
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, vendor_id, expense_id, status, source_file)
        VALUES
          ('bt-import-1', '2026-05-10', 5, 2026, 'Acme Import', 'Neue Buchung 1', 15.00, NULL, NULL, 'unmatched', 'FYRST_2026-05.csv'),
          ('bt-import-2', '2026-05-11', 5, 2026, 'Acme Import', 'Neue Buchung 2', 25.00, NULL, NULL, 'unmatched', 'FYRST_2026-05.csv')
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/documents/receipt-package', json={
                'booking_ids': ['bt-import-1', 'bt-import-2'],
                'year': 2026,
                'scope': 'filtered',
                'scope_context': 'import_focus',
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    readme = archive.read('README.txt').decode('utf-8')
    assert 'Umfang: 2 neu importierte Kontobewegungen' in readme

    await db.close()
