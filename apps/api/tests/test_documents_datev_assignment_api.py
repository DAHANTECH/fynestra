from pathlib import Path
import json

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from app.api.routes import documents
from app.core.database import get_v2_db
from app.main import app

_MIGRATION = Path(__file__).resolve().parents[1] / 'migrations' / '083_document_datev_assignment.sql'
_SUGGESTED_STATUS_MIGRATION = Path(__file__).resolve().parents[1] / 'migrations' / '085_document_datev_assignment_suggested_status.sql'
_FEEDBACK_INTEGRITY_MIGRATION = Path(__file__).resolve().parents[1] / 'migrations' / '086_document_datev_assignment_feedback_integrity.sql'


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.execute('PRAGMA foreign_keys = ON')
    await db.execute('CREATE TABLE company_profile (company_name TEXT, inhaber TEXT)')
    await db.executescript(_MIGRATION.read_text(encoding='utf-8'))
    await db.executescript(_SUGGESTED_STATUS_MIGRATION.read_text(encoding='utf-8'))
    await db.executescript(_FEEDBACK_INTEGRITY_MIGRATION.read_text(encoding='utf-8'))
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_documents_datev_assignment_import_run_roundtrip():
    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            create_response = await client.post(
                '/api/documents/datev-assignment/import-runs',
                json={
                    'title': 'DATEV Juni 2026',
                    'period_start': '2026-06-01',
                    'period_end': '2026-06-30',
                    'source_files': [
                        {
                            'role': 'bank',
                            'filename': 'kontobewegungen.csv',
                            'file_sha256': 'a' * 64,
                            'size_bytes': 1200,
                        },
                        {
                            'role': 'receipts',
                            'filename': 'belege.csv',
                            'file_sha256': 'b' * 64,
                            'size_bytes': 2400,
                        },
                    ],
                },
            )
            assert create_response.status_code == 201
            payload = create_response.json()
            run_id = payload['run']['id']
            assert payload['run']['source_file_count'] == 2
            assert payload['run']['work_item_count'] == 0
            assert payload['note'].startswith('DATEV-Zuordnungs-Importlauf angelegt')

            detail_response = await client.get(f'/api/documents/datev-assignment/import-runs/{run_id}')
            list_response = await client.get('/api/documents/datev-assignment/import-runs')
    finally:
        app.dependency_overrides.clear()
        await db.close()

    assert detail_response.status_code == 200
    assert detail_response.json()['run']['id'] == run_id
    assert [item['role'] for item in detail_response.json()['source_files']] == ['bank', 'receipts']
    assert list_response.status_code == 200
    assert list_response.json()['runs'][0]['id'] == run_id


@pytest.mark.asyncio
async def test_documents_datev_assignment_import_run_rejects_invalid_metadata():
    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/documents/datev-assignment/import-runs',
                json={
                    'source_files': [
                        {'role': 'bank', 'filename': 'a.csv'},
                        {'role': 'bank', 'filename': 'b.csv'},
                    ],
                },
            )
    finally:
        app.dependency_overrides.clear()
        await db.close()

    assert response.status_code == 422
    assert 'Rolle nur einmal' in response.json()['detail']


@pytest.mark.asyncio
async def test_documents_datev_assignment_import_run_rejects_invalid_calendar_date():
    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/documents/datev-assignment/import-runs',
                json={'period_start': '2026-99-99'},
            )
    finally:
        app.dependency_overrides.clear()
        await db.close()

    assert response.status_code == 422
    assert 'period_start' in response.json()['detail']


