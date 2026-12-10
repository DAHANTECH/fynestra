"""Zufluss manueller Rechnungen, getrennt von der UStVA nach Rechnungsdatum."""
from datetime import date, timedelta

import aiosqlite
import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core import database
from app.api.routes.invoices import router
from app.repositories.invoice_repo import update_payment_status
from app.repositories.tax_report_repo import fetch_ustva_kennzahlen
from app.services.steuerpaket_native.rechner import _period_profit_inputs


@pytest_asyncio.fixture
async def db(tmp_path):
    async with aiosqlite.connect(tmp_path / 'zufluss.sqlite') as connection:
        connection.row_factory = aiosqlite.Row
        await connection.execute('PRAGMA foreign_keys = ON')
        await database._run_migrations(connection)
        await database._run_migrations(connection)
        await connection.execute("INSERT INTO customer (id, name) VALUES ('kunde', 'Muster GmbH')")
        yield connection


async def rechnung(db, *, status='open', bezahlt_am=None, source='manual', storno=0):
    await db.execute(
        """INSERT INTO belegtransaktion
           (id, type, customer_id, date, month, year, invoice_number, netto, brutto,
            ust_amount, ust_rate, tax_rate_id, beleg_classification, source,
            payment_status, bezahlt_am, is_cancelled, external_id)
           VALUES ('rechnung', 'income', 'kunde', '2026-12-15', 12, 2026, 'M-1',
                   200, 238, 38, 0.19, 'tr-de-19', 'rechnungsausgang', ?, ?, ?, ?, '5001')""",
        (source, status, bezahlt_am, storno),
    )
    await db.commit()


@pytest.mark.asyncio
async def test_offene_rechnung_zaehlt_nicht(db):
    await rechnung(db)
    assert (await _period_profit_inputs(db, ('2026-01-01', '2027-01-01')))['einnahmen_netto'] == 0


@pytest.mark.asyncio
async def test_zahlung_im_januar_zaehlt_nur_2027(db):
    await rechnung(db, status='paid', bezahlt_am='2027-01-05')
    assert (await _period_profit_inputs(db, ('2026-01-01', '2027-01-01')))['einnahmen_netto'] == 0
    assert (await _period_profit_inputs(db, ('2027-01-01', '2028-01-01')))['einnahmen_netto'] == 200


@pytest.mark.asyncio
async def test_zahlung_im_selben_monat_zaehlt_netto(db):
    await rechnung(db, status='paid', bezahlt_am='2026-12-20')
    assert (await _period_profit_inputs(db, ('2026-12-01', '2027-01-01')))['einnahmen_netto'] == 200


@pytest.mark.asyncio
async def test_woocommerce_bleibt_beim_rechnungsdatum(db):
    await rechnung(db, source='woocommerce', status='paid', bezahlt_am='2027-01-05')
    await db.execute(
        """INSERT INTO customer_order_snapshot
           (id, customer_id, source, external_order_id, status, paid)
           VALUES ('bestellung', 'kunde', 'woocommerce', '5001', 'completed', 1)"""
    )
    assert (await _period_profit_inputs(db, ('2026-12-01', '2027-01-01')))['einnahmen_netto'] == 200
    assert (await _period_profit_inputs(db, ('2027-01-01', '2027-02-01')))['einnahmen_netto'] == 0


@pytest.mark.asyncio
async def test_kz81_enthaelt_offene_und_spaeter_bezahlte_rechnung(db):
    await rechnung(db)
    await db.execute(
        """INSERT INTO belegtransaktion
           (id, type, customer_id, date, month, year, invoice_number, netto, brutto,
            ust_amount, ust_rate, tax_rate_id, source, payment_status, bezahlt_am)
           VALUES ('januar', 'income', 'kunde', '2026-12-15', 12, 2026, 'M-2',
                   300, 357, 57, 0.19, 'tr-de-19', 'manual', 'paid', '2027-01-05')"""
    )
    result = await fetch_ustva_kennzahlen(db, 0, ('2026-01-01', '2027-01-01'))
    assert next(row for row in result['ausgang'] if row['kz_base'] == '81')['bemessung'] == 500


