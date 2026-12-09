import aiosqlite
import pytest
import pytest_asyncio
from app.core.database import get_v2_db
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_documents_datev_assignment_match_preview_returns_work_items():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url='http://test') as client:
        response = await client.post(
            '/api/documents/datev-assignment/match-preview',
            files={
                'bank_file': (
                    'kontobewegungen.csv',
                    'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft\n'
                    '10.06.2026;Anthropic;Rechnung INV-100 Claude;-119,00;Nein\n',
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

    assert response.status_code == 200
    payload = response.json()
    assert payload['summary']['work_item_count'] == 1
    assert payload['summary']['matched_count'] == 1
    assert payload['items'][0]['status'] == 'zuordnen'
    assert payload['items'][0]['datev_search_term'] == 'INV-100'
    assert 'keine Buchungen' in payload['note']


@pytest.mark.asyncio
async def test_documents_datev_assignment_match_preview_rejects_swapped_roles():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url='http://test') as client:
        response = await client.post(
            '/api/documents/datev-assignment/match-preview',
            files={
                'bank_file': (
                    'belege.csv',
                    'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag\n'
                    '08.06.2026;Anthropic;Eingangsrechnung;119,00\n',
                    'text/csv',
                ),
                'receipts_file': (
                    'kontobewegungen.csv',
                    'Buchungsdatum;Verwendungszweck;Betrag in EUR\n'
                    '10.06.2026;Anthropic;-119,00\n',
                    'text/csv',
                ),
            },
        )

    assert response.status_code == 422
    assert 'Kontobewegungen' in response.json()['detail']


@pytest_asyncio.fixture(autouse=True)
async def isoliertes_firmenprofil():
    async with aiosqlite.connect(':memory:') as db:
        await db.execute('CREATE TABLE company_profile (company_name TEXT, inhaber TEXT)')
        async def override():
            yield db
        app.dependency_overrides[get_v2_db] = override
        try:
            yield db
        finally:
            app.dependency_overrides.pop(get_v2_db, None)


@pytest.mark.asyncio
async def test_match_preview_uebernimmt_stoppwoerter_automatisch_aus_dem_profil(isoliertes_firmenprofil):
    await isoliertes_firmenprofil.execute("INSERT INTO company_profile VALUES ('Musterwerk', 'Max Mustermann')")
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        response = await client.post('/api/documents/datev-assignment/match-preview', files={
            'bank_file': ('bank.csv', 'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR\n'
                          '10.06.2028;Musterwerk Max Mustermann;Dienstleistung;-119,00\n', 'text/csv'),
            'receipts_file': ('belege.csv', 'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer\n'
                              '08.06.2028;Musterwerk Max Mustermann;Eingangsrechnung;119,00;X-1\n', 'text/csv'),
        })
    assert response.status_code == 200
    assert 'Name/Anbieter passt' not in response.json()['items'][0]['reasons']
