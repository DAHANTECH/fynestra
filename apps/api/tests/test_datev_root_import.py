"""Import aus dem DATEV-Datenort: Temp-DB mit allen Migrationen, Fixture-CSVs im Temp-Ordner."""
from __future__ import annotations

import asyncio
import hashlib
import sqlite3
from pathlib import Path

import aiosqlite
import pytest

from app.core.database import _run_migrations
from app.services.datev_root_import import (
    DATEV_ROOT_BELEGE_SOURCE_ID,
    build_datev_root_plan,
    import_datev_root,
)
from app.services.steuerpaket_native.rechner import _datev_crosscheck

API_ROOT = Path(__file__).resolve().parents[1]

BELEGE_HEADER = (
    '"Belegart";"Geschäftspartner-Name";"Rechnungsbetrag";"WKZ";"Rechnungs-Nr.";"Rechnungsdatum";'
    '"Konto";"Steuer in %";"Bezahlt";"Fällig ohne Skonto";"Ablageort";"Belegtyp";"Herkunft";"Buchungstext";"Beleg-ID"'
)


def _beleg(art, partner, betrag, nr, datum, typ, herkunft, guid):
    return f'"{art}";"{partner}";"{betrag}";"EUR";"{nr}";"{datum}";"";"";"";"";"Posteingang";"{typ}";"{herkunft}";"";"{guid}"'


BELEGE = [
    _beleg('R', 'Beispiel Bürobedarf GmbH', '1.190,00', 'RE-1', '02.11.2030', 'Rechnungseingang', 'a.pdf', 'GUID-A'),
    _beleg('R', 'Kunde Österreich', '250,50', 'AR-7', '15.11.2030', 'Rechnungsausgang', 'b.pdf', 'GUID-B'),
    _beleg('', '', '', '', '', 'Rechnungseingang', '20301207_EK_X_12_00-EUR.pdf', 'GUID-C'),
]

# DATEV-Kontobewegungen: A, B, zweimal derselbe echte Umsatz C am selben Tag, die Monatsgebühr
# gesplittet (8,00 + 2,00) und F am 08.12., den nur dieser Export kennt.
KONTOBEWEGUNGEN = '\n'.join([
    'Automat;Sammlerauflösung;Buchungsdatum;Valutadatum;Empfängername/Auftraggeber;IBAN/Kontonummer;BIC/BLZ;'
    'Verwendungszweck;Betrag in EUR;Notiz;Anzahl Belege;Geprüft',
    'Nein;Nein;02.11.2030;02.11.2030;Beispiel Bürobedarf;DE1;X;EREF+1SVWZ+RE-1;-1.190;;0;Nein',
    'Nein;Nein;03.11.2030;03.11.2030;Kunde;DE2;X;EREF+2SVWZ+AR-7;250,5;;0;Nein',
    'Nein;Nein;04.11.2030;04.11.2030;ABRECHNUNG KARTE;DE3;X;EREF+3SVWZ+Tankstelle;-50;;0;Nein',
    'Nein;Nein;04.11.2030;04.11.2030;ABRECHNUNG KARTE;DE3;X;EREF+3SVWZ+Tankstelle;-50;;0;Nein',
    'Nein;Nein;30.11.2030;30.11.2030;Deutsche Bank AG;DE6;X;Entgelt Kontoführung;-8,00;;0;Nein',
    'Nein;Nein;30.11.2030;30.11.2030;Deutsche Bank AG;DE6;X;Entgelt Karte;-2,00;;0;Nein',
    'Nein;Nein;07.12.2030;07.12.2030;Finanzamt;DE4;X;EREF+5SVWZ+UVA 11/2030;-1.234,50;;0;Nein',
    'Nein;Nein;07.12.2030;07.12.2030;Erika Musterfrau;DE5;X;EREF+6SVWZ+910000100;56;;0;Nein',
    'Nein;Nein;08.12.2030;08.12.2030;ABRECHNUNG KARTE;DE3;X;EREF+4SVWZ+Hotel;-12,34;;0;Nein',
])

