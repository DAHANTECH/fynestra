"""Ausgabebelegimport mit erfundenen Daten, isolierter DB und echten Migrationen."""
import sqlite3

import aiosqlite
from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio

from app.core import database
from app.core.database import get_v2_db
from app.main import app
from app.repositories.tax_report_repo import fetch_vorsteuer_kz66
from app.services.steuerpaket_native.rechner import _period_profit_inputs

HEADER = 'Datum;Lieferant;Rechnungsnummer;Brutto;USt-Satz;Netto;Land\n'
STANDARD = HEADER + (
    '01.03.2026;Muster Büro;R1;119;19%;100;DE\n'
    '02.03.2026;Muster Bücher;R2;107;7;100;DE\n'
    '03.03.2026;Muster Befreit;R3;50;0;50;DE\n'
    '04.03.2026;Muster Ausland;R4;119;19,0;100;AT\n'
)
WINDOW = ('2026-03-01', '2026-04-01')


@pytest_asyncio.fixture
async def connection(tmp_path):
    async with aiosqlite.connect(tmp_path / 'belege.sqlite') as db:
        db.row_factory = aiosqlite.Row
        await db.execute('PRAGMA foreign_keys = ON')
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


async def upload(client, text=STANDARD, commit=False):
    response = await client.post('/api/expenses/import', params={'commit': str(commit).lower()},
                                 files={'file': ('belege.csv', text.encode() if isinstance(text, str) else text, 'text/csv')})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_import_vorschau_steuer_eür_cockpit_und_fixkosten(client, connection):
    from app.repositories.overview_repo import fetch_overview
    from app.repositories.finance_cockpit_repo import _fetch_business_expense_months
    from app.repositories.breakeven_repo import _FIRM_TABLE, _PRIV_TABLE

    async def fixed():
        metrics = await fetch_overview(2026, connection)
        lists = [await (await connection.execute(f'SELECT * FROM {table} ORDER BY id')).fetchall()
                 for table in (_FIRM_TABLE, _PRIV_TABLE)]
        return metrics, [list(map(tuple, rows)) for rows in lists]

    before_fixed = await fixed()
    before_vst = await fetch_vorsteuer_kz66(connection, WINDOW)
    before_profit = await _period_profit_inputs(connection, WINDOW)
    result = await upload(client)
    assert (result['new_count'], result['inserted_count']) == (4, 0)
    assert (await (await connection.execute('SELECT COUNT(*) FROM vendor')).fetchone())[0] == 0
    assert (await (await connection.execute('SELECT COUNT(*) FROM belegtransaktion')).fetchone())[0] == 0
    result = await upload(client, commit=True)
    assert result['inserted_count'] == 4
    assert result['totals'] == {'netto': 350, 'brutto': 395, 'ust_amount': 45}
    vst = await fetch_vorsteuer_kz66(connection, WINDOW)
    assert vst['kz66_total'] - before_vst['kz66_total'] == 26  # 19 EUR + 7 EUR, Ausland ausgeschlossen.
    profit = await _period_profit_inputs(connection, WINDOW)
    # Bestehende EÜR liest netto * biz_share; die neuen Lieferanten haben den Default 1.
    assert profit['betriebsausgaben'] - before_profit['betriebsausgaben'] == 350
    assert await fixed() == before_fixed
    months = await _fetch_business_expense_months(connection, 2026)
    assert months[3] == 350
    assert months[2] == 0 and months[4] == 0
    cockpit = await client.get('/api/finance-cockpit/summary?year=2026')
    assert cockpit.status_code == 200, cockpit.text
    assert cockpit.json()['months'][2]['business_expenses_netto'] == 350
    ustva = await client.get('/api/tax-report/classification?year=2026&month=3')
    assert ustva.status_code == 200, ustva.text
    assert ustva.json()['vorsteuer']['kz66_total'] == 26
    vendors = await (await connection.execute('SELECT is_manual, rhythm, price_netto, land, ausgaben_typ FROM vendor')).fetchall()
    assert all(tuple(row)[:3] == (1, 'onetime', 0) for row in vendors)
    assert all(row['ausgaben_typ'] == 'einmalig' for row in vendors)
    listed = await client.get('/api/vendors')
    assert listed.status_code == 200
    assert len(listed.json()) == 4
    assert all(row['ausgaben_typ'] == 'einmalig' for row in listed.json())
    assert sorted(row['land'] for row in vendors) == ['AT', 'DE', 'DE', 'DE']
    rows = await (await connection.execute('SELECT source, ust_rate, billing_land FROM belegtransaktion ORDER BY date')).fetchall()
    assert [r['ust_rate'] for r in rows] == [0.19, 0.07, 0, 0.19]
    assert all(r['source'] == 'beleg_import' for r in rows)
    assert rows[-1]['billing_land'] == 'AT'


