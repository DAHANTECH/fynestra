"""Tests fuer den DATEV-Soll-Ist-Abgleich (read-only Report).

Deckt den reinen Match-Kern (Eimer-Logik inkl. Netto-Falle, invoice-Normalisierung,
amount-NULL/Vorzeichen) sowie den API-Smoke gegen eine Temp-DB ab.
"""

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_v2_db
from app.main import app
from app.services.datev_abgleich_matcher import (
    AppBeleg,
    DatevRow,
    build_datev_abgleich,
)


def _app(id_, inv, brutto, netto, date, cls='rechnungseingang', src='vision', has=False):
    return AppBeleg(id_, inv, brutto, netto, date, cls, src, 'desc', has)


# --------------------------- reiner Matcher ---------------------------

def test_invoice_match_normalisiert():
    """Rechnungsnummer matcht trotz Leerzeichen/Bindestrich/Case-Unterschied."""
    r = build_datev_abgleich(
        [_app('a', 'RE-100 ', 119.0, 100.0, '2026-01-05')],
        [DatevRow('re100', 999.0, '2020-01-01')],  # Betrag/Datum egal, Nummer matcht
    )
    assert r.summary.in_datev == 1
    assert r.summary.fehlt == 0


def test_betrag_plus_datum_eindeutig_ist_in_datev():
    r = build_datev_abgleich(
        [_app('b', None, 50.0, 50.0, '2026-01-06')],
        [DatevRow(None, 50.0, '2026-01-06')],
    )
    assert r.summary.in_datev == 1


def test_betrag_mehrdeutig_ist_wahrscheinlich_nicht_fehlt():
    """Betrag belegt, aber >1 DATEV-Zeile + kein eindeutiges Datum -> wahrscheinlich."""
    r = build_datev_abgleich(
        [_app('c', None, 200.0, 200.0, '2026-01-07')],
        [DatevRow(None, 200.0, '2026-01-01'), DatevRow(None, 200.0, '2026-01-02')],
    )
    assert r.summary.wahrscheinlich == 1
    assert r.summary.fehlt == 0


def test_kein_treffer_ist_fehlt():
    r = build_datev_abgleich(
        [_app('d', None, 999.0, 999.0, '2026-01-08', has=True)],
        [DatevRow(None, 1.0, '2026-01-08')],
    )
    assert r.summary.fehlt == 1
    assert [i.id for i in r.fehlt_items] == ['d']
    assert r.fehlt_items[0].has_beleg is True


def test_netto_falle_wird_als_in_datev_erkannt():
    """DATEV speichert amount teils netto: brutto 107,10 liegt als netto 90,00 in DATEV."""
    r = build_datev_abgleich(
        [_app('e', None, 107.10, 90.0, '2026-01-09')],
        [DatevRow(None, 90.0, '2026-01-09')],
    )
    assert r.summary.in_datev == 1
    assert r.summary.fehlt == 0


def test_amount_null_und_negativ():
    """amount=NULL zaehlt als 'ohne Betrag' (nicht matchbar); negativer Betrag matcht via abs()."""
    r = build_datev_abgleich(
        [_app('f', None, 75.0, 75.0, '2026-01-10')],
        [DatevRow(None, None, ''), DatevRow(None, -75.0, '2026-01-10')],
    )
    assert r.datev_rows_ohne_betrag == 1
    assert r.summary.in_datev == 1  # -75 via abs -> eindeutig + Datum


def test_null_betrag_app_landet_nicht_im_index():
    """App-Beleg ohne brutto wuerde gar nicht geladen (Repo filtert brutto>0); der Matcher
    behandelt None robust und wirft nicht."""
    r = build_datev_abgleich(
        [_app('g', None, None, None, '2026-01-11')],
        [DatevRow(None, 50.0, '2026-01-11')],
    )
    assert r.summary.fehlt == 1  # kein Betrag -> kein Treffer


def test_nullfaelle_leere_listen():
    r = build_datev_abgleich([], [])
    assert r.summary.total == 0
    assert r.fehlt_items == []


# --------------------------- API-Smoke (Temp-DB) ---------------------------

