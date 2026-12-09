"""Regressionstests zu den Review-Befunden des AT-Pakets Q3/2026.

Jeder Test gehört zu einem Befund des Reviews (Nummer im Namen) und war vor dem Fix rot.
Nur temporäre Datenbanken, kein Netz, keine echten Daten. Die Testdaten kommen aus dem
Golden-Test (`bestellung`, `position`, `sendung`, `golden_daten`).
"""
import json
from pathlib import Path

import aiosqlite
import pytest

from app.core.database import _run_migrations
from app.repositories.tax_report_repo import (
    fetch_at_sendungs_prueffaelle, fetch_at_uva_kennzahlen, fetch_belegliste,
    fetch_unklassifizierte_ausgangsumsaetze,
)
from app.services.vat_ledger import rebuild_vat_entries
from app.services import woocommerce_customer_sync as sync_modul
from app.services.woocommerce_customer_sync import (
    _sendungen_speichern, upsert_woocommerce_order_transactions,
)
from app.services.woocommerce_shipment_origin import (
    AT_SENDUNG_AB, braucht_sendungen, sendungen_lesen, sendungsbezug_gilt, warenbewegungen,
    datierte_sendungen,
)
from test_at_uva_q3_2026_golden import (  # noqa: F401  (kein_netz ist eine autouse-Fixture)
    Q3, REGELN, bestellung, cent, golden_daten, kein_netz, position, sendung, sk,
)

Q2 = ('2026-04-01', '2026-07-01')


async def neue_db(tmp_path, orders, status='completed'):
    db = await aiosqlite.connect(tmp_path / 'fix.db')
    db.row_factory = aiosqlite.Row
    await db.execute('PRAGMA foreign_keys=ON')
    await _run_migrations(db)
    kunden = {}
    for o in orders:
        nummer = o['number']
        o['status'] = status
        kunden[o['billing']['email']] = nummer
        await db.execute('INSERT INTO customer (id, name, land) VALUES (?, ?, ?)',
                         (nummer, 'Kunde ' + nummer, o['shipping']['country']))
        await db.execute(
            "INSERT INTO customer_order_snapshot"
            " (id, customer_id, source, external_order_id, status, paid, lieferland)"
            " VALUES (?, ?, 'woocommerce', ?, ?, 1, ?)",
            ('s' + nummer, nummer, str(o['id']), status, o['shipping']['country']))
    return db, kunden


async def kennzahlen(db, window):
    return {r['kennzahl']: r for r in (await fetch_at_uva_kennzahlen(db, window))['kennzahlen']}


# ---------------------------------------------------------------- Kriterium (Entscheidung A)

def test_sendungsbezug_kriterium_grenzen():
    assert sendungsbezug_gilt('2026-06-30') is False
    assert sendungsbezug_gilt('2026-07-01') is True
    assert sendungsbezug_gilt('2026-07-01T10:00:00') is True
    assert sendungsbezug_gilt(None) is False
    assert sendungsbezug_gilt('') is False
    assert sendungsbezug_gilt('unlesbar') is False


def test_stichtag_steht_nur_einmal_als_literal_im_produktivcode():
    app = Path(__file__).parents[1] / 'app'
    treffer = [p.relative_to(app).as_posix() for p in app.rglob('*.py')
               if AT_SENDUNG_AB in p.read_text(encoding='utf-8')]
    assert treffer == ['services/woocommerce_shipment_origin.py']


# ---------------------------------------------------------------- Befund 1

def test_befund1_vorkasse_juni_erstellt_juli_bezahlt_braucht_sendungen():
    o = bestellung('910000019', 'AT', '2026-06-29',
                   [position(1, 1, 'Beispielprodukt A', '100.00', '20.00')], '0.00', '0.00')
    o['date_paid'] = '2026-07-02T09:00:00'
    assert braucht_sendungen(o, REGELN) is True


