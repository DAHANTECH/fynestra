"""Synthetische Q3-Fälle mit temporärer DB, ohne Shop-/Belegzugriffe.

Alle Namen, IDs und Geldwerte sind erfunden. Bestell-ID und Bestellnummer
bleiben verschieden. Die Fälle prüfen getrennte Sendungen und Steuergebiete.
"""
import io
import json
import socket
import zipfile
from decimal import Decimal
from pathlib import Path

import aiosqlite
import openpyxl
import pytest

from app.core.database import _run_migrations
from app.repositories.tax_report_repo import fetch_at_rechnungsliste, fetch_at_uva_kennzahlen
from app.repositories.tax_package_bundle_repo import (
    _at_monolith_invoice_list_xlsx_bytes, _at_monolith_summary_xlsx_bytes,
    build_tax_package_bundle,
)
from app.services.vat_ledger import AT_BERICHTIGUNGSHINWEIS, rebuild_vat_entries
from app.services.woocommerce_customer_sync import (
    _sendungen_speichern, upsert_woocommerce_order_transactions,
)
from app.services.woocommerce_shipment_origin import datierte_sendungen, warenbewegungen

REGELN = {1: 'at-bei-at-ch', 2: 'at-bei-at', 3: 'de'}
Q3 = ('2026-07-01', '2026-10-01')


def order_id(nummer):
    """Test-Bestell-ID, bewusst verschieden von der Bestellnummer."""
    return int(nummer) + 54_000_000


def sk(nummer):
    """Schlüssel der Sendungsantworten: die Bestell-ID als Text, nicht die Nummer."""
    return str(order_id(nummer))


def cent(wert):
    return int(Decimal(str(wert)) * 100)


def position(iid, pid, name, netto, steuer):
    return dict(id=iid, product_id=pid, name=name, quantity=1, total=netto, total_tax=steuer)


def bestellung(nummer, land, datum, positionen, versand, versandsteuer):
    netto = sum(Decimal(p['total']) for p in positionen) + Decimal(versand)
    steuer = sum(Decimal(p['total_tax']) for p in positionen) + Decimal(versandsteuer)
    return dict(id=order_id(nummer), number=nummer, status='processing', currency='EUR',
                date_created=datum + 'T12:00:00', total=str(netto + steuer), total_tax=str(steuer),
                billing={'email': nummer + '@example.invalid', 'country': land},
                shipping={'country': land}, line_items=positionen,
                shipping_lines=[dict(total=versand, total_tax=versandsteuer)])


def sendung(sid, order, datum, provider, *ids):
    return {'data': dict(id=sid, order_id=order_id(order), status='shipped', type='simple',
                         date_sent=datum + 'T12:00:00' if datum else None,
                         shipping_provider=provider,
                         sender_address={'country': 'DE', 'city': 'Musterstadt'},
                         items=[dict(order_item_id=i, quantity=1) for i in ids]),
            'headers': [], 'status': 200}


def golden_daten():
    orders = [
        bestellung('910000025', 'AT', '2026-07-08', [
            position(11, 1, 'Beispielprodukt A', '500.00', '100.00')], '20.00', '4.00'),
        bestellung('910000028', 'CH', '2026-08-14', [
            position(21, 3, 'Musteraufsatz M', '100.00', '0.00'),
            position(22, 1, 'Beispielprodukt A', '800.00', '0.00'),
            position(23, 2, 'Beispielzubehör', '200.00', '0.00')], '100.00', '0.00'),
        bestellung('910000036', 'AT', '2026-09-16', [
            position(31, 3, 'Musterplatte 70 cm', '150.00', '0.00'),
            position(32, 1, 'Beispielprodukt A', '700.00', '0.00'),
            position(33, 2, 'Musteraufsatz L', '200.00', '0.00')], '90.00', '0.00'),
    ]
    # Vierter Golden-Fall (Privatkunde, Beispielprodukt B ab DE, DHL 920): deutsche OSS-Lieferung.
    # Rechnungsdatum und Sendungsdatum sind bewusst verschieden.
    orders.append(bestellung('910000035', 'AT', '2026-09-10', [
        position(41, 3, 'Beispielprodukt B', '200.00', '40.00')], '0.00', '0.00'))
    sendungen = {
        sk('910000025'): [sendung(895, '910000025', '2026-07-15', 'dachser', 11)],
        sk('910000028'): [sendung(912, '910000028', '2026-08-20', 'dhl', 21),
                          sendung(914, '910000028', '2026-09-15', 'dpd-testversand', 22, 23)],
        sk('910000036'): [sendung(925, '910000036', '2026-09-27', 'dachser', 32, 33),
                          sendung(926, '910000036', '2026-09-24', 'dpd', 31)],
        sk('910000035'): [sendung(920, '910000035', '2026-09-12', 'dhl', 41)],
    }
    return orders, sendungen