_SCHEMA = """
CREATE TABLE belegtransaktion (
  id TEXT PRIMARY KEY,
  invoice_number TEXT,
  brutto REAL,
  netto REAL,
  date TEXT,
  month INTEGER,
  year INTEGER,
  beleg_classification TEXT,
  source TEXT,
  description TEXT,
  beleg_path TEXT,
  is_cancelled INTEGER DEFAULT 0,
  external_id TEXT,
  teil TEXT
);
CREATE TABLE datev_document_export_row (
  id TEXT PRIMARY KEY,
  beleg_id TEXT NOT NULL DEFAULT '',
  invoice_number TEXT NOT NULL DEFAULT '',
  amount REAL,
  invoice_date TEXT,
  source_id TEXT
);
CREATE TABLE datev_import_source (
  id TEXT PRIMARY KEY,
  imported_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(_SCHEMA)
    # belegpflichtige App-Belege im Zielmonat 2026-01
    await db.executemany(
        """INSERT INTO belegtransaktion
           (id, invoice_number, brutto, netto, date, month, year,
            beleg_classification, source, description, beleg_path, is_cancelled)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        [
            ('b1', 'RE-1', 119.0, 100.0, '2026-01-05', 1, 2026, 'rechnungseingang', 'lexoffice', 'x', '/p/b1.pdf', 0),
            ('b2', None, 999.0, 999.0, '2026-01-06', 1, 2026, 'rechnungsausgang', 'vision', 'y', None, 0),
            ('b3', None, 50.0, 50.0, '2026-02-05', 2, 2026, 'rechnungseingang', 'vision', 'z', None, 0),  # anderer Monat
            ('b4', None, 30.0, 30.0, '2026-01-07', 1, 2026, 'sonstige', 'vision', 'gebuehr', None, 0),     # nicht belegpflichtig
            ('b5', None, 0.0, 0.0, '2026-01-08', 1, 2026, 'rechnungseingang', 'vision', 'null', None, 0),  # brutto 0 -> raus
            ('b6', None, 777.0, 777.0, '2026-01-09', 1, 2026, 'rechnungseingang', 'vision', 'storno', None, 1),  # storniert -> raus
            ('b7', None, -88.0, -88.0, '2026-01-10', 1, 2026, 'rechnungsausgang', 'vision', 'gutschrift', None, 0),  # Gutschrift -> rein, fehlt
        ],
    )
    await db.executemany(
        'INSERT INTO datev_document_export_row (id, beleg_id, invoice_number, amount, invoice_date) VALUES (?,?,?,?,?)',
        [('d1', 'BID-1', 'RE1', 500.0, '2020-01-01')],  # matcht b1 ueber Nummer; b2 (999) fehlt
    )
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_api_datev_abgleich_smoke():
    db = await _setup_db()

    async def _override():
        yield db

    app.dependency_overrides[get_v2_db] = _override
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            resp = await client.get('/api/tax-report/datev-abgleich', params={'year': 2026, 'month': 1})
        assert resp.status_code == 200
        data = resp.json()
        # b1 (in_datev via Nummer), b2 + b7-Gutschrift (fehlt). b3 anderer Monat, b4 sonstige,
        # b5 brutto 0 (raus), b6 storniert (raus).
        assert data['summary']['total'] == 3
        assert data['summary']['in_datev'] == 1
        assert data['summary']['fehlt'] == 2
        fehlt_ids = {i['id'] for i in data['fehlt_items']}
        assert fehlt_ids == {'b2', 'b7'}  # Gutschrift b7 (negativer brutto) wird mitgeprueft
        assert data['datev_rows_total'] == 1
    finally:
        app.dependency_overrides.pop(get_v2_db, None)
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('datev_nummer, datev_datum, erwartet', [
    ('', '2026-08-14', 'in_datev'),         # Gesamtbetrag und Datum
    ('RE-9', '2020-01-01', 'in_datev'),     # Rechnungsnummer
    ('', '2020-01-01', 'wahrscheinlich'),   # nur der Gesamtbetrag
])
async def test_teilbelege_einer_rechnung_gehen_als_eine_gruppe_in_den_abgleich(
        datev_nummer, datev_datum, erwartet):
    # Eine Bestellung, zwei Herkünfte (Migration 104): DE 120,00 und AT 6.300,00 mit derselben
    # Rechnungsnummer. DATEV kennt eine Rechnung über 6.420,00. Einzeln fände kein Teilbetrag
    # die Summe, und die Nummer allein bestätigte beide Teile ohne Betrag.
    from app.repositories.datev_abgleich_repo import fetch_datev_abgleich
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(_SCHEMA)
    await db.executemany(
        """INSERT INTO belegtransaktion
           (id, invoice_number, brutto, netto, date, month, year, beleg_classification, source,
            description, beleg_path, is_cancelled, external_id, teil)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        [('wc_order_9', 'RE-9', 6300.00, 6300.00, '2026-08-14', 8, 2026, 'rechnungsausgang',
          'woocommerce', 'WooCommerce Bestellung 9', '/p/re9.pdf', 0, '9', 'AT'),
         ('wc_order_9_teil_de', 'RE-9', 120.00, 120.00, '2026-08-14', 8, 2026, 'rechnungsausgang',
          'woocommerce', 'WooCommerce Bestellung 9', None, 0, '9', 'DE')])
    await db.execute('INSERT INTO datev_document_export_row (id, beleg_id, invoice_number, amount,'
                     " invoice_date) VALUES ('d9', 'B9', ?, 6420.00, ?)", (datev_nummer, datev_datum))
    await db.commit()
    try:
        ergebnis = await fetch_datev_abgleich(db, 2026, 8)
    finally:
        await db.close()
    assert ergebnis.summary.total == 1
    assert (ergebnis.summary.in_datev, ergebnis.summary.wahrscheinlich) == (
        (1, 0) if erwartet == 'in_datev' else (0, 1))
    assert ergebnis.fehlt_items == []


@pytest.mark.asyncio
async def test_api_datev_abgleich_month_validierung():
    db = await _setup_db()

    async def _override():
        yield db

    app.dependency_overrides[get_v2_db] = _override
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            resp = await client.get('/api/tax-report/datev-abgleich', params={'year': 2026, 'month': 13})
        assert resp.status_code == 422  # month > 12
    finally:
        app.dependency_overrides.pop(get_v2_db, None)
        await db.close()


@pytest.mark.asyncio
async def test_api_dedup_mehrere_snapshots_zaehlt_beleg_einmal():
    """Codex-P2: derselbe DATEV-Beleg in mehreren Export-Snapshots (gleiche beleg_id) darf den
    Match-Index nur EINMAL fuellen - sonst rutscht ein eindeutiger Betrag+Datum-Treffer
    faelschlich von 'in_datev' nach 'wahrscheinlich'."""
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(_SCHEMA)
    await db.execute(
        """INSERT INTO belegtransaktion (id, invoice_number, brutto, netto, date, month, year,
           beleg_classification, source, description, beleg_path, is_cancelled)
           VALUES ('x', NULL, 250.0, 250.0, '2026-03-04', 3, 2026, 'rechnungseingang', 'vision', 'd', NULL, 0)""",
    )
    # Derselbe Beleg (beleg_id BID-9, Betrag 250, Datum 2026-03-04) in ZWEI Snapshots:
    await db.executemany(
        'INSERT INTO datev_document_export_row (id, beleg_id, invoice_number, amount, invoice_date) VALUES (?,?,?,?,?)',
        [
            ('s1', 'BID-9', '', 250.0, '2026-03-04'),  # Vollexport
            ('s2', 'BID-9', '', 250.0, '2026-03-04'),  # Teilexport - gleiche beleg_id
        ],
    )
    await db.commit()

    async def _override():
        yield db

    app.dependency_overrides[get_v2_db] = _override
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            resp = await client.get('/api/tax-report/datev-abgleich', params={'year': 2026, 'month': 3})
        data = resp.json()
        assert data['summary']['in_datev'] == 1, data['summary']  # eindeutig, NICHT wahrscheinlich
        assert data['summary']['wahrscheinlich'] == 0, data['summary']
        assert data['datev_rows_total'] == 1  # dedupliziert auf 1 Beleg
    finally:
        app.dependency_overrides.pop(get_v2_db, None)
        await db.close()


@pytest.mark.asyncio
async def test_api_frischester_schnappschuss_gilt_je_beleg():
    """Codex Runde 5: Steht ein Beleg im alten Drive-Schnappschuss ohne Rechnungsdaten und im
    rollierenden Export aus dem Datenort vollständig, gilt der Export - nicht eine beliebige Zeile."""
    from app.services.datev_root_import import DATEV_ROOT_BELEGE_SOURCE_ID

    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(_SCHEMA)
    await db.execute(
        """INSERT INTO belegtransaktion (id, invoice_number, brutto, netto, date, month, year,
           beleg_classification, source, description, beleg_path, is_cancelled)
           VALUES ('x', 'RE-77', 123.45, 103.74, '2026-03-10', 3, 2026, 'rechnungseingang', 'vision', 'd', NULL, 0)""",
    )
    await db.executemany(
        'INSERT INTO datev_import_source (id, imported_at) VALUES (?, ?)',
        [(DATEV_ROOT_BELEGE_SOURCE_ID, '2026-01-01 00:00:00'), ('drive-alt', '2026-06-22 10:00:00')],
    )
    # Export zuerst eingefügt: weder Einfügereihenfolge noch Importzeit dürfen den Altstand wählen.
    await db.executemany(
        'INSERT INTO datev_document_export_row (id, beleg_id, invoice_number, amount, invoice_date, source_id)'
        ' VALUES (?,?,?,?,?,?)',
        [
            ('neu', 'BID-7', 'RE-77', 123.45, '2026-03-10', DATEV_ROOT_BELEGE_SOURCE_ID),
            ('alt', 'BID-7', '', None, '', 'drive-alt'),
        ],
    )
    await db.commit()

    async def _override():
        yield db

    app.dependency_overrides[get_v2_db] = _override
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            resp = await client.get('/api/tax-report/datev-abgleich', params={'year': 2026, 'month': 3})
        data = resp.json()
        assert data['summary']['in_datev'] == 1, data['summary']
        assert data['datev_rows_total'] == 1
    finally:
        app.dependency_overrides.pop(get_v2_db, None)
        await db.close()