# FYRST-Kontoumsätze (Bankformat mit Vorspann, Vorrang): A und B mit anderem Text, C zweimal,
# die Monatsgebühr in einer Zeile (10,00), neu D und E.
KONTOUMSAETZE = '\n'.join([
    'Umsätze',
    'Konto;Filial-/Kontonummer;IBAN;Währung',
    'FYRST BASE;000 0000000 00;DE00;EUR',
    '',
    '1.11.2030 - 7.12.2030',
    'Letzter Kontostand;;;;100,00;EUR',
    'Buchungstag;Wert;Umsatzart;Begünstigter / Auftraggeber;Verwendungszweck;IBAN / Kontonummer;BIC;'
    'Kundenreferenz;Mandatsreferenz;Gläubiger ID;Fremde Gebühren;Betrag;Abweichender Empfänger;'
    'Anzahl der Aufträge;Anzahl der Schecks;Soll;Haben;Währung',
    '2.11.2030;2.11.2030;SEPA;Beispiel Bürobedarf GmbH;RE-1;DE1;;;;;;-1.190;;;;-1.190;;EUR',
    '3.11.2030;3.11.2030;SEPA;Kunde;AR-7;DE2;;;;;;250,5;;;;;250,5;EUR',
    '4.11.2030;4.11.2030;Karte;ABRECHNUNG KARTE;Tankstelle Freiburg;DE3;;;;;;-50;;;;-50;;EUR',
    '4.11.2030;4.11.2030;Karte;ABRECHNUNG KARTE;Tankstelle Freiburg;DE3;;;;;;-50;;;;-50;;EUR',
    '30.11.2030;30.11.2030;Entgelt;Deutsche Bank AG;Kontoführung;DE6;;;;;;-10,00;;;;-10,00;;EUR',
    '7.12.2030;7.12.2030;SEPA;Finanzamt;UVA 11/2030;DE4;;;;;;-1.234,50;;;;-1.234,50;;EUR',
    '7.12.2030;7.12.2030;SEPA;Erika Musterfrau;910000100;DE5;;;;;;56;;;;;56;EUR',
    'Kontostand;7.12.2030;;;4.567,2;EUR',
])

KATEGORISIERT = '\n'.join([
    'Datum;Betrag;Empfaenger_Auftraggeber;Verwendungszweck;Kategorie;Rechnung_Status;Anmerkung',
    '12.1.2030;19,99;ABRECHNUNG KARTE;;SOFTWAREABO;vorhanden;Beispielhosting',
])


def _write(path: Path, text: str, encoding: str = 'utf-8-sig') -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', '\r\n').encode(encoding))


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / 'data'
    _write(r / 'belege_LATEST.csv', '\n'.join([BELEGE_HEADER, *BELEGE]))
    _write(r / 'kontobewegungen_LATEST.csv', KONTOBEWEGUNGEN)
    _write(r / 'fyrst_imports' / 'Kontoumsaetze_000_0000000_00_20301207_182442.csv', KONTOUMSAETZE)
    _write(r / 'fyrst_imports' / 'fyrst_2030_Q1.csv', KATEGORISIERT)
    _write(r / 'fyrst_imports' / 'kaputt.csv', 'gar;kein;Kontoauszug\n1;2;3')
    (r / 'fyrst_imports' / 'notiz.txt').write_text('keine CSV', encoding='utf-8')
    return r


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / 'fynestra_v2.db'

    async def migrate() -> None:
        async with aiosqlite.connect(path) as db:
            await _run_migrations(db)

    asyncio.run(migrate())
    return path


def _connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.execute('PRAGMA foreign_keys = ON')
    return db


def _bank(db: sqlite3.Connection) -> list[tuple]:
    return db.execute(
        'SELECT date, direction, amount, source_file FROM bank_transaction ORDER BY date, amount, source_file'
    ).fetchall()


