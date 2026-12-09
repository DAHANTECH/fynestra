import pytest

from app.api.routes.documents import (
    DocumentFyrstImportDraftCommitRequest,
    commit_document_fyrst_csv_draft,
    create_document_fyrst_csv_draft,
    get_document_upload_status,
)
from app.services import fyrst_csv_archive as arch
from app.services.google_drive_upload import GoogleDriveFileResult
from test_tax_package_fyrst_csv_draft import _setup_db, _upload


@pytest.mark.asyncio
async def test_document_fyrst_csv_draft_archives_uploaded_csv_to_drive(monkeypatch):
    """Die real von der Cockpit-UI genutzte Route legt die CSV per Drive-API ab und
    liefert die Ablage-Referenz in der Response (text/csv-MIME, nicht PDF)."""
    db = await _setup_db()

    async def fake_creds(_db, service):
        if service == 'fyrst_csv':
            return {'drive_folder_url': 'https://drive.google.com/drive/folders/FOLDER'}
        if service == 'google_drive':
            return {'refresh_token': 'r'}
        return None

    mime_seen: list[str] = []

    async def fake_upload(credentials, *, folder_ref, filename, data, mime_type='application/pdf'):
        mime_seen.append(mime_type)
        return GoogleDriveFileResult(file_id='fid', file_name=filename,
                                     file_url='https://drive.google.com/file/d/fid/view', created=True)

    monkeypatch.setattr(arch, 'get_credentials', fake_creds)
    monkeypatch.setattr(arch, 'upload_file_to_folder', fake_upload)

    csv = """Export
Buchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben
10.01.2026;ACME GmbH;Hosting Januar;12,34;
"""
    draft = await create_document_fyrst_csv_draft(
        year=2026, file=_upload('FYRST_Kontoauszug_2026-01.csv', csv), v2_db=db,
    )

    assert draft.storage is not None
    assert draft.storage.storage_target == 'drive'
    assert draft.storage.storage_status == 'archived'
    assert draft.storage.drive_file_url == 'https://drive.google.com/file/d/fid/view'
    assert mime_seen == ['text/csv']
    # Referenz ist am Entwurf persistiert.
    row = await (await db.execute(
        'SELECT storage_target, drive_file_id FROM tax_package_import_draft WHERE id = ?',
        (draft.draft.id,))).fetchone()
    assert row['storage_target'] == 'drive'
    assert row['drive_file_id'] == 'fid'
    await db.close()


@pytest.mark.asyncio
async def test_document_fyrst_csv_draft_and_commit_write_only_bank_transactions():
    db = await _setup_db()
    csv = """Export
Buchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben
10.01.2026;ACME GmbH;Hosting Januar;12,34;
11.01.2026;Kunde Beispiel;Rechnung 1001;;100,00
"""

    draft = await create_document_fyrst_csv_draft(
        year=2026,
        file=_upload('FYRST_Kontoauszug_2026-01.csv', csv),
        v2_db=db,
    )
    await db.commit()
    bank_before = await (await db.execute('SELECT COUNT(*) AS n FROM bank_transaction')).fetchone()
    expense_before = await (await db.execute('SELECT COUNT(*) AS n FROM expense')).fetchone()

    assert draft.draft.importable_count == 2
    assert draft.draft.covered_months == [1]
    assert draft.note.startswith('Kontoauszug-Entwurf gespeichert')
    assert bank_before['n'] == 0
    assert expense_before['n'] == 0
    status = await get_document_upload_status(v2_db=db)
    fyrst_status = {item.source: item for item in status.sources}['fyrst_csv']
    assert fyrst_status.last_upload_at is not None
    assert fyrst_status.last_filename == 'FYRST_Kontoauszug_2026-01.csv'
    assert fyrst_status.period_start == '2026-01-01'
    assert fyrst_status.period_end == '2026-01-31'
    assert fyrst_status.item_count == 2
    assert fyrst_status.duplicate_count == 0

    result = await commit_document_fyrst_csv_draft(
        draft_id=draft.draft.id,
        body=DocumentFyrstImportDraftCommitRequest(confirmed=True),
        v2_db=db,
    )
    bank_after = await (await db.execute('SELECT COUNT(*) AS n FROM bank_transaction')).fetchone()
    expense_after = await (await db.execute('SELECT COUNT(*) AS n FROM expense')).fetchone()

    assert result.inserted_count == 2
    assert 'Belegzentrale' in result.note
    assert bank_after['n'] == 2
    assert expense_after['n'] == 0

    await db.close()


@pytest.mark.asyncio
async def test_document_fyrst_csv_upload_status_derives_period_without_query_year():
    db = await _setup_db()
    csv = """Export
Buchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben
10.01.2026;ACME GmbH;Hosting Januar;12,34;
11.01.2026;Kunde Beispiel;Rechnung 1001;;100,00
"""

    await create_document_fyrst_csv_draft(
        year=None,
        file=_upload('FYRST_Kontoauszug_2026-01.csv', csv),
        v2_db=db,
    )
    await db.commit()

    status = await get_document_upload_status(v2_db=db)
    fyrst_status = {item.source: item for item in status.sources}['fyrst_csv']
    assert fyrst_status.period_start == '2026-01-10'
    assert fyrst_status.period_end == '2026-01-11'

    await db.close()
