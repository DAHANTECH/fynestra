"""Smoke: PRIVAT-Monatsdaten (Migration 091) - Backfill + Round-Trip + Validierung.

Analog zu /firm-costs/months/backfill: month_amounts wird als JSON je Jahr gemerged und beim
GET als dict ausgeliefert. Match per name (Privat hat keine Kategorie). Gegen eine Temp-DB
ueber die echte ASGI-App (dependency_overrides[get_v2_db]), nie gegen die echte DB.
"""
from pathlib import Path

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_v2_db
from app.main import app

_MIG = Path(__file__).resolve().parents[1] / 'migrations'
_TABLE = _MIG / '030_breakeven_cost.sql'
_MONTHS = _MIG / '091_breakeven_priv_month_amounts.sql'


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(_TABLE.read_text(encoding='utf-8'))
    await db.executescript(_MONTHS.read_text(encoding='utf-8'))
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_priv_month_backfill_roundtrip_and_validation():
    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            # Anlegen: ein Privatposten ohne Monatsdaten (month_amounts defaultet auf '{}').
            create = await client.post('/api/breakeven/priv-costs', json={'name': 'Strom', 'amt': 60.00, 'active': True})
            assert create.status_code == 200

            # Backfill: echte Monatsreihe 2025 (12 Werte) fuer denselben Namen (case/trim-insensitiv).
            amounts25 = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120]
            bf = await client.post('/api/breakeven/priv-costs/months/backfill', json={
                'rows': [{'name': ' strom ', 'year': '25', 'amounts': amounts25}],
            })
            assert bf.status_code == 200
            assert bf.json()['updated'] == 1

            # Round-Trip: GET liefert month_amounts als dict mit der echten 25er-Reihe.
            listing = await client.get('/api/breakeven/priv-costs')
            assert listing.status_code == 200
            item = next(i for i in listing.json()['items'] if i['name'] == 'Strom')
            assert item['month_amounts'] == {'25': [float(x) for x in amounts25]}

            # Merge: ein zweites Jahr (26) ergaenzt, ohne 25 zu verlieren.
            bf2 = await client.post('/api/breakeven/priv-costs/months/backfill', json={
                'rows': [{'name': 'Strom', 'year': '26', 'amounts': [11, 22, 33, 44, 55, 66]}],
            })
            assert bf2.json()['updated'] == 1
            listing2 = await client.get('/api/breakeven/priv-costs')
            item2 = next(i for i in listing2.json()['items'] if i['name'] == 'Strom')
            assert set(item2['month_amounts'].keys()) == {'25', '26'}
            assert item2['month_amounts']['26'] == [11, 22, 33, 44, 55, 66]

            # Validierung: negativer Betrag -> 422.
            bad = await client.post('/api/breakeven/priv-costs/months/backfill', json={
                'rows': [{'name': 'Strom', 'year': '25', 'amounts': [-1]}],
            })
            assert bad.status_code == 422

            # Validierung: ungueltiges Jahr -> 422.
            bad_year = await client.post('/api/breakeven/priv-costs/months/backfill', json={
                'rows': [{'name': 'Strom', 'year': '23', 'amounts': [1]}],
            })
            assert bad_year.status_code == 422

            # Kein Treffer (anderer Name) -> 0 aktualisiert, kein Fehler.
            miss = await client.post('/api/breakeven/priv-costs/months/backfill', json={
                'rows': [{'name': 'Gibtsnicht', 'year': '25', 'amounts': [1, 2, 3]}],
            })
            assert miss.json()['updated'] == 0
    finally:
        app.dependency_overrides.pop(get_v2_db, None)
        await db.close()
