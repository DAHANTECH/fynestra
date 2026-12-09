"""Tests der Migration 104 (Teilbelege, Plan Versandherkunft Abschnitt 9) am echten Schema.

Die Datenbank entsteht über den Migrationslauf der App. Erfunden sind sämtliche
IDs, Beträge und Geschäftsvorgänge; geprüft werden Summen- und Herkunftsinvarianten.
"""

import asyncio
import sqlite3

import aiosqlite
import pytest

from app.core.database import _run_migrations

BESTELLSUMME = 642000


def _migrierte_db(pfad) -> sqlite3.Connection:
    async def _lauf():
        async with aiosqlite.connect(pfad) as db:
            await _run_migrations(db)
    asyncio.run(_lauf())
    con = sqlite3.connect(pfad)
    con.isolation_level = None
    con.execute("INSERT INTO customer (id, name) VALUES ('kunde-ch', 'Kunde CH')")
    return con


def _aufteilung(con, teil, netto_cent, rest, bestellsumme=BESTELLSUMME, bestellung='9001'):
    con.execute(
        "INSERT INTO beleg_aufteilung (source, external_id, teil, sendungs_ids, item_ids, rest,"
        " netto_cent, steuer_cent, quelle, zustand, bestell_netto_cent, bestell_steuer_cent)"
        " VALUES ('woocommerce', ?, ?, '[]', '[]', ?, ?, 0, 'sendung', 'resolved', ?, 0)",
        (bestellung, teil, rest, netto_cent, bestellsumme))


def _beleg(con, beleg_id, teil, netto, herkunft=None, bestellung='9001'):
    con.execute(
        "INSERT INTO belegtransaktion (id, type, customer_id, date, month, year, brutto, netto,"
        " ust_amount, source, external_id, teil, shipment_origin, shipment_origin_state)"
        " VALUES (?, 'income', 'kunde-ch', '2026-08-14', 8, 2026, ?, ?, 0, 'woocommerce', ?, ?,"
        " ?, ?)",
        (beleg_id, netto, netto, bestellung, teil, herkunft if herkunft else teil,
         'resolved' if (herkunft or teil) else 'unresolved'))


@pytest.fixture
def con(tmp_path):
    verbindung = _migrierte_db(tmp_path / 'fynestra.db')
    yield verbindung
    verbindung.close()


def _vollständig_aufgeteilt(con):
    _aufteilung(con, 'AT', 630000, 1)
    _aufteilung(con, 'DE', 12000, 0)
    _beleg(con, 'wc_order_9001', 'AT', 6300.00)
    _beleg(con, 'wc_order_9001_teil_de', 'DE', 120.00)


def test_zwei_teile_mit_der_bestellsumme_werden_angenommen(con):
    _vollständig_aufgeteilt(con)
    summe = con.execute("SELECT SUM(netto), COUNT(*) FROM belegtransaktion"
                        " WHERE external_id = '9001'").fetchone()
    assert (round(summe[0], 2), summe[1]) == (6420.00, 2)


def test_summe_der_teile_muss_die_bestellsumme_auf_den_cent_treffen(con):
    _aufteilung(con, 'AT', 630000, 1)
    _aufteilung(con, 'DE', 12001, 0)   # ein Cent zu viel
    _beleg(con, 'wc_order_9001', 'AT', 6300.00)
    with pytest.raises(sqlite3.IntegrityError, match='Summe der Teilbelege'):
        _beleg(con, 'wc_order_9001_teil_de', 'DE', 120.01)


def test_teilbeleg_braucht_seine_aufteilung_mit_gleichem_betrag(con):
    _aufteilung(con, 'AT', 630000, 1)
    with pytest.raises(sqlite3.IntegrityError, match='ohne passende Aufteilung'):
        _beleg(con, 'wc_order_9001', 'AT', 6299.00)
    with pytest.raises(sqlite3.IntegrityError, match='ohne passende Aufteilung'):
        _beleg(con, 'wc_order_9001_teil_de', 'DE', 120.00)


def test_herkunft_eines_teilbelegs_ist_sein_teil(con):
    _aufteilung(con, 'DE', 12000, 0)
    with pytest.raises(sqlite3.IntegrityError, match='Herkunft muss dem Teil entsprechen'):
        _beleg(con, 'wc_order_9001_teil_de', 'DE', 120.00, herkunft='AT')


def test_ungeteilter_beleg_und_teilbelege_schliessen_sich_aus(con):
    _vollständig_aufgeteilt(con)
    with pytest.raises(sqlite3.IntegrityError):
        _beleg(con, 'wc_order_9001_alt', None, 6420.00)


def test_teilbeleg_neben_einem_ungeteilten_beleg_scheitert(con):
    _beleg(con, 'wc_order_9001', None, 6420.00)
    _aufteilung(con, 'AT', 630000, 1)
    _aufteilung(con, 'DE', 12000, 0)
    with pytest.raises(sqlite3.IntegrityError, match='zugleich'):
        _beleg(con, 'wc_order_9001_teil_de', 'DE', 120.00)


