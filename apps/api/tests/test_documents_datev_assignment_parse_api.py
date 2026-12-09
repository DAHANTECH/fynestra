import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_documents_datev_assignment_parse_preview_returns_normalized_bank_rows():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url='http://test') as client:
        response = await client.post(
            '/api/documents/datev-assignment/parse-preview',
            files={
                'file': (
                    'kontobewegungen.csv',
                    'Buchungsdatum;Verwendungszweck;Betrag in EUR;Anzahl Belege;Geprüft\n'
                    '26.10.25;Shopify;-49,00;0;Nein\n',
                    'text/csv',
                )
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload['role'] == 'bank'
    assert payload['row_count'] == 1
    assert payload['valid_count'] == 1
    assert payload['bank_rows'][0]['booking_date'] == '2025-10-26'
    assert payload['bank_rows'][0]['amount'] == -49.0
    assert 'keine Buchungen' in payload['note']


@pytest.mark.asyncio
async def test_documents_datev_assignment_parse_preview_returns_422_for_wrong_file():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url='http://test') as client:
        response = await client.post(
            '/api/documents/datev-assignment/parse-preview',
            files={'file': ('notiz.txt', 'hello', 'text/plain')},
        )

    assert response.status_code == 422
    assert 'DATEV-CSV' in response.json()['detail']
