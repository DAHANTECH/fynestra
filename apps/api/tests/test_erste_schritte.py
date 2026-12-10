"""Einstiegsstatus mit isolierter Datenbank und echten Migrationen."""
import aiosqlite
from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio

from app.core import database
from app.core.database import get_v2_db
from app.main import app

LEER = dict(firmenprofil=False, bankumsaetze=0, ausgabebelege=0,
            rechnungen=0, kunden=0, fixkosten=0, fahrten=0)


@pytest_asyncio.fixture
async def connection(tmp_path, request):
    async with aiosqlite.connect(tmp_path / 'einstieg.sqlite') as db:
        db.row_factory = aiosqlite.Row
        await db.execute('PRAGMA foreign_keys = ON')
        if getattr(request, 'param', True):
            await database._run_migrations(db)
        yield db


@pytest_asyncio.fixture
async def client(connection):
    async def override():
        try:
            yield connection
            await connection.commit()
        except Exception:
            await connection.rollback()
            raise
    before = app.dependency_overrides.copy()
    app.dependency_overrides[get_v2_db] = override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(before)


@pytest.mark.asyncio
@pytest.mark.parametrize('connection', [True, False], indirect=True)
async def test_leere_und_fehlende_tabellen(client, connection):
    await connection.commit()
    await connection.execute('PRAGMA query_only = ON')
    response = await client.get('/api/erste-schritte')
    assert response.status_code == 200
    assert response.json() == LEER


@pytest.mark.asyncio
async def test_status_zählt_bestand_ohne_stornos_und_ohne_schreiben(client, connection):
    await connection.execute("""INSERT INTO company_profile
        (id,legal_form,ust_mode,ust_rhythm,company_name) VALUES ('default','EU','ist','q','   ')""")
    assert (await client.get('/api/erste-schritte')).json()['firmenprofil'] is False
    await connection.execute('UPDATE company_profile SET company_name = ?', (' Muster GmbH ',))
    await connection.execute("INSERT INTO bank_transaction (id,date,month,year,amount) VALUES ('bank','2026-01-02',1,2026,1250)")
    await connection.execute("INSERT INTO customer (id,name) VALUES ('kunde','Muster GmbH')")
    await connection.execute("INSERT INTO vendor (id,name) VALUES ('lieferant','Muster Büro GmbH')")
    for art, vendor, customer in [('expense', 'lieferant', None), ('income', None, 'kunde')]:
        for storno in (0, 1):
            await connection.execute('''INSERT INTO belegtransaktion
                (id,type,vendor_id,customer_id,date,month,year,is_cancelled)
                VALUES (?,?,?,?,?,?,?,?)''',
                (f'{art}-{storno}', art, vendor, customer, '2026-03-02', 3, 2026, storno))
    await connection.execute("INSERT INTO breakeven_firm_cost (id,name) VALUES ('firma','Büromiete')")
    await connection.execute("INSERT INTO breakeven_priv_cost (id,name) VALUES ('privat','Büromiete')")
    await connection.execute("INSERT INTO fahrt (id,datum,km,betrieblich) VALUES ('fahrt','2026-02-03',142.5,1)")
    await connection.execute("INSERT INTO tankbuchung (id,datum,betrag,quelle) VALUES ('tank','2026-02-03',61.20,'csv')")
    await connection.commit()
    await connection.execute('PRAGMA query_only = ON')
    response = await client.get('/api/erste-schritte')
    assert response.status_code == 200
    assert response.json() == dict(firmenprofil=True, bankumsaetze=1, ausgabebelege=1,
                                   rechnungen=1, kunden=1, fixkosten=2, fahrten=2)