@pytest.fixture(autouse=True)
def kein_netz(monkeypatch):
    def verboten(*args, **kwargs):
        raise AssertionError('Dieser Test darf keine Netzwerkverbindung öffnen')
    monkeypatch.setattr(socket.socket, 'connect', verboten)
    monkeypatch.setattr(socket, 'create_connection', verboten)


async def datenbank(tmp_path):
    db = await aiosqlite.connect(tmp_path / 'golden.db')
    db.row_factory = aiosqlite.Row
    await db.execute('PRAGMA foreign_keys=ON')
    await _run_migrations(db)
    # Additive Migration auch ohne Tracking-Tabelle idempotent.
    migration = Path(__file__).parents[1] / 'migrations/105_woocommerce_sendungen_at_uva.sql'
    await db.executescript(migration.read_text())
    orders, sendungen = golden_daten()
    kunden = {}
    for order in orders:
        oid = order['number']
        kunden[order['billing']['email']] = oid
        name = 'Musterkunde' if oid == '910000028' else 'Testkunde ' + oid
        uid = 'ATU12345678' if oid == '910000036' else None
        await db.execute('INSERT INTO customer (id, name, land, ust_idnr) VALUES (?, ?, ?, ?)',
                         (oid, name, order['shipping']['country'], uid))
        await db.execute(
            "INSERT INTO customer_order_snapshot"
            " (id, customer_id, source, external_order_id, status, paid, lieferland)"
            " VALUES (?, ?, 'woocommerce', ?, 'processing', 1, ?)",
            ('s' + oid, oid, str(order['id']), order['shipping']['country']))
    await upsert_woocommerce_order_transactions(db, orders, kunden, produktregeln=REGELN,
                                               sendungen=sendungen)
    await rebuild_vat_entries(db)
    return db, orders, sendungen, kunden


@pytest.mark.asyncio
async def test_q3_golden_kennzahlen_rechnungsliste_und_excel(tmp_path):
    db, orders, sendungen, kunden = await datenbank(tmp_path)
    try:
        for lauf in range(2):
            if lauf:
                await upsert_woocommerce_order_transactions(db, orders, kunden,
                                                           produktregeln=REGELN, sendungen=sendungen)
                await rebuild_vat_entries(db)
            result = await fetch_at_uva_kennzahlen(db, Q3)
            kz = {r['kennzahl']: r for r in result['kennzahlen']}
            assert cent(kz['000']['bemessung']) == 261000
            assert cent(kz['011']['bemessung']) == 110000
            assert cent(kz['022']['bemessung']) == 151000
            assert cent(kz['022']['steuer']) == 10400
            assert cent(kz['022']['steuer_soll']) == 30200
            assert cent(kz['060']['steuer']) == 0
            liste = await fetch_at_rechnungsliste(db, Q3)
            by_nr = {b['invoice_number']: b for b in liste}
            assert set(by_nr) == {'910000025', '910000028', '910000036'}
            assert [(b['customer_name'], b['invoice_number']) for b in liste if b['kennzahl'] == '011'] == [
                ('Musterkunde', '910000028')]
            assert cent(by_nr['910000025']['netto']) == 52000
            assert cent(by_nr['910000025']['ust_amount']) == 10400
            assert cent(by_nr['910000036']['netto']) == 99000
            assert cent(by_nr['910000036']['ust_amount']) == 0
            assert cent(by_nr['910000036']['steuer_soll']) == 19800
            assert by_nr['910000036']['pruefhinweis'] == AT_BERICHTIGUNGSHINWEIS
            assert {i for b in liste for i in json.loads(b['item_ids'])} == {11, 22, 23, 32, 33}
            # 910000035 ist ein synthetischer Beleg, die DHL-Sendung 920
            # eine synthetische Bewegung ab DE: Er fehlt im AT-Paket, weil er deutsch ist, nicht weil
            # er nicht existiert.
            micro = await (await db.execute(
                'SELECT id, shipment_origin, netto, ust_amount FROM belegtransaktion'
                ' WHERE external_id=?', (sk('910000035'),))).fetchone()
            assert micro is not None
            assert (micro['shipment_origin'], cent(micro['netto']), cent(micro['ust_amount'])) == (
                'DE', 20000, 4000)
            bewegung = await (await db.execute(
                'SELECT herkunft, sendung_id, date_sent FROM woocommerce_warenbewegung'
                ' WHERE belegtransaktion_id=?', (micro['id'],))).fetchall()
            assert [tuple(b) for b in bewegung] == [('DE', 920, '2026-09-12')]
            assert micro['id'] not in {b['id'] for b in liste}
            assert sum(cent(b['netto']) for b in liste) == cent(kz['000']['bemessung'])
            assert sum(cent(b['ust_amount']) for b in liste) == cent(kz['000']['steuer']) == 10400
            assert sum(cent(b['steuer_soll']) for b in liste) == cent(kz['000']['steuer_soll']) == 30200

        paket = await build_tax_package_bundle(
            db, package_type='at_uva', period_year=2026, period_kind='quartal',
            period_index=3, confirmed=True)
        with zipfile.ZipFile(io.BytesIO(paket.zip_bytes)) as archiv:
            dateien = archiv.namelist()
            zusammenfassung = next(n for n in dateien if '/AT_00_' in n)
            rechnungen = next(n for n in dateien if '/AT_01_' in n)
            paket_summary = openpyxl.load_workbook(io.BytesIO(archiv.read(zusammenfassung))).active
            paket_liste = openpyxl.load_workbook(io.BytesIO(archiv.read(rechnungen))).active
            assert next(r[2] for r in paket_summary.iter_rows(values_only=True)
                        if r[0] == 'Kz.000') == 2610.00
            assert sum(cent(r[5]) for r in paket_liste.iter_rows(values_only=True)
                       if r[1] == 'Ausgangsrechnung') == 261000
        summary = openpyxl.load_workbook(io.BytesIO(
            _at_monolith_summary_xlsx_bytes('2026-Q3', 'Q3/2026', result['kennzahlen']))).active
        rows = {r[0]: r for r in summary.iter_rows(values_only=True)}
        assert rows['Kz.011'][2:4] == (1100.00, 0)
        assert rows['Kz.022'][2:6] == (1510.00, 104, 2, 302.00)
        assert rows['Kz.060'][3] == 0
        invoices = openpyxl.load_workbook(io.BytesIO(
            _at_monolith_invoice_list_xlsx_bytes('2026-Q3', liste, []))).active
        rows = list(invoices.iter_rows(values_only=True))
        ausgang = [r for r in rows if r[1] == 'Ausgangsrechnung']
        assert sum(cent(r[5]) for r in ausgang) == 261000
        assert sum(cent(r[6]) for r in ausgang) == 10400
        assert sum(cent(r[12]) for r in ausgang) == 30200
        assert next(r[13] for r in ausgang if r[2] == '910000036') == AT_BERICHTIGUNGSHINWEIS
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_versanddatum_statt_rechnungsdatum_und_fehlendes_datum(tmp_path):
    db, orders, sendungen, kunden = await datenbank(tmp_path)
    try:
        sendungen[sk('910000028')][1]['data']['date_sent'] = '2026-10-01T00:00:00'
        sendungen[sk('910000036')][0]['data']['date_sent'] = None
        await _sendungen_speichern(db, orders, REGELN, sendungen)
        await rebuild_vat_entries(db)
        q3 = await fetch_at_rechnungsliste(db, Q3)
        assert [b['invoice_number'] for b in q3] == ['910000025']
        q4 = await fetch_at_rechnungsliste(db, ('2026-10-01', '2027-01-01'))
        assert [(b['invoice_number'], cent(b['netto'])) for b in q4] == [('910000028', 110000)]
        hinweis = await (await db.execute(
            'SELECT pruefhinweis FROM woocommerce_warenbewegung WHERE sendung_id=925')).fetchone()
        assert 'Versanddatum fehlt' in hinweis[0]
    finally:
        await db.close()