@pytest.mark.asyncio
async def test_fehler_blockieren_gültige_zeilen_nicht(client):
    bad = HEADER + (
        '01.03.2026;Muster;A;119;19;99;DE\n'
        '01.03.2026;Muster;B;119;20;;DE\n'
        '01.03.2026;Muster;;119;19;;DE\n'
        '01.03.2026;Muster;D;119 USD;19;;DE\n'
        '01.03.2026;Muster;E;0;19;;DE\n'
        '31.02.2026;Muster;F;119;19;;DE\n'
        '01.03.2026;Muster;G;119;19;100,01;DE\n'
    )
    result = await upload(client, bad, True)
    assert (result['inserted_count'], result['error_count']) == (1, 6)
    assert all(row['reason'] for row in result['rows'][:6])
    assert 'Netto' in result['rows'][0]['reason']
    assert 'USt-Satz' in result['rows'][1]['reason']
    assert 'Rechnungsnummer' in result['rows'][2]['reason']


@pytest.mark.asyncio
async def test_dubletten_und_lieferantenabgleich(client, connection):
    text = HEADER + '01.03.2026; Muster   Büro ;R1;119;19;;DE\n01.03.2026;muster büro;R1;119,00;19;;DE\n'
    first = await upload(client, text, True)
    assert (first['inserted_count'], first['duplicate_count']) == (1, 1)
    second = await upload(client, text, True)
    assert (second['inserted_count'], second['duplicate_count']) == (0, 2)
    await upload(client, HEADER + '02.03.2026;MUSTER BÜRO;R2;107;7;;DE\n', True)
    assert (await (await connection.execute('SELECT COUNT(*) FROM vendor')).fetchone())[0] == 1
    assert (await (await connection.execute('SELECT COUNT(DISTINCT vendor_id) FROM belegtransaktion')).fetchone())[0] == 1


@pytest.mark.asyncio
async def test_land_aus_bestand_ohne_stammdatenänderung(client, connection):
    await connection.execute("INSERT INTO vendor (id,name,land) VALUES ('v','Muster AT','AT'), ('leer','Muster Leer','')")
    await connection.commit()
    before = await (await connection.execute('SELECT * FROM vendor ORDER BY id')).fetchall()
    mismatch = await upload(client, HEADER + '01.03.2026;Muster AT;R1;119;19;;DE\n', True)
    assert mismatch['rows'][0]['reason'] == 'Land weicht vom Lieferanten ab (CSV DE, Lieferant AT)'
    no_country = 'Datum;Lieferant;Rechnungsnummer;Brutto;USt-Satz\n'
    result = await upload(client, no_country + '01.03.2026;Muster AT;R2;119;19\n01.03.2026;Muster Leer;R3;119;19\n', True)
    assert [r['land'] for r in result['rows']] == ['AT', 'DE']
    assert await (await connection.execute('SELECT * FROM vendor ORDER BY id')).fetchall() == before
    assert (await fetch_vorsteuer_kz66(connection, WINDOW))['kz66_total'] == 19


@pytest.mark.asyncio
@pytest.mark.parametrize('delimiter,encoding', [(';', 'utf-8-sig'), (',', 'utf-8'), ('\t', 'cp1252')])
async def test_formate_und_aliasse(client, delimiter, encoding):
    text = 'Belegdatum;Kreditor;Belegnummer;Betrag brutto;Steuersatz\n01.03.2026;Muster Büro;R1;119;19%\n'
    assert (await upload(client, text.replace(';', delimiter).encode(encoding)))['new_count'] == 1


@pytest.mark.asyncio
async def test_fremdwährung_in_zusatzspalte(client):
    result = await upload(client, 'Datum;Lieferant;Rechnungsnummer;Brutto;USt-Satz;Währung\n01.03.2026;Muster;R1;119;19;USD\n')
    assert result['error_count'] == 1 and 'Euro' in result['rows'][0]['reason']