def test_befund1_obermenge_jedes_der_daten_zaehlt_und_vor_juli_nicht():
    positionen = [position(1, 1, 'Beispielprodukt A', '100.00', '20.00')]
    spaet = bestellung('910000020', 'AT', '2026-06-29', positionen, '0.00', '0.00')
    spaet['date_completed'] = '2026-07-03T09:00:00'
    assert braucht_sendungen(spaet, REGELN) is True
    frueh = bestellung('910000021', 'AT', '2026-06-29', positionen, '0.00', '0.00')
    frueh['date_paid'] = '2026-06-30T09:00:00'
    assert braucht_sendungen(frueh, REGELN) is False


@pytest.mark.asyncio
async def test_befund1_vorkasse_ueber_die_monatsgrenze_zaehlt_im_quartal_des_versands(tmp_path):
    o = bestellung('910000019', 'AT', '2026-06-29',
                   [position(1, 1, 'Beispielprodukt A', '100.00', '20.00')], '0.00', '0.00')
    o['date_paid'] = '2026-07-02T09:00:00'
    sd = {sk('910000019'): [sendung(701, '910000019', '2026-07-05', 'dachser', 1)]}
    db, kunden = await neue_db(tmp_path, [o])
    try:
        await upsert_woocommerce_order_transactions(db, [o], kunden, produktregeln=REGELN,
                                                   sendungen=sd)
        await rebuild_vat_entries(db)
        kz = await kennzahlen(db, Q3)
        assert (cent(kz['022']['bemessung']), cent(kz['022']['steuer'])) == (10000, 2000)
        assert cent((await kennzahlen(db, Q2))['022']['bemessung']) == 0
    finally:
        await db.close()


# ---------------------------------------------------------------- Befund 2 (Entscheidung C)

@pytest.mark.asyncio
async def test_befund2_teilversand_ueber_quartalsgrenze_verliert_nichts(tmp_path):
    o = bestellung('910000018', 'AT', '2026-06-20', [
        position(51, 1, 'A', '1000.00', '200.00'), position(52, 1, 'B', '500.00', '100.00')],
        '0.00', '0.00')
    sd = {sk('910000018'): [sendung(701, '910000018', '2026-06-28', 'dachser', 51),
                            sendung(702, '910000018', '2026-07-03', 'dachser', 52)]}
    db, kunden = await neue_db(tmp_path, [o])
    try:
        await upsert_woocommerce_order_transactions(db, [o], kunden, produktregeln=REGELN,
                                                   sendungen=sd)
        await rebuild_vat_entries(db)
        q2, q3 = await kennzahlen(db, Q2), await kennzahlen(db, Q3)
        # Wie auf main: der Beleg vom 20.06. gehört vollständig zu Q2.
        assert (cent(q2['022']['bemessung']), cent(q2['022']['steuer'])) == (150000, 30000)
        assert cent(q3['022']['bemessung']) == 0
        assert (await (await db.execute(
            'SELECT count(*) FROM woocommerce_warenbewegung')).fetchone())[0] == 0
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_befund2_historische_quartale_aendern_sich_durch_den_import_nicht(tmp_path):
    o = bestellung('910000018', 'AT', '2026-06-20', [
        position(51, 1, 'A', '1000.00', '200.00')], '0.00', '0.00')
    sd = {sk('910000018'): [sendung(701, '910000018', '2026-07-03', 'dachser', 51)]}
    db, kunden = await neue_db(tmp_path, [o])
    try:
        await upsert_woocommerce_order_transactions(db, [o], kunden, produktregeln=REGELN)
        await rebuild_vat_entries(db)
        vorher = {kz: tuple(r.values()) if hasattr(r, 'values') else tuple(r)
                  for kz, r in (await kennzahlen(db, Q2)).items()}
        await upsert_woocommerce_order_transactions(db, [o], kunden, produktregeln=REGELN,
                                                   sendungen=sd)
        await rebuild_vat_entries(db)
        nachher = {kz: tuple(r.values()) if hasattr(r, 'values') else tuple(r)
                   for kz, r in (await kennzahlen(db, Q2)).items()}
        assert vorher == nachher
        assert cent((await kennzahlen(db, Q2))['022']['bemessung']) == 100000
    finally:
        await db.close()


# ---------------------------------------------------------------- Befund 3 (Entscheidung D)

DE_MESSWERT_MAIN = {'count': 2, 'teilmengen': ['drittland', 'eu_ohne_ust']}