def test_eindeutiger_index_je_bestellung_und_teil(con):
    _beleg(con, 'wc_order_9002', None, 10.0, bestellung='9002')
    with pytest.raises(sqlite3.IntegrityError, match='UNIQUE'):
        _beleg(con, 'wc_order_9002_doppelt', None, 10.0, bestellung='9002')


def test_teilbetrag_lässt_sich_nicht_einzeln_ändern(con):
    _vollständig_aufgeteilt(con)
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("UPDATE belegtransaktion SET netto = 119.99 WHERE id = 'wc_order_9001_teil_de'")


def test_teilbeleg_wird_nie_wieder_ungeteilt(con):
    _vollständig_aufgeteilt(con)
    with pytest.raises(sqlite3.IntegrityError, match='zurückverwandeln'):
        con.execute("UPDATE belegtransaktion SET teil = NULL WHERE id = 'wc_order_9001_teil_de'")


def test_at_teil_trägt_keine_deutsche_steuerkennzeichnung(con):
    # Trigger 098 gilt je Zeile und damit je Teil.
    con.execute("INSERT OR IGNORE INTO tax_rate (id, label, country, rate, treatment, valid_from)"
                " VALUES ('tr-de-ausfuhr', 'Ausfuhr', 'DE', 0.0, 'ausfuhr', '2020-01-01')")
    _vollständig_aufgeteilt(con)
    with pytest.raises(sqlite3.IntegrityError, match='doppelte Steuerwahrheit'):
        con.execute("UPDATE belegtransaktion SET tax_rate_id = 'tr-de-ausfuhr'"
                    " WHERE id = 'wc_order_9001'")
    con.execute("UPDATE belegtransaktion SET tax_rate_id = 'tr-de-ausfuhr'"
                " WHERE id = 'wc_order_9001_teil_de'")


def test_aufteilung_ist_unveränderlich_bis_auf_den_zustand(con):
    _vollständig_aufgeteilt(con)
    with pytest.raises(sqlite3.IntegrityError, match='unveränderlich'):
        con.execute("UPDATE beleg_aufteilung SET netto_cent = 1 WHERE teil = 'DE'")
    con.execute("UPDATE beleg_aufteilung SET zustand = 'verified' WHERE teil = 'DE'")
    with pytest.raises(sqlite3.IntegrityError, match='nicht löschen'):
        con.execute("DELETE FROM beleg_aufteilung WHERE teil = 'DE'")


def test_aufteilung_regeln_beim_anlegen(con):
    _aufteilung(con, 'AT', 630000, 1)
    with pytest.raises(sqlite3.IntegrityError, match='dieselbe Bestellsumme'):
        _aufteilung(con, 'DE', 12000, 0, bestellsumme=BESTELLSUMME + 1)
    with pytest.raises(sqlite3.IntegrityError, match='nur ein Teil trägt den Rest'):
        _aufteilung(con, 'DE', 12000, 1)
    _aufteilung(con, 'DE', 12000, 0)
    _beleg(con, 'wc_order_9001', 'AT', 6300.00)
    _beleg(con, 'wc_order_9001_teil_de', 'DE', 120.00)
    # Stehen die Teilbelege, ist die Aufteilung abgeschlossen; der Trigger greift vor dem
    # Primärschlüssel.
    with pytest.raises(sqlite3.IntegrityError, match='abgeschlossen'):
        _aufteilung(con, 'DE', 0, 0)


def test_teilbeleg_lässt_sich_nicht_löschen(con):
    _vollständig_aufgeteilt(con)
    with pytest.raises(sqlite3.IntegrityError, match='nicht löschen'):
        con.execute("DELETE FROM belegtransaktion WHERE id = 'wc_order_9001'")
    assert con.execute("SELECT COUNT(*) FROM belegtransaktion"
                       " WHERE external_id = '9001'").fetchone()[0] == 2


def test_storno_trifft_alle_teile_und_hält_die_summe(con):
    _vollständig_aufgeteilt(con)
    con.execute("UPDATE belegtransaktion SET is_cancelled = 1 WHERE external_id = '9001'")
    assert con.execute("SELECT SUM(is_cancelled) FROM belegtransaktion"
                       " WHERE external_id = '9001'").fetchone()[0] == 2


def test_migration_läuft_ein_zweites_mal_ohne_fehler(tmp_path):
    pfad = tmp_path / 'zweimal.db'
    _migrierte_db(pfad).close()

    async def _nochmal():
        async with aiosqlite.connect(pfad) as db:
            await db.execute("DELETE FROM _migrations WHERE name LIKE '104%'")
            await db.commit()
            await _run_migrations(db)
    asyncio.run(_nochmal())
    con = sqlite3.connect(pfad)
    try:
        assert con.execute("SELECT COUNT(*) FROM _migrations WHERE name LIKE '104%'").fetchone()[0] == 1
    finally:
        con.close()