@pytest.mark.asyncio
@pytest.mark.parametrize('marker', ['2027-01-05 12:00:00', None])
async def test_altbestand_ohne_zahlungsdatum_nutzt_rechnungsdatum(db, marker):
    # Die Realisierungsmarke ist der Zeitpunkt der Markierung, kein Zahlungstag.
    await rechnung(db, status='paid')
    await db.execute("UPDATE belegtransaktion SET realisiert_am = ?", (marker,))
    assert (await _period_profit_inputs(db, ('2026-12-01', '2027-01-01')))['einnahmen_netto'] == 200
    assert (await _period_profit_inputs(db, ('2027-01-01', '2027-02-01')))['einnahmen_netto'] == 0


@pytest.mark.asyncio
async def test_bezahltes_storno_bleibt_ausgeschlossen(db):
    await rechnung(db, status='paid', bezahlt_am='2026-12-20', storno=1)
    assert (await _period_profit_inputs(db, ('2026-12-01', '2027-01-01')))['einnahmen_netto'] == 0


@pytest.mark.asyncio
async def test_route_validiert_datum_und_leert_es_beim_oeffnen(db):
    await rechnung(db)
    app = FastAPI()
    app.include_router(router, prefix='/api')

    async def test_db():
        yield db

    app.dependency_overrides[database.get_v2_db] = test_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        path = '/api/invoices/rechnung/payment-status'
        for invalid in [(date.today() + timedelta(days=1)).isoformat(), '2026-2-03', '2026-02-30', '20261201', '2026-01-01T00:00:00']:
            response = await client.patch(path, json={'status': 'paid', 'paid_on': invalid})
            assert response.status_code == 422
        response = await client.patch(path, json={'status': 'paid', 'paid_on': '2026-01-05'})
        assert response.status_code == 200
        assert response.json()['bezahlt_am'] == '2026-01-05'
        marker = (await (await db.execute('SELECT realisiert_am FROM belegtransaktion')).fetchone())[0]
        assert marker is not None
        response = await client.patch(path, json={'status': 'open'})
        assert response.status_code == 200
        assert response.json()['bezahlt_am'] is None
        row = await (await db.execute('SELECT bezahlt_am, realisiert_am FROM belegtransaktion')).fetchone()
        assert row[0] is None
        assert row[1] == marker
        response = await client.patch(path, json={'status': 'paid'})
        assert response.status_code == 200
        today_sql = (await (await db.execute("SELECT date('now')")).fetchone())[0]
        assert response.json()['bezahlt_am'] == today_sql
        response = await client.get('/api/invoices')
        assert response.status_code == 200
        assert response.json()[0]['bezahlt_am'] == today_sql


@pytest.mark.asyncio
@pytest.mark.parametrize('status', ['open', 'overdue', 'unknown'])
async def test_jeder_andere_status_leert_zahlungsdatum(db, status):
    await rechnung(db, status='paid', bezahlt_am='2026-12-20')
    assert await update_payment_status(db, 'rechnung', status)
    row = await (await db.execute('SELECT bezahlt_am FROM belegtransaktion')).fetchone()
    assert row[0] is None


@pytest.mark.asyncio
@pytest.mark.parametrize('source', ['lexoffice', 'datev_import', 'vision'])
async def test_andere_quellen_bleiben_unveraendert(db, source):
    await rechnung(db, source=source, bezahlt_am='2027-01-05')
    assert (await _period_profit_inputs(db, ('2026-12-01', '2027-01-01')))['einnahmen_netto'] == 200
    assert (await _period_profit_inputs(db, ('2027-01-01', '2027-02-01')))['einnahmen_netto'] == 0


@pytest.mark.asyncio
async def test_manuelle_ausgabe_bleibt_beim_rechnungsdatum(db):
    await rechnung(db, bezahlt_am='2027-01-05')
    await db.execute("INSERT INTO vendor (id, name, biz_share) VALUES ('lieferant', 'Beispiel GmbH', 0.5)")
    await db.execute("UPDATE belegtransaktion SET type = 'expense', customer_id = NULL, vendor_id = 'lieferant'")
    result = await _period_profit_inputs(db, ('2026-12-01', '2027-01-01'))
    assert result == {'einnahmen_netto': 0, 'betriebsausgaben': 100}
    result = await _period_profit_inputs(db, ('2027-01-01', '2027-02-01'))
    assert result == {'einnahmen_netto': 0, 'betriebsausgaben': 0}