@pytest.mark.asyncio
@pytest.mark.parametrize('lauf', ['sendungsimport_nie_gelaufen', 'sync_ohne_antworten'])
async def test_befund3_ohne_sendungsdaten_aendert_sich_die_de_seite_nicht(
        tmp_path, monkeypatch, lauf):
    """Golden-Bestellungen als completed, keine importierten Sendungen. Main misst für Q3
    zwei unklassifizierte Posten (drittland, eu_ohne_ust); der AT-Posten kam nie dazu."""
    orders = golden_daten()[0][:3]
    if lauf == 'sendungsimport_nie_gelaufen':
        async def nichts(*args, **kwargs):
            return None
        monkeypatch.setattr(sync_modul, '_sendungen_speichern', nichts)
    db, kunden = await neue_db(tmp_path, orders)
    try:
        await upsert_woocommerce_order_transactions(db, orders, kunden, produktregeln=REGELN)
        await rebuild_vat_entries(db)
        unklass = await fetch_unklassifizierte_ausgangsumsaetze(db, Q3)
        assert unklass['count'] == DE_MESSWERT_MAIN['count']
        assert sorted(b['teilmenge'] for b in unklass['belege']) == DE_MESSWERT_MAIN['teilmengen']
        # Die deutsche Belegliste führt den AT-Inlandsbeleg weiter im AT-Ledger, wie auf main.
        status = {b['invoice_number']: b['status']
                  for b in (await fetch_belegliste(db, Q3))['belege']}
        assert status['910000025'] == 'at_ledger'
        # AT-Seite: ohne Sendungsdaten keine Kennzahl, aber sichtbar offen.
        assert cent((await kennzahlen(db, Q3))['022']['bemessung']) == 0
        offen = await fetch_at_sendungs_prueffaelle(db, Q3)
        assert '910000025' in {f['invoice_number'] for f in offen}
    finally:
        await db.close()


# ---------------------------------------------------------------- Befund 5 (Entscheidung E)

def test_befund5_sendung_ohne_type_bleibt_unaufgeloest():
    sendungen, fehler = sendungen_lesen([{'data': {
        'id': 1, 'order_id': 5, 'status': 'shipped',
        'items': [{'order_item_id': 1, 'quantity': 1}]}}])
    assert fehler and not sendungen


# ---------------------------------------------------------------- Befund 6 (Entscheidung D)

