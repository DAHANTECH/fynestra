"""Jede herunterladbare Musterdatei durchläuft ihren echten Import-Prüfweg."""
import csv
import io
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.api.routes import documents
from app.repositories.tax_package_import_repo import FyrstDraftStorageRef
from test_erste_schritte import connection, client  # noqa: F401

MUSTER = Path(__file__).resolve().parents[2] / 'web/src/pages/import/muster'
PRÜFWEGE = {
    'bankumsaetze.csv': '/api/documents/fyrst-csv/drafts?year=2026',
    'ausgabebelege.csv': '/api/expenses/import',
    'fixkosten.csv': '/api/breakeven/firm-costs/import/preview',
    'fahrten.csv': '/api/fahrten/import/fahrten/vorschau',
    'tankbuchungen.csv': '/api/fahrten/import/tankbuchungen/vorschau',
    'kunden.csv': '/api/customers/import-csv',
}


def test_alle_musterdateien_haben_einen_prüfweg():
    assert {p.name for p in MUSTER.glob('*.csv')} == set(PRÜFWEGE)


@pytest.mark.asyncio
@pytest.mark.parametrize('name', PRÜFWEGE)
async def test_musterdatei_ist_vollständig_importierbar(client, connection, monkeypatch, name):
    # Die Ablage wird technisch ersetzt: kein Drive-Aufruf und kein lokaler Export.
    archiv = AsyncMock(return_value=FyrstDraftStorageRef(None, 'skipped', None, None, None, None))
    monkeypatch.setattr(documents, 'archive_fyrst_csv', archiv)
    datei = (MUSTER / name).read_bytes()
    zeilen = len(list(csv.DictReader(io.StringIO(datei.decode('utf-8')), delimiter=';')))
    assert zeilen > 0
    response = await client.post(PRÜFWEGE[name], files={'file': (name, datei, 'text/csv')},
                                 data={'target_year': '26'} if name == 'fixkosten.csv' else {})
    assert response.status_code in (200, 201), response.text
    result = response.json()
    if name == 'bankumsaetze.csv':
        assert result['draft']['error_count'] == 0
        assert result['draft']['importable_count'] == zeilen
        archiv.assert_awaited_once()
        assert (await (await connection.execute('SELECT COUNT(*) FROM bank_transaction')).fetchone())[0] == 0
    elif name == 'ausgabebelege.csv':
        assert result['error_count'] == 0
        assert result['new_count'] == zeilen
        assert result['inserted_count'] == 0
        assert (await (await connection.execute('SELECT COUNT(*) FROM belegtransaktion')).fetchone())[0] == 0
    elif name == 'fixkosten.csv':
        assert result['warnings'] == []
        assert result['counts']['new'] == zeilen
        assert all(row['row_status'] == 'new' for row in result['rows'])
    elif name in ('fahrten.csv', 'tankbuchungen.csv'):
        assert result['zaehler']['fehler'] == 0
        assert result['zaehler']['neu'] == zeilen
        assert len(result['zeilen']) == zeilen
    elif name == 'kunden.csv':
        assert result == dict(created=zeilen, updated=0, skipped=0, errors=[])
        assert (await (await connection.execute('SELECT COUNT(*) FROM customer')).fetchone())[0] == zeilen