def _dateistand(root: Path) -> dict[str, tuple[str, int]]:
    return {
        str(p.relative_to(root)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
        for p in sorted(root.rglob('*')) if p.is_file()
    }


def _seed_bestand(db: sqlite3.Connection) -> None:
    """Umsatz A liegt schon aus einem älteren Upload (anderer Text, anderer import_key) vor."""
    db.execute(
        """INSERT INTO bank_transaction (id, date, month, year, counterparty, purpose, amount,
             status, source_file, import_key, direction)
           VALUES ('bt-alt-1', '2030-11-02', 11, 2030, 'Beispiel', 'alter Text', 1190.0,
             'unmatched', 'kontobewegungen_export (9).csv', 'bk::alt', 'outflow')"""
    )
    db.commit()


def test_erster_import_formatuebergreifend_ohne_dubletten(root, db_path):
    db = _connect(db_path)
    _seed_bestand(db)
    plan, ergebnis = import_datev_root(db, root)

    assert ergebnis['bank_neu'] == 7
    # A ist Bestand; B einmal; C zweimal (echte gleiche Umsätze); Gebühr nur EINMAL in der
    # Stückelung der Vorrangdatei; D und E neu, aus dem DATEV-Export, weil der 07.12. dort innen
    # liegt und im Bankexport der angeschnittene letzte Tag ist; F aus dem DATEV-Export, weil nur
    # er den Tag kennt.
    ku = 'Kontoumsaetze_000_0000000_00_20301207_182442.csv'
    assert _bank(db) == [
        ('2030-11-02', 'outflow', 1190.0, 'kontobewegungen_export (9).csv'),
        ('2030-11-03', 'inflow', 250.5, ku),
        ('2030-11-04', 'outflow', 50.0, ku),
        ('2030-11-04', 'outflow', 50.0, ku),
        ('2030-11-30', 'outflow', 10.00, ku),
        ('2030-12-07', 'inflow', 56.0, 'kontobewegungen_LATEST.csv'),
        ('2030-12-07', 'outflow', 1234.50, 'kontobewegungen_LATEST.csv'),
        ('2030-12-08', 'outflow', 12.34, 'kontobewegungen_LATEST.csv'),
    ]
    ids = [r[0] for r in db.execute('SELECT id FROM bank_transaction WHERE id != ? ORDER BY id', ('bt-alt-1',))]
    assert all(i.startswith(('bt-fyrst-', 'bt-datev-')) for i in ids)
    keys = [r[0] for r in db.execute('SELECT import_key FROM bank_transaction')]
    assert len(keys) == len(set(keys))

    berichte = {b.name: b for b in plan.bank_dateien}
    assert berichte['fyrst_imports/fyrst_2030_Q1.csv'].status == 'ausgelassen'
    assert berichte['fyrst_imports/kaputt.csv'].status == 'fehler'
    assert 'fyrst_imports/notiz.txt' not in berichte
    assert berichte['fyrst_imports/Kontoumsaetze_000_0000000_00_20301207_182442.csv'].neu == 4
    assert berichte['kontobewegungen_LATEST.csv'].neu == 3

    belege = db.execute(
        'SELECT beleg_id, partner_name, amount, invoice_date FROM datev_document_export_row '
        'WHERE source_id = ? ORDER BY beleg_id', (DATEV_ROOT_BELEGE_SOURCE_ID,)
    ).fetchall()
    assert belege == [
        ('GUID-A', 'Beispiel Bürobedarf GmbH', 1190.0, '2030-11-02'),
        ('GUID-B', 'Kunde Österreich', 250.5, '2030-11-15'),
        ('GUID-C', '', None, None),
    ]
    assert db.execute(
        "SELECT COUNT(*) FROM audit_log WHERE entity_type = 'datev_root_import'"
    ).fetchone()[0] == 1


def test_zweiter_lauf_schreibt_nichts(root, db_path):
    db = _connect(db_path)
    import_datev_root(db, root)
    vorher = (_bank(db), db.execute('SELECT * FROM datev_document_export_row ORDER BY id').fetchall())

    plan, ergebnis = import_datev_root(db, root)

    assert ergebnis['bank_neu'] == 0
    assert plan.belege.status == 'gleich'
    assert not plan.hat_neues
    assert (_bank(db), db.execute('SELECT * FROM datev_document_export_row ORDER BY id').fetchall()) == vorher
    assert db.execute(
        "SELECT COUNT(*) FROM audit_log WHERE entity_type = 'datev_root_import'"
    ).fetchone()[0] == 1


def test_datenort_wird_nur_gelesen(root, db_path):
    vorher = _dateistand(root)
    import_datev_root(_connect(db_path), root)
    assert _dateistand(root) == vorher


def test_neuer_belegexport_ersetzt_nur_eigene_zeilen(root, db_path):
    db = _connect(db_path)
    db.execute(
        """INSERT INTO datev_import_source (id, source_path, source_name, source_kind, file_sha256,
             confidence, import_status) VALUES ('drive-snap', '/drive/x.csv', 'x.csv',
             'belegexport_csv', 'abc', 'high', 'imported')"""
    )
    db.execute(
        """INSERT INTO datev_document_export_row (id, source_id, row_no, beleg_id)
           VALUES ('drive-snap:doc:1', 'drive-snap', 2, 'GUID-A')"""
    )
    db.commit()
    import_datev_root(db, root)
    # Neuer Stand: C in DATEV gelöscht, B nachbearbeitet, D neu.
    b_neu = _beleg('R', 'Kunde Österreich', '300,00', 'AR-7', '15.11.2030', 'Rechnungsausgang', 'b.pdf', 'GUID-B')
    d_neu = _beleg('R', 'Neu GmbH', '5,00', 'RE-9', '20.11.2030', 'Rechnungseingang', 'd.pdf', 'GUID-D')
    _write(root / 'belege_LATEST.csv', '\n'.join([BELEGE_HEADER, BELEGE[0], b_neu, d_neu]))

    plan, _ = import_datev_root(db, root)

    assert plan.belege.status == 'neuer_stand'
    assert db.execute(
        'SELECT beleg_id, amount FROM datev_document_export_row WHERE source_id = ? ORDER BY beleg_id',
        (DATEV_ROOT_BELEGE_SOURCE_ID,),
    ).fetchall() == [('GUID-A', 1190.0), ('GUID-B', 300.0), ('GUID-D', 5.0)]
    assert db.execute(
        "SELECT COUNT(*) FROM datev_document_export_row WHERE source_id = 'drive-snap'"
    ).fetchone()[0] == 1
    sha = hashlib.sha256((root / 'belege_LATEST.csv').read_bytes()).hexdigest()
    assert db.execute(
        'SELECT file_sha256 FROM datev_import_source WHERE id = ?', (DATEV_ROOT_BELEGE_SOURCE_ID,)
    ).fetchone()[0] == sha


def test_cp1252_belegexport_behaelt_umlaute(root, db_path):
    _write(root / 'belege_LATEST.csv', '\n'.join([BELEGE_HEADER, *BELEGE]), encoding='cp1252')
    db = _connect(db_path)
    import_datev_root(db, root)
    assert db.execute(
        "SELECT partner_name FROM datev_document_export_row WHERE beleg_id = 'GUID-A'"
    ).fetchone()[0] == 'Beispiel Bürobedarf GmbH'


def test_doppelte_beleg_id_blockiert_nur_belege(root, db_path):
    _write(root / 'belege_LATEST.csv', '\n'.join([BELEGE_HEADER, BELEGE[0], BELEGE[0]]))
    db = _connect(db_path)
    plan, ergebnis = import_datev_root(db, root)
    assert plan.belege.status == 'blockiert'
    assert ergebnis['belege_zeilen'] == 0
    assert db.execute('SELECT COUNT(*) FROM datev_document_export_row').fetchone()[0] == 0
    assert ergebnis['bank_neu'] == 8


def test_leerer_belegexport_loescht_bestand_nicht(root, db_path):
    db = _connect(db_path)
    import_datev_root(db, root)
    _write(root / 'belege_LATEST.csv', BELEGE_HEADER)
    plan, _ = import_datev_root(db, root)
    assert plan.belege.status == 'blockiert'
    assert db.execute('SELECT COUNT(*) FROM datev_document_export_row').fetchone()[0] == 3


def test_fehlender_datenort_meldet_und_schreibt_nichts(tmp_path, db_path):
    db = _connect(db_path)
    plan, ergebnis = import_datev_root(db, tmp_path / 'gibt-es-nicht')
    assert ergebnis['bank_neu'] == 0 and plan.belege is None
    assert any('fehlt' in h for h in plan.hinweise)


def test_fehler_beim_schreiben_rollt_alles_zurueck(root, db_path, monkeypatch):
    from app.services import datev_root_import as modul

    def kaputt(db, neu):
        raise RuntimeError('Abbruch')

    monkeypatch.setattr(modul, '_bank_schreiben', kaputt)
    db = _connect(db_path)
    with pytest.raises(RuntimeError):
        import_datev_root(db, root)
    assert db.execute('SELECT COUNT(*) FROM datev_document_export_row').fetchone()[0] == 0
    assert db.execute('SELECT COUNT(*) FROM datev_import_source').fetchone()[0] == 0
    assert not db.in_transaction


def test_plan_allein_schreibt_nichts(root, db_path):
    db = _connect(db_path)
    plan = build_datev_root_plan(root, db)
    assert len(plan.bank_neu) == 8 and plan.belege.status == 'neu'
    assert db.execute('SELECT COUNT(*) FROM bank_transaction').fetchone()[0] == 0




def test_crosscheck_zaehlt_beleg_ueber_schnappschuesse_einmal(root, db_path):
    db = _connect(db_path)
    db.execute(
        """INSERT INTO datev_import_source (id, source_path, source_name, source_kind, file_sha256,
             confidence, import_status) VALUES ('drive-snap', '/drive/x.csv', 'x.csv',
             'belegexport_csv', 'abc', 'high', 'imported')"""
    )
    db.execute(
        """INSERT INTO datev_document_export_row (id, source_id, row_no, beleg_id, invoice_date)
           VALUES ('drive-snap:doc:1', 'drive-snap', 2, 'GUID-A', '2030-11-02')"""
    )
    db.commit()
    import_datev_root(db, root)

    async def zaehlen() -> dict:
        async with aiosqlite.connect(db_path) as adb:
            return await _datev_crosscheck(adb, ('2030-11-01', '2030-12-01'))

    assert asyncio.run(zaehlen())['document_export_rows'] == 2


def test_falscher_kopf_ersetzt_bestand_nicht(root, db_path):
    db = _connect(db_path)
    import_datev_root(db, root)
    _write(root / 'belege_LATEST.csv', 'falsche;spalten\nkein;beleg')
    plan, ergebnis = import_datev_root(db, root)
    assert plan.belege.status == 'blockiert' and 'Spalten fehlen' in plan.belege.hinweis
    assert ergebnis['belege_zeilen'] == 0
    assert db.execute('SELECT COUNT(*) FROM datev_document_export_row').fetchone()[0] == 3
    sha_alt = db.execute(
        'SELECT file_sha256 FROM datev_import_source WHERE id = ?', (DATEV_ROOT_BELEGE_SOURCE_ID,)
    ).fetchone()[0]
    assert sha_alt != hashlib.sha256((root / 'belege_LATEST.csv').read_bytes()).hexdigest()


def test_zeile_ohne_beleg_id_blockiert(root, db_path):
    ohne_id = _beleg('R', 'X', '1,00', 'N', '01.11.2030', 'Rechnungseingang', 'x.pdf', '')
    _write(root / 'belege_LATEST.csv', '\n'.join([BELEGE_HEADER, *BELEGE, ohne_id]))
    plan, _ = import_datev_root(_connect(db_path), root)
    assert plan.belege.status == 'blockiert' and 'ohne Beleg-ID' in plan.belege.hinweis


def test_teilexport_verkleinert_bestand_nicht(root, db_path):
    viele = [_beleg('R', f'P{i}', '1,00', f'N{i}', '01.11.2030', 'Rechnungseingang', f'{i}.pdf', f'G{i}')
             for i in range(20)]
    _write(root / 'belege_LATEST.csv', '\n'.join([BELEGE_HEADER, *viele]))
    db = _connect(db_path)
    import_datev_root(db, root)
    # Eine Löschung in DATEV geht durch ...
    _write(root / 'belege_LATEST.csv', '\n'.join([BELEGE_HEADER, *viele[:19]]))
    plan, _ = import_datev_root(db, root)
    assert plan.belege.status == 'neuer_stand'
    # ... ein gefilterter Teilexport nicht.
    _write(root / 'belege_LATEST.csv', '\n'.join([BELEGE_HEADER, *viele[:5]]))
    plan, _ = import_datev_root(db, root)
    assert plan.belege.status == 'blockiert' and 'Teilexport' in plan.belege.hinweis
    assert db.execute('SELECT COUNT(*) FROM datev_document_export_row').fetchone()[0] == 19


def test_vorhandener_umsatz_wird_vor_der_auswahl_zugeordnet(tmp_path, db_path):
    from app.services.fyrst_csv_import import parse_fyrst_csv_bytes

    r = tmp_path / 'data2'
    kopf = KONTOUMSAETZE.split('\n')[:7]
    inhalt = '\n'.join([
        *kopf,
        '5.11.2030;5.11.2030;Karte;Bürobedarf;Papier;DE9;;;;;;-50;;;;-50;;EUR',
        '5.11.2030;5.11.2030;SEPA;Finanzamt;Lohnsteuer;DE4;;;;;;-50;;;;-50;;EUR',
    ])
    _write(r / 'fyrst_imports' / 'Kontoumsaetze_1.csv', inhalt)
    finanzamt = parse_fyrst_csv_bytes((r / 'fyrst_imports' / 'Kontoumsaetze_1.csv').read_bytes()).rows[1]
    db = _connect(db_path)
    db.execute(
        """INSERT INTO bank_transaction (id, date, month, year, counterparty, purpose, amount,
             status, source_file, import_key, direction)
           VALUES ('bt-fa', '2030-11-05', 11, 2030, 'Finanzamt', 'Lohnsteuer', 50.0,
             'unmatched', 'alt.csv', ?, 'outflow')""",
        (finanzamt.import_key,),
    )
    db.commit()

    _, ergebnis = import_datev_root(db, r)

    assert ergebnis['bank_neu'] == 1
    assert db.execute(
        'SELECT counterparty FROM bank_transaction ORDER BY counterparty'
    ).fetchall() == [('Bürobedarf',), ('Finanzamt',)]


def test_symlink_als_datenort_wird_nicht_gelesen(root, tmp_path, db_path):
    link = tmp_path / 'link-data'
    link.symlink_to(root, target_is_directory=True)
    db = _connect(db_path)
    plan, ergebnis = import_datev_root(db, link)
    assert ergebnis['bank_neu'] == 0 and plan.belege is None
    assert any('Symlink' in h for h in plan.hinweise)
    assert db.execute('SELECT COUNT(*) FROM bank_transaction').fetchone()[0] == 0


def _bestand_zeile(db, id_, datum, betrag, richtung='outflow'):
    db.execute(
        """INSERT INTO bank_transaction (id, date, month, year, counterparty, purpose, amount,
             status, source_file, import_key, direction)
           VALUES (?, ?, ?, ?, 'X', 'alt', ?, 'unmatched', 'alt.csv', ?, ?)""",
        (id_, datum, int(datum[5:7]), int(datum[:4]), betrag, 'bk::' + id_, richtung),
    )


def test_gleiche_tagessumme_andere_stueckelung_gilt_als_vollstaendig(root, db_path):
    db = _connect(db_path)
    # Bestand kennt den 30.11. aus dem DATEV-Export (Gebühr gesplittet).
    _bestand_zeile(db, 'g1', '2030-11-30', 8.00)
    _bestand_zeile(db, 'g2', '2030-11-30', 2.00)
    db.commit()
    plan, _ = import_datev_root(db, root)
    assert plan.tage_andere_aufteilung == 1
    assert db.execute(
        "SELECT ROUND(SUM(amount), 2) FROM bank_transaction WHERE date = '2030-11-30'"
    ).fetchone()[0] == 10.00


def test_unstimmiger_tag_wird_gemeldet_und_nicht_importiert(root, db_path):
    db = _connect(db_path)
    # Bestand hat am 30.11. einen Umsatz, den die Vorrangdatei nicht kennt.
    _bestand_zeile(db, 'x1', '2030-11-30', 99.0)
    db.commit()
    plan, _ = import_datev_root(db, root)
    assert any('2030-11-30' in h and 'nicht importiert' in h for h in plan.hinweise)
    assert db.execute(
        "SELECT COUNT(*) FROM bank_transaction WHERE date = '2030-11-30'"
    ).fetchone()[0] == 1


def test_unvollstaendiger_exporttag_kommt_aus_der_anderen_datei(tmp_path, db_path):
    r = tmp_path / 'data3'
    kopf = KONTOUMSAETZE.split('\n')[:7]
    # Bankexport um 18 Uhr am 07.12.: der Tag ist sein letzter und unvollständig.
    _write(r / 'fyrst_imports' / 'Kontoumsaetze_2.csv', '\n'.join([
        *kopf,
        '6.12.2030;6.12.2030;SEPA;Kunde;R1;DE1;;;;;;100;;;;;100;EUR',
        '7.12.2030;7.12.2030;SEPA;Finanzamt;UVA;DE4;;;;;;-80;;;;-80;;EUR',
    ]))
    # Späterer DATEV-Export: der 07.12. liegt mitten im Zeitraum und ist vollständig.
    _write(r / 'kontobewegungen_LATEST.csv', '\n'.join([
        KONTOBEWEGUNGEN.split('\n')[0],
        'Nein;Nein;06.12.2030;06.12.2030;Kunde;DE1;X;R1;100;;0;Nein',
        'Nein;Nein;07.12.2030;07.12.2030;Finanzamt;DE4;X;UVA;-80;;0;Nein',
        'Nein;Nein;07.12.2030;07.12.2030;Spaetbuchung;DE7;X;Abend;-15;;0;Nein',
        'Nein;Nein;08.12.2030;08.12.2030;Hotel;DE8;X;Nacht;-120;;0;Nein',
    ]))
    db = _connect(db_path)
    _, ergebnis = import_datev_root(db, r)
    assert ergebnis['bank_neu'] == 4
    assert db.execute(
        "SELECT date, amount FROM bank_transaction ORDER BY date, amount"
    ).fetchall() == [('2030-12-06', 100.0), ('2030-12-07', 15.0), ('2030-12-07', 80.0), ('2030-12-08', 120.0)]


def test_bestandsueberhang_wird_gemeldet(root, db_path):
    db = _connect(db_path)
    # Altdublette: der Bestand hat C am 04.11. dreimal, die Bankdatei zweimal.
    for i in range(3):
        _bestand_zeile(db, f'c{i}', '2030-11-04', 50.0)
    db.commit()
    plan, ergebnis = import_datev_root(db, root)
    assert plan.tage_bestand_mehr == {'2030-11-04': {'inflow': 0, 'outflow': 5000}}
    assert db.execute(
        "SELECT COUNT(*) FROM bank_transaction WHERE date = '2030-11-04'"
    ).fetchone()[0] == 3


def _randtag_daten(r, fyrst_zeilen, kb_zeilen):
    kopf = KONTOUMSAETZE.split('\n')[:7]
    _write(r / 'fyrst_imports' / 'Kontoumsaetze_3.csv', '\n'.join([
        *kopf,
        '6.12.2030;6.12.2030;SEPA;Kunde;R1;DE1;;;;;;100;;;;;100;EUR',
        *fyrst_zeilen,
    ]))
    _write(r / 'kontobewegungen_LATEST.csv', '\n'.join([
        KONTOBEWEGUNGEN.split('\n')[0],
        *kb_zeilen,
        'Nein;Nein;08.12.2030;08.12.2030;Hotel;DE8;X;Nacht;-120;;0;Nein',
    ]))


_KB_0712 = [
    'Nein;Nein;07.12.2030;07.12.2030;Finanzamt;DE4;X;UVA;-80;;0;Nein',
    'Nein;Nein;07.12.2030;07.12.2030;Spaetbuchung;DE7;X;Abend;-15;;0;Nein',
]


def test_randtag_in_beiden_dateien_nimmt_die_volle_datei(tmp_path, db_path):
    # 07.12. ist Rand beider Dateien; FYRST kennt nur eine Teilmenge (angeschnitten).
    r = tmp_path / 'data4'
    _randtag_daten(r, ['7.12.2030;7.12.2030;SEPA;Finanzamt;UVA;DE4;;;;;;-80;;;;-80;;EUR'], _KB_0712)
    db = _connect(db_path)
    plan, _ = import_datev_root(db, r)
    assert not any('2030-12-07' in h for h in plan.hinweise)
    rows = db.execute(
        "SELECT amount FROM bank_transaction WHERE date = '2030-12-07' ORDER BY amount"
    ).fetchall()
    assert [x[0] for x in rows] == [15.0, 80.0]


def test_randtag_widerspruch_wird_auch_ohne_fehlende_zeilen_gemeldet(tmp_path, db_path):
    # Die gewählte Datei ist schon vollständig im Bestand; FYRST nennt am Randtag einen Umsatz,
    # den die gewählte nicht hat. Das darf nicht still als vollständig gelten.
    r = tmp_path / 'data5'
    _randtag_daten(r, [], _KB_0712)
    db = _connect(db_path)
    import_datev_root(db, r)
    _randtag_daten(r, [
        '7.12.2030;7.12.2030;SEPA;Finanzamt;UVA;DE4;;;;;;-80;;;;-80;;EUR',
        '7.12.2030;7.12.2030;SEPA;Kiosk;Bar;DE9;;;;;;-10;;;;-10;;EUR',
    ], _KB_0712)
    plan, _ = import_datev_root(db, r)
    assert plan.bank_neu == []
    assert any('2030-12-07' in h and 'verschiedene Tagessummen' in h for h in plan.hinweise)
    assert db.execute("SELECT COUNT(*) FROM bank_transaction WHERE date = '2030-12-07'").fetchone()[0] == 2


def test_bestand_ohne_richtung_sperrt_den_tag(root, db_path):
    db = _connect(db_path)
    db.execute(
        """INSERT INTO bank_transaction (id, date, month, year, counterparty, purpose, amount,
             status, source_file, import_key, direction)
           VALUES ('alt-null', '2030-11-03', 11, 2030, 'Kunde', 'alt', 250.5, 'unmatched',
             'backfill', 'legacy::1', NULL)"""
    )
    db.commit()
    plan, _ = import_datev_root(db, root)
    assert any('2030-11-03' in h and 'ohne Richtung' in h for h in plan.hinweise)
    assert db.execute("SELECT COUNT(*) FROM bank_transaction WHERE date = '2030-11-03'").fetchone()[0] == 1


def test_gegen_symlink_getauschte_datei_wird_nicht_gelesen(root, tmp_path, db_path, monkeypatch):
    from app.services import datev_root_import as modul

    fremd = tmp_path / 'fremd.csv'
    _write(fremd, KONTOBEWEGUNGEN)
    ziel = root / 'kontobewegungen_LATEST.csv'
    echte_pruefung = modul._existiert

    def tausch_nach_pruefung(dir_fd, name):
        ergebnis = echte_pruefung(dir_fd, name)
        if name == ziel.name and ergebnis and not ziel.is_symlink():
            ziel.unlink()
            ziel.symlink_to(fremd)
        return ergebnis

    monkeypatch.setattr(modul, '_existiert', tausch_nach_pruefung)
    plan = build_datev_root_plan(root, _connect(db_path))
    bericht = {b.name: b for b in plan.bank_dateien}['kontobewegungen_LATEST.csv']
    assert bericht.status == 'ausgelassen' and bericht.zeilen == 0


def test_symlink_als_fyrst_ordner_wird_nicht_betreten(root, tmp_path, db_path):
    fremd = tmp_path / 'fremd_fyrst'
    (root / 'fyrst_imports').rename(fremd)
    (root / 'fyrst_imports').symlink_to(fremd, target_is_directory=True)
    plan = build_datev_root_plan(root, _connect(db_path))
    assert not any(b.name.startswith('fyrst_imports/') for b in plan.bank_dateien)
    assert any('fyrst_imports/ ist kein echter Ordner' in h for h in plan.hinweise)


def test_symlink_im_elternpfad_wird_abgewiesen(root, tmp_path, db_path):
    link = tmp_path / 'umweg'
    link.symlink_to(root.parent, target_is_directory=True)
    plan = build_datev_root_plan(link / root.name, _connect(db_path))
    assert plan.bank_dateien == [] and plan.bank_neu == []
    assert plan.hinweise


def test_randtag_gleiche_summe_andere_umsaetze_wird_gemeldet(tmp_path, db_path):
    # Codex Runde 5: beide Dateien am 07.12. angeschnitten, gleiche Summe, andere Umsätze.
    r = tmp_path / 'data6'
    kopf = KONTOUMSAETZE.split('\n')[:7]
    _write(r / 'fyrst_imports' / 'Kontoumsaetze_a.csv', '\n'.join([
        *kopf,
        '6.12.2030;6.12.2030;SEPA;Kunde;R1;DE1;;;;;;100;;;;;100;EUR',
        '7.12.2030;7.12.2030;SEPA;Laden;A;DE2;;;;;;-40;;;;-40;;EUR',
        '7.12.2030;7.12.2030;SEPA;Laden;B;DE2;;;;;;-60;;;;-60;;EUR',
    ]))
    _write(r / 'fyrst_imports' / 'Kontoumsaetze_b.csv', '\n'.join([
        *kopf,
        '7.12.2030;7.12.2030;SEPA;Shop;C;DE3;;;;;;-30;;;;-30;;EUR',
        '7.12.2030;7.12.2030;SEPA;Shop;D;DE3;;;;;;-70;;;;-70;;EUR',
        '8.12.2030;8.12.2030;SEPA;Kunde;R2;DE1;;;;;;5;;;;;5;EUR',
    ]))
    db = _connect(db_path)
    plan, _ = import_datev_root(db, r)
    assert any('2030-12-07' in h and 'verschiedene Tagessummen' in h for h in plan.hinweise)
    assert db.execute("SELECT COUNT(*) FROM bank_transaction WHERE date = '2030-12-07'").fetchone()[0] == 0


def test_umsatzfreier_innentag_der_bankdatei_sperrt_fremde_buchung(tmp_path, db_path):
    # Codex Runde 6: FYRST deckt den 07.12. als Innentag ohne Umsatz ab; DATEV nennt dort 50 EUR.
    r = tmp_path / 'data7'
    kopf = KONTOUMSAETZE.split('\n')[:7]
    _write(r / 'fyrst_imports' / 'Kontoumsaetze_c.csv', '\n'.join([
        *kopf,
        '6.12.2030;6.12.2030;SEPA;Kunde;R1;DE1;;;;;;100;;;;;100;EUR',
        '8.12.2030;8.12.2030;SEPA;Kunde;R2;DE1;;;;;;5;;;;;5;EUR',
    ]))
    _write(r / 'kontobewegungen_LATEST.csv', '\n'.join([
        KONTOBEWEGUNGEN.split('\n')[0],
        'Nein;Nein;05.12.2030;05.12.2030;Laden;DE2;X;A;-1;;0;Nein',
        'Nein;Nein;07.12.2030;07.12.2030;Laden;DE2;X;B;-50;;0;Nein',
        'Nein;Nein;09.12.2030;09.12.2030;Laden;DE2;X;C;-2;;0;Nein',
    ]))
    db = _connect(db_path)
    plan, _ = import_datev_root(db, r)
    assert any('2030-12-07' in h and 'verschiedene Tagessummen' in h for h in plan.hinweise)
    assert db.execute("SELECT COUNT(*) FROM bank_transaction WHERE date = '2030-12-07'").fetchone()[0] == 0


def test_bestandsueberhang_an_umsatzfreiem_innentag_wird_gemeldet(root, db_path):
    db = _connect(db_path)
    import_datev_root(db, root)
    db.execute(
        """INSERT INTO bank_transaction (id, date, month, year, counterparty, purpose, amount,
             status, source_file, import_key, direction)
           VALUES ('alt-x', '2030-12-01', 12, 2030, 'Dublette', 'alt', 33, 'unmatched',
             'upload', 'legacy::x', 'outflow')"""
    )
    db.commit()
    plan = build_datev_root_plan(root, db)
    assert plan.tage_bestand_mehr.get('2030-12-01') == {'inflow': 0, 'outflow': 3300}