@pytest.mark.asyncio
async def test_befund6_unbekannte_herkunft_erscheint_in_offenen_sendungen(tmp_path):
    o = bestellung('910000031', 'AT', '2026-09-01', [
        position(61, 1, 'A', '1000.00', '200.00'),
        position(62, 77, 'Unbekannt', '500.00', '100.00')], '0.00', '0.00')
    sd = {sk('910000031'): [sendung(801, '910000031', '2026-09-05', 'dachser', 61),
                            sendung(802, '910000031', '2026-09-06', 'dhl', 62)]}
    db, kunden = await neue_db(tmp_path, [o])
    try:
        await upsert_woocommerce_order_transactions(db, [o], kunden, produktregeln=REGELN,
                                                   sendungen=sd)
        await rebuild_vat_entries(db)
        offen = await fetch_at_sendungs_prueffaelle(db, Q3)
        assert any('Versandherkunft fehlt' in f['pruefhinweis'] for f in offen)
        # Ohne Teilbelege lässt sich die bekannte AT-Position nicht vom Rest trennen:
        # nichts zählt, beide Bewegungen stehen offen in der Liste.
        assert cent((await kennzahlen(db, Q3))['022']['bemessung']) == 0
        assert {f['sendung_id'] for f in offen} == {801, 802}
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_befund6_bewegung_ohne_eindeutigen_beleg_wird_nicht_verworfen(tmp_path):
    o = bestellung('910000032', 'AT', '2026-09-01', [
        position(71, 1, 'AT-Ware', '1000.00', '200.00'),
        position(72, 3, 'DE-Ware', '500.00', '100.00')], '0.00', '0.00')
    sd = {sk('910000032'): [sendung(811, '910000032', '2026-09-05', 'dachser', 71),
                            sendung(812, '910000032', '2026-09-06', 'dhl', 72)]}
    db, kunden = await neue_db(tmp_path, [o])
    try:
        await upsert_woocommerce_order_transactions(db, [o], kunden, produktregeln=REGELN,
                                                   sendungen=sd)
        teile = await (await db.execute(
            'SELECT teil FROM belegtransaktion WHERE is_cancelled=0 ORDER BY teil')).fetchall()
        assert [t[0] for t in teile] == ['AT', 'DE']  # Teilbelege stehen
        # Nachträglich taucht eine Position unbekannter Herkunft auf: kein Beleg passt.
        mit_unbekannt = dict(o, line_items=o['line_items'] + [position(73, 77, 'Neu', '10.00', '2.00')])
        antwort = sd[sk('910000032')] + [sendung(813, '910000032', '2026-09-07', 'dhl', 73)]
        await _sendungen_speichern(db, [mit_unbekannt], REGELN, {sk('910000032'): antwort})
        erwartet, _ = datierte_sendungen(antwort)
        erwartet = warenbewegungen(mit_unbekannt, REGELN, erwartet)
        gespeichert = await (await db.execute(
            'SELECT item_ids, pruefhinweis FROM woocommerce_warenbewegung')).fetchall()
        assert len(gespeichert) == len(erwartet) == 3
        unbekannt = next(g for g in gespeichert if json.loads(g['item_ids']) == [73])
        assert 'Versandherkunft fehlt' in unbekannt['pruefhinweis']
        assert 'kein eindeutiger Beleg' in unbekannt['pruefhinweis']
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_befund6_mischbeleg_ohne_teilbelege_zaehlt_nicht_und_ist_sichtbar(tmp_path):
    o = bestellung('910000033', 'AT', '2026-09-01', [
        position(1, 2, 'AT-Testposition', '100.00', '20.00'),
        position(2, 3, 'DE-Testposition', '300.00', '60.00')], '10.01', '2.00')
    sd = {sk('910000033'): [sendung(1, '910000033', '2026-09-30', 'dachser', 1),
                            sendung(2, '910000033', '2026-09-20', 'dhl', 2)]}
    db, kunden = await neue_db(tmp_path, [o])
    try:
        # Ohne Sendungsantwort bleibt es ein einziger Beleg; die Sendungen kommen danach.
        await upsert_woocommerce_order_transactions(db, [o], kunden, produktregeln=REGELN)
        assert (await (await db.execute(
            'SELECT count(*) FROM belegtransaktion')).fetchone())[0] == 1
        await _sendungen_speichern(db, [o], REGELN, sd)
        await rebuild_vat_entries(db)
        assert cent((await kennzahlen(db, Q3))['022']['bemessung']) == 0
        offen = await fetch_at_sendungs_prueffaelle(db, Q3)
        assert any('Mischbeleg ohne Teilbelege' in f['pruefhinweis'] for f in offen)
    finally:
        await db.close()


# ---------------------------------------------------------------- Befund 8

@pytest.mark.asyncio
async def test_befund8_at_nach_de_bewegung_steht_nicht_unter_offene_sendungen(tmp_path):
    # AT-Ware, Lieferung nach Deutschland: der Altpfad (Fall 3) führt sie.
    o = bestellung('910000034', 'DE', '2026-09-01', [
        position(1, 1, 'AT-Ware', '100.00', '19.00')], '0.00', '0.00')
    sd = {sk('910000034'): [sendung(1, '910000034', None, 'dachser', 1)]}
    db, kunden = await neue_db(tmp_path, [o])
    try:
        await upsert_woocommerce_order_transactions(db, [o], kunden, produktregeln={1: 'at'},
                                                   sendungen=sd)
        await rebuild_vat_entries(db)
        zeilen = await (await db.execute(
            'SELECT herkunft, lieferland, pruefhinweis FROM woocommerce_warenbewegung')).fetchall()
        assert [(z['herkunft'], z['lieferland']) for z in zeilen] == [('AT', 'DE')]
        assert await fetch_at_sendungs_prueffaelle(db, Q3) == []
    finally:
        await db.close()