@pytest.mark.asyncio
async def test_documents_datev_assignment_current_worklist_imports_local_datev_data_natively(tmp_path, monkeypatch):
    worklist_dir = tmp_path / 'DATEV-Arbeitsliste'
    worklist_dir.mkdir()
    clusters = [
        {
            'vendor': 'HubSpot Germany GmbH',
            'items': [
                {
                    'datum': '2025-02-10',
                    'vendor': 'HubSpot Germany GmbH',
                    'brutto': 102.00,
                    'netto': 100.00,
                    'entgelt': 2.00,
                    'usd': 120.00,
                    'kategorie': 'SOFTWAREABO',
                    'suche': 'TEST-1001',
                    'beleg_nr': 'TEST-1001',
                    'beleg_gp': 'Hubspot Germany GmbH',
                    'produkt': 'Hubspot Germany GmbH',
                    'status': 'pruefen',
                    'id': 'row-hubspot',
                },
                {
                    'datum': '2025-02-11',
                    'vendor': 'Privat',
                    'brutto': -25.0,
                    'netto': None,
                    'kategorie': 'PRIVAT',
                    'status': 'privat',
                    'id': 'row-private',
                },
            ],
        }
    ]
    status_info = {
        'info': {
            'kb_zeilen': 2,
            'kb_von': '2025-02-10',
            'kb_bis': '2025-02-11',
            'belege_zeilen': 7,
        }
    }
    (worklist_dir / 'daten.js').write_text('window.DATEN = {};\n'.format(json.dumps(clusters)), encoding='utf-8')
    (worklist_dir / '_status.json').write_text(json.dumps(status_info), encoding='utf-8')
    monkeypatch.setattr(documents, '_DATEV_ARBEITSLISTE_DIR', worklist_dir)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url='http://test') as client:
        response = await client.get('/api/documents/datev-assignment/current-worklist')

    assert response.status_code == 200
    payload = response.json()
    assert payload['run']['title'] == 'Aktuelle DATEV-Arbeitsliste'
    assert payload['run']['bank_row_count'] == 2
    assert payload['run']['receipt_row_count'] == 7
    assert payload['run']['period_start'] == '2025-02-10'
    assert payload['run']['period_end'] == '2025-02-11'
    assert payload['summary']['review_count'] == 1
    assert payload['summary']['no_receipt_needed_count'] == 1
    assert payload['items'][0]['provider_name'] == 'Hubspot Germany GmbH'
    assert payload['items'][0]['receipt_amount'] == 100.00
    assert payload['items'][0]['amount_delta'] == 2.00
    assert payload['items'][0]['datev_search_term'] == 'TEST-1001'
    assert 'Originalbetrag 120.00 USD' in payload['items'][0]['note']
    assert payload['items'][1]['status'] == 'privat'
    assert 'keine Buchungen' in payload['note']


@pytest.mark.asyncio
async def test_documents_datev_assignment_current_worklist_rejects_malformed_local_datev_data(tmp_path, monkeypatch):
    worklist_dir = tmp_path / 'DATEV-Arbeitsliste'
    worklist_dir.mkdir()
    (worklist_dir / 'daten.js').write_text('window.DATEN = [null];\n', encoding='utf-8')
    monkeypatch.setattr(documents, '_DATEV_ARBEITSLISTE_DIR', worklist_dir)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url='http://test') as client:
        response = await client.get('/api/documents/datev-assignment/current-worklist')

    assert response.status_code == 422
    assert 'ungueltigen Cluster' in response.json()['detail']


@pytest.mark.asyncio
async def test_documents_datev_assignment_current_worklist_rejects_malformed_amount_fields(tmp_path, monkeypatch):
    worklist_dir = tmp_path / 'DATEV-Arbeitsliste'
    worklist_dir.mkdir()
    clusters = [{'vendor': 'Fehler', 'items': [{'id': 'bad-amount', 'brutto': 10, 'netto': 10, 'entgelt': {}, 'usd': 'abc'}]}]
    (worklist_dir / 'daten.js').write_text('window.DATEN = {};\n'.format(json.dumps(clusters)), encoding='utf-8')
    monkeypatch.setattr(documents, '_DATEV_ARBEITSLISTE_DIR', worklist_dir)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url='http://test') as client:
        response = await client.get('/api/documents/datev-assignment/current-worklist')

    assert response.status_code == 422
    assert 'ungueltigen Zahlenwert' in response.json()['detail']