def test_versand_anteilig_ohne_palette_und_at_sendung_trotz_offener_de_sendung():
    order = bestellung('1', 'AT', '2026-09-01', [
        position(1, 2, 'AT-Testposition', '100.00', '20.00'),
        position(2, 3, 'DE-Testposition', '300.00', '60.00')], '10.01', '2.00')
    sendungen, fehler = datierte_sendungen([
        sendung(1, '1', '2026-09-30', 'dachser', 1), sendung(2, '1', None, 'dhl', 2)])
    assert not fehler
    teile = warenbewegungen(order, REGELN, sendungen)
    assert teile[0]['netto_cent'] == 10250
    assert teile[0]['steuer_cent'] == 2050
    assert teile[0]['pruefhinweis'] == ''
    assert teile[1]['netto_cent'] == 30751
    assert 'Versanddatum fehlt' in teile[1]['pruefhinweis']


@pytest.mark.asyncio
async def test_jahresfenster_gepruefte_herkunft_und_nicht_abgefragte_sendungen(tmp_path):
    db, orders, sendungen, kunden = await datenbank(tmp_path)
    try:
        await db.execute("UPDATE belegtransaktion SET shipment_origin_state='verified'"
                         " WHERE invoice_number='910000025'")
        await _sendungen_speichern(db, orders, REGELN, sendungen)
        await upsert_woocommerce_order_transactions(db, orders, kunden, produktregeln=REGELN)
        await rebuild_vat_entries(db)
        for window in (Q3, ('2026-01-01', '2027-01-01'), None):
            kz = {r['kennzahl']: r for r in (await fetch_at_uva_kennzahlen(db, window))['kennzahlen']}
            assert cent(kz['000']['bemessung']) == 261000
            assert cent(kz['022']['steuer']) == 10400
            assert cent(kz['022']['steuer_soll']) == 30200
    finally:
        await db.close()