@pytest.mark.asyncio
async def test_dateigrenze_und_fehlende_spalten(client):
    response = await client.post('/api/expenses/import', files={'file': ('gross.csv', b'x' * (5 * 1024 * 1024 + 1))})
    assert response.status_code == 413
    response = await client.post('/api/expenses/import', files={'file': ('falsch.csv', b'Datum;Brutto\n')})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_quellenübergreifende_dublette(client, connection):
    await upload(client, HEADER + '01.03.2026;Muster;R1;119;19;;DE\n', True)
    vendor = (await (await connection.execute('SELECT id FROM vendor')).fetchone())[0]
    await connection.execute("""INSERT INTO belegtransaktion
        (id,type,vendor_id,date,month,year,brutto,netto,ust_amount,invoice_number,source)
        VALUES ('datev','expense',?,'2026-03-01',3,2026,119,100,19,'R1','datev_import')""", (vendor,))
    result = await fetch_vorsteuer_kz66(connection, WINDOW)
    assert result['quellen_dublette']['count'] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('foreign_keys', ['ON', 'OFF'])
async def test_migration_erhält_schema_daten_und_fremdschlüssel(tmp_path, monkeypatch, foreign_keys):
    original = database._MIGRATIONS_DIR
    previous = tmp_path / 'migrationen'
    previous.mkdir()
    for path in sorted(original.glob('*.sql')):
        if path.name < '113':
            (previous / path.name).write_bytes(path.read_bytes())
    # Nur bis einschließlich 113 vergleichen; spätere Migrationen ändern das Schema legitim.
    bis_113 = tmp_path / 'bis_113'
    bis_113.mkdir()
    for path in sorted(original.glob('*.sql')):
        if path.name < '114':
            (bis_113 / path.name).write_bytes(path.read_bytes())
    async with aiosqlite.connect(tmp_path / 'migration.sqlite') as db:
        await db.execute(f'PRAGMA foreign_keys={foreign_keys}')
        monkeypatch.setattr(database, '_MIGRATIONS_DIR', previous)
        await database._run_migrations(db)
        await db.execute("INSERT INTO vendor (id,name) VALUES ('v','Muster')")
        await db.execute("""INSERT INTO belegtransaktion (id,type,vendor_id,date,month,year,brutto,netto,ust_amount)
            VALUES ('alt','expense','v','2026-03-01',3,2026,119,100,19)""")
        await db.execute("""INSERT INTO belegtransaktion_position (id,belegtransaktion_id,description)
            VALUES ('pos','alt','Musterposition')""")
        await db.execute("""INSERT INTO vat_entry
            (id,belegtransaktion_id,position_id,jurisdiction,kennzahl,bemessung,steuer,role,period_year,period_quarter)
            VALUES ('vat','alt','pos','DE','66',100,19,'input',2026,1)""")
        await db.execute("""INSERT INTO woocommerce_warenbewegung (id,order_id,belegtransaktion_id,item_ids)
            VALUES ('bewegung','muster','alt','[]')""")
        await db.commit()
        async def schema():
            return await (await db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY name")).fetchall()
        async def data():
            return [await (await db.execute(f'SELECT * FROM {table}')).fetchall() for table in
                    ('belegtransaktion','belegtransaktion_position','vat_entry','woocommerce_warenbewegung')]
        before_schema, before_data = await schema(), await data()
        monkeypatch.setattr(database, '_MIGRATIONS_DIR', bis_113)
        await database._run_migrations(db)
        await database._run_migrations(db)  # Wiederholung bleibt wirkungslos.
        after_schema = await schema()
        expected = [tuple(value.replace("'datev_import', 'manual'", "'datev_import', 'manual', 'beleg_import'")
                          if i == 3 and row[1] == 'belegtransaktion' else value
                          for i, value in enumerate(row)) for row in before_schema]
        assert after_schema == expected
        assert await data() == before_data
        assert await (await db.execute('PRAGMA foreign_key_check')).fetchall() == []
        await db.execute("UPDATE belegtransaktion SET source='beleg_import' WHERE id='alt'")
        with pytest.raises(sqlite3.IntegrityError):
            await db.execute("UPDATE belegtransaktion SET source='unbekannt' WHERE id='alt'")


@pytest.mark.asyncio
async def test_schreibfehler_rollt_alle_belege_und_neuen_lieferanten_zurück(client, connection):
    await connection.execute("""CREATE TRIGGER test_import_fehler BEFORE INSERT ON belegtransaktion
        WHEN NEW.invoice_number = 'R2' BEGIN SELECT RAISE(ABORT, 'Testfehler'); END""")
    await connection.commit()
    with pytest.raises(sqlite3.IntegrityError, match='Testfehler'):
        await upload(client, commit=True)
    assert (await (await connection.execute('SELECT COUNT(*) FROM vendor')).fetchone())[0] == 0
    assert (await (await connection.execute('SELECT COUNT(*) FROM belegtransaktion')).fetchone())[0] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize('betrag', ['1,234', '1.234', 'NaN', 'inf', '-1', '1e3', '12.34,56', '1.001,001', '9007199254740993'])
async def test_beträge_werden_nicht_geraten(client, betrag):
    result = await upload(client, HEADER + f'01.03.2026;Muster;R1;{betrag};19;;DE\n')
    assert result['error_count'] == 1 and result['new_count'] == 0


@pytest.mark.asyncio
async def test_mehrdeutiger_lieferant_und_doppelte_spalte_sind_fehler(client, connection):
    await connection.execute("INSERT INTO vendor (id,name) VALUES ('a','Muster'), ('b','MUSTER')")
    await connection.commit()
    result = await upload(client, HEADER + '01.03.2026;Muster;R1;119;19;;DE\n')
    assert 'nicht eindeutig' in result['rows'][0]['reason']
    response = await client.post('/api/expenses/import', files={'file': ('doppelt.csv',
        b'Datum;Lieferant;Rechnungsnummer;Brutto;USt-Satz;Betrag brutto\n')})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_bestehende_fixkosten_und_betrieblicher_anteil_bleiben_erhalten(client, connection):
    from app.repositories.overview_repo import _fetch_plan_metrics
    await connection.execute("INSERT INTO category (id,name,cost_type) VALUES ('k','Musterkosten','BETRIEBSAUSG')")
    await connection.execute("""INSERT INTO vendor (id,name,category_id,land,price_netto,rhythm,biz_share)
        VALUES ('v','Muster Büro','k','DE',200,'monthly',0.5)""")
    await connection.execute("INSERT INTO breakeven_firm_cost (id,name,m26) VALUES ('f','Muster Fixkosten',200)")
    await connection.commit()
    before_vendor = await (await connection.execute("SELECT * FROM vendor WHERE id='v'")).fetchone()
    before_fixed = await (await connection.execute('SELECT * FROM breakeven_firm_cost')).fetchall()
    before_sum = {m.key: m.value for m in await _fetch_plan_metrics(connection)}['plan_monthly_biz']
    assert before_sum == 100
    await upload(client, commit=True)
    assert await (await connection.execute("SELECT * FROM vendor WHERE id='v'")).fetchone() == before_vendor
    assert await (await connection.execute('SELECT * FROM breakeven_firm_cost')).fetchall() == before_fixed
    assert {m.key: m.value for m in await _fetch_plan_metrics(connection)}['plan_monthly_biz'] == 100
    assert (await fetch_vorsteuer_kz66(connection, WINDOW))['kz66_total'] == 16.5
    assert (await _period_profit_inputs(connection, WINDOW))['betriebsausgaben'] == 300


@pytest.mark.asyncio
@pytest.mark.parametrize('land', ['XX', 'ZZ', 'UK', 'EU', 'XK'])
async def test_unbekanntes_land_wird_nicht_übernommen(client, connection, land):
    result = await upload(client, HEADER + f'01.03.2026;Muster;R1;119;19;;{land}\n', True)
    assert result['error_count'] == 1 and result['inserted_count'] == 0
    assert result['rows'][0]['reason'] == f'Land unbekannt: {land}'
    assert (await (await connection.execute('SELECT COUNT(*) FROM vendor')).fetchone())[0] == 0
    assert (await (await connection.execute('SELECT COUNT(*) FROM belegtransaktion')).fetchone())[0] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize('land', ['AX', 'BQ', 'PS', 'RU', 'US', 'HK', 'AQ', 'ZW'])
async def test_iso_länder_auch_außerhalb_der_bisherigen_liste(client, land):
    result = await upload(client, HEADER + f'01.03.2026;Muster;R1;119;19;;{land.lower()}\n', True)
    assert result['inserted_count'] == 1 and result['error_count'] == 0
    assert result['rows'][0]['land'] == land