@pytest.mark.asyncio
async def test_documents_datev_assignment_worklist_run_persists_items_and_feedback():
    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            create_response = await client.post(
                '/api/documents/datev-assignment/worklist-runs',
                data={'title': 'DATEV Juni 2026'},
                files={
                    'bank_file': (
                        'kontobewegungen.csv',
                        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft\n'
                        '10.06.2026;Anthropic;Rechnung INV-100 Claude;-119,00;Nein\n'
                        '99.99.2026;Defekte Zeile;Unlesbarer Beleg;-12,00;Nein\n'
                        '11.06.2026;DATEV;Schon geprüft;-10,00;Ja\n',
                        'text/csv',
                    ),
                    'receipts_file': (
                        'belege.csv',
                        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
                        '08.06.2026;Anthropic;Eingangsrechnung;119,00;INV-100;doc-100\n',
                        'text/csv',
                    ),
                },
            )
            assert create_response.status_code == 201
            payload = create_response.json()
            run_id = payload['run']['id']
            work_item_id = payload['items'][0]['id']

            feedback_response = await client.patch(
                f'/api/documents/datev-assignment/work-items/{work_item_id}/feedback',
                json={
                    'feedback_status': 'belegnummer_stimmt',
                    'corrected_invoice_number': 'INV-100',
                    'note': 'Manuell geprüft.',
                },
            )
            second_feedback_response = await client.patch(
                f'/api/documents/datev-assignment/work-items/{work_item_id}/feedback',
                json={
                    'feedback_status': 'erledigt',
                    'corrected_invoice_number': 'INV-100',
                    'note': 'Final bestätigt.',
                },
            )
            detail_response = await client.get(f'/api/documents/datev-assignment/worklist-runs/{run_id}')
    finally:
        app.dependency_overrides.clear()
        await db.close()

    assert payload['run']['title'] == 'DATEV Juni 2026'
    assert payload['run']['period_start'] == '2026-06-10'
    assert payload['run']['period_end'] == '2026-06-11'
    assert payload['summary']['total_bank_rows'] == 3
    assert payload['summary']['matched_count'] == 1
    assert payload['summary']['invalid_bank_row_count'] == 1
    assert payload['summary']['no_receipt_needed_count'] == 0
    assert payload['items'][0]['status'] == 'zuordnen'
    assert payload['items'][0]['stored_status'] == 'zuordnen'
    assert 'keine Buchungen' in payload['note']
    assert feedback_response.status_code == 200
    assert feedback_response.json()['feedback_status'] == 'belegnummer_stimmt'
    assert feedback_response.json()['corrected_invoice_number'] == 'INV-100'
    assert second_feedback_response.status_code == 200
    assert second_feedback_response.json()['feedback_status'] == 'erledigt'
    assert detail_response.status_code == 200
    assert detail_response.json()['run']['feedback_count'] == 1
    assert detail_response.json()['summary']['invalid_bank_row_count'] == 1
    assert detail_response.json()['summary']['no_receipt_needed_count'] == 0
    assert detail_response.json()['items'][0]['feedback_note'] == 'Final bestätigt.'


@pytest.mark.asyncio
async def test_documents_datev_assignment_worklist_run_persists_rows_beyond_match_preview_cap():
    db = await _setup_db()

    async def override_v2_db():
        yield db

    bank_lines = [
        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft'
    ]
    for index in range(501):
        day = (index % 28) + 1
        bank_lines.append(
            f'{day:02d}.06.2026;Vendor {index:03d};Rechnung CAP-{index:03d};-{index + 1},00;Nein'
        )
    bank_csv = '\n'.join(bank_lines) + '\n'

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post(
                '/api/documents/datev-assignment/worklist-runs',
                data={'title': 'DATEV Cap Test'},
                files={
                    'bank_file': ('kontobewegungen.csv', bank_csv, 'text/csv'),
                    'receipts_file': (
                        'belege.csv',
                        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
                        '01.06.2026;Andere Firma;Eingangsrechnung;999,00;OTHER-1;doc-other\n',
                        'text/csv',
                    ),
                },
            )
    finally:
        app.dependency_overrides.clear()
        await db.close()

    assert response.status_code == 201
    payload = response.json()
    assert payload['summary']['total_bank_rows'] == 501
    assert payload['summary']['work_item_count'] == 501
    assert len(payload['items']) == 501
    assert payload['items'][-1]['status'] == 'pruefen'
    assert 'ausserhalb der automatischen Preview-Grenze' in payload['items'][-1]['note']
