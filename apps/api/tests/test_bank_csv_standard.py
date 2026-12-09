"""Allgemeiner Bankimport mit erfundenen Daten und isolierter Datenbank."""
from datetime import date
import sqlite3

import aiosqlite
from httpx import ASGITransport, AsyncClient
import pytest

from app.core import database
from app.core.database import get_v2_db
from app.main import app
from app.services.fyrst_csv_import import _parse_bank_amount, FyrstCsvValidationError, parse_fyrst_csv_bytes


STANDARD = (
    'Datum;Betrag;Gegenpartei;Verwendungszweck\n'
    '01.03.2026;-12,50;Muster GmbH;Bürobedarf\n'
    '02.03.2026;1.234,56;Erika Beispiel;Rechnung\n'
)


def _parse(text):
    return parse_fyrst_csv_bytes(text.encode('utf-8'))


def test_standard_mit_vorzeichen_und_tausenderpunkt():
    result = _parse(STANDARD)
    assert result.format == 'bank_standard'
    assert all(row.is_valid for row in result.rows)
    assert [(r.direction, r.amount) for r in result.rows] == [('outflow', 12.5), ('inflow', 1234.56)]
    assert result.rows[0].counterparty == 'Muster GmbH'
    assert result.rows[0].purpose == 'Bürobedarf'


def test_englische_kommadatei_mit_quotiertem_betrag():
    result = _parse('Date,Amount,Payee,Description\n'
                    '2026-03-01,-1234.56,Muster GmbH,Rechnung\n'
                    '2026-03-02,"-1,234.56",Erika Beispiel,"Büro, Papier"\n')
    assert result.format == 'bank_standard'
    assert all(r.is_valid and r.direction == 'outflow' and r.amount == 1234.56 for r in result.rows)
    assert result.rows[1].purpose == 'Büro, Papier'


def test_sparkasse_buchungstag_hat_vorrang_vor_valuta():
    result = _parse(
        'Auftragskonto;Buchungstag;Valutadatum;Buchungstext;Verwendungszweck;'
        'Beguenstigter/Zahlungspflichtiger;Kontonummer/IBAN;BIC (SWIFT-Code);Betrag;Waehrung;Info\n'
        ';03.03.26;04.03.26;Überweisung;Rechnung;Muster GmbH;DE89370400440532013000;;-12,50;EUR;\n'
    )
    assert result.format == 'bank_standard'
    row = result.rows[0]
    assert row.is_valid and row.booking_date == date(2026, 3, 3)
    assert (row.direction, row.amount, row.counterparty, row.purpose) == (
        'outflow', 12.5, 'Muster GmbH', 'Rechnung')


def test_dkb_tabulator():
    result = _parse('Buchungsdatum\tWertstellung\tBetrag (€)\tZahlungsempfänger*in\tVerwendungszweck\n'
                    '03.03.2026\t04.03.2026\t+ 1.234,56 EUR\tErika Beispiel\tRechnung\n')
    assert result.format == 'bank_standard'
    row = result.rows[0]
    assert row.is_valid and row.amount == 1234.56 and row.direction == 'inflow'
    assert row.booking_date == date(2026, 3, 3) and row.counterparty == 'Erika Beispiel'


@pytest.mark.parametrize('pair', ['Eingang;Ausgang', 'Haben;Soll', 'Gutschrift;Lastschrift', 'Credit;Debit'])
def test_spaltenpaare_geben_richtung_vor(pair):
    result = _parse(f'Datum;{pair}\n01.03.2026;12,50;\n02.03.2026;;+25\n03.03.2026;1;2\n')
    assert result.format == 'bank_standard'
    assert [(r.direction, r.amount) for r in result.rows[:2]] == [('inflow', 12.5), ('outflow', 25)]
    assert all(r.is_valid for r in result.rows[:2])
    assert 'gleichzeitig' in result.rows[2].error_message


@pytest.mark.parametrize('text', ['Betrag;Name\n1;Muster GmbH', 'Datum;Name\n01.03.2026;Muster GmbH',
                                  'Unbekannt;Spalten\nx;y', 'Datum;Eingang\n01.03.2026;1'])
def test_fehlende_pflichtspalten(text):
    with pytest.raises(FyrstCsvValidationError, match='Datum;Betrag;Gegenpartei;Verwendungszweck'):
        _parse(text)


@pytest.mark.parametrize('raw,expected', [('1.234,56', 1234.56), ('-1.234.567', 1234567), ('1234.56', 1234.56),
                                         ('€ + 12,50', 12.5), ('1,234.56', 1234.56)])
def test_betragsvarianten(raw, expected):
    row = _parse(f'Datum;Betrag\n01.03.2026;{raw}').rows[0]
    assert row.is_valid and row.amount == expected


@pytest.mark.parametrize('datum,betrag', [('31.02.2026', '1'), ('2026-13-01', '1'), ('01.03.2026', '0'),
                                       ('01.03.2026', 'NaN'), ('01.03.2026', 'inf')])
def test_ungültige_zeilen(datum, betrag):
    row = _parse(f'Datum;Betrag\n{datum};{betrag}').rows[0]
    assert not row.is_valid and row.import_key is None


def test_kategorie_als_teilstring_ändert_format_nicht():
    assert _parse('Datum;Betrag;Unterkategorie\n01.03.2026;-1;Büro').format == 'bank_standard'


def test_importschlüssel_entspricht_bestehendem_format():
    old = _parse('Buchungstag;Soll;Haben;Begünstigter / Auftraggeber;Verwendungszweck\n'
                 '01.03.2026;12,50;;Muster GmbH;Bürobedarf').rows[0]
    assert _parse(STANDARD).rows[0].import_key == old.import_key


@pytest.mark.asyncio
async def test_upload_commit_und_dubletten_über_asgi(tmp_path, monkeypatch):
    from app.services import fyrst_csv_archive

    async def keine_zugänge(*args):
        return None

    monkeypatch.setattr(fyrst_csv_archive, 'get_credentials', keine_zugänge)
    async with aiosqlite.connect(tmp_path / 'bank.sqlite') as db:
        db.row_factory = aiosqlite.Row
        await db.execute('PRAGMA foreign_keys = ON')
        await database._run_migrations(db)

        async def override_db():
            yield db
            await db.commit()

        vorher = app.dependency_overrides.copy()
        app.dependency_overrides[get_v2_db] = override_db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
                for expected in (2, 0):
                    response = await client.post('/api/documents/fyrst-csv/drafts?year=2026',
                                                 files={'file': ('bank.csv', STANDARD.encode(), 'text/csv')})
                    assert response.status_code == 201, response.text
                    draft = response.json()['draft']
                    assert draft['format'] == 'bank_standard'
                    assert draft['importable_count'] == expected
                    response = await client.post(f"/api/documents/fyrst-csv/drafts/{draft['id']}/commit",
                                                 json={'confirmed': True})
                    assert response.status_code == 200, response.text
                    assert response.json()['inserted_count'] == expected
                rows = await (await db.execute('SELECT id, direction, amount FROM bank_transaction ORDER BY date')).fetchall()
                assert [(r['direction'], r['amount']) for r in rows] == [('outflow', 12.5), ('inflow', 1234.56)]
                assert all(r['id'].startswith('bt-bank-') for r in rows)
                # Allgemeine Bankumsätze müssen im Belegmatching auftauchen wie FYRST-Zeilen.
                review = await client.get('/api/tax-package/fyrst-matching/review?year=2026&status=unmatched')
                assert review.status_code == 200, review.text
                assert len(review.json()['items']) == 2
                # Auch die Quellenabdeckung des Steuerpakets zählt allgemeine Bankumsätze.
                from app.api.routes.tax_package import _months_set_from_bank_fyrst, _period_count_from_bank_fyrst
                assert (await _period_count_from_bank_fyrst(db))[0] == 2
                assert await _months_set_from_bank_fyrst(db, 2026) == {'03'}
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(vorher)


@pytest.mark.asyncio
async def test_migration_erhält_schema_daten_und_format_check(tmp_path, monkeypatch):
    migrations = database._MIGRATIONS_DIR
    previous = tmp_path / 'migrationen'
    previous.mkdir()
    for path in sorted(migrations.glob('*.sql')):
        if path.name < '111':
            (previous / path.name).write_bytes(path.read_bytes())
    tables = ('tax_package_import_draft', 'tax_package_import_draft_row')
    async with aiosqlite.connect(tmp_path / 'migration.sqlite') as db:
        await db.execute('PRAGMA foreign_keys = ON')
        monkeypatch.setattr(database, '_MIGRATIONS_DIR', previous)
        await database._run_migrations(db)
        await db.execute("""INSERT INTO tax_package_import_draft
            (id, source, filename, file_sha256, format, status, storage_target, storage_status,
             drive_file_id, drive_file_url, local_path, storage_message)
            VALUES ('alt', 'fyrst_csv', 'bank.csv', 'test', 'fyrst_raw', 'validated',
                    'local', 'archived', 'test', 'https://example.com/test', '/tmp/test.csv', 'Archiviert')""")
        await db.execute("""INSERT INTO tax_package_import_draft_row (id, draft_id, row_no, row_status)
                            VALUES ('zeile', 'alt', 2, 'valid')""")
        await db.commit()

        async def stand():
            result = {}
            for table in tables:
                result[table] = [await (await db.execute(sql)).fetchall() for sql in (
                    f'PRAGMA table_info({table})', f'PRAGMA foreign_key_list({table})',
                    f"SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='{table}' ORDER BY name",
                    f'SELECT * FROM {table}',
                )]
            return result

        before = await stand()
        monkeypatch.setattr(database, '_MIGRATIONS_DIR', migrations)
        await database._run_migrations(db)
        assert await stand() == before
        assert await (await db.execute('PRAGMA foreign_key_check')).fetchall() == []
        await db.execute("""INSERT INTO tax_package_import_draft
            (id, source, filename, file_sha256, format, status)
            VALUES ('neu', 'fyrst_csv', 'bank.csv', 'test', 'bank_standard', 'validated')""")
        with pytest.raises(sqlite3.IntegrityError):
            await db.execute("UPDATE tax_package_import_draft SET format='unbekannt' WHERE id='neu'")
        await db.execute("DELETE FROM tax_package_import_draft WHERE id='alt'")
        assert await (await db.execute('SELECT * FROM tax_package_import_draft_row')).fetchall() == []


def test_zeilen_ohne_betrag_werden_uebersprungen():
    result = _parse(STANDARD + ';;Kontostand am 31.03.2026;\n')
    assert len(result.rows) == 2
    assert all(row.is_valid for row in result.rows)
    paar = _parse('Datum;Eingang;Ausgang;Name\n01.03.2026;;12,50;Muster GmbH\n02.03.2026;;;Summe\n')
    assert [(r.direction, r.amount) for r in paar.rows] == [('outflow', 12.5)]


@pytest.mark.parametrize('raw', ['1,234', '-12,345', '1e3', '+-5'])
def test_mehrdeutige_oder_fremde_betraege_sind_fehler(raw):
    row = _parse(f'Datum;Betrag\n01.03.2026;{raw}').rows[0]
    assert not row.is_valid and row.import_key is None


def test_negativer_eingang_im_spaltenpaar_ist_fehler():
    row = _parse('Datum;Soll;Haben;Name\n01.03.2026;;-5,00;Muster GmbH\n').rows[0]
    assert not row.is_valid


@pytest.mark.parametrize('datum,erwartet', [('2026-03-01 12:00', date(2026, 3, 1)),
                                            ('2026-03-01T10:00:00', date(2026, 3, 1))])
def test_datum_mit_uhrzeit(datum, erwartet):
    assert _parse(f'Datum,Betrag\n{datum},-1.00').rows[0].booking_date == erwartet


@pytest.mark.parametrize('datum', ['03.03.0026', '01.01.1995', '01.01.2101'])
def test_datum_ausserhalb_der_db_grenzen_ist_fehler(datum):
    assert not _parse(f'Datum;Betrag\n{datum};-1,00').rows[0].is_valid


@pytest.mark.parametrize('text', ['Datum;Betrag\n01.03.2026;$125.50\n',
                                  'Datum;Betrag;Währung\n01.03.2026;-12,50;USD\n'])
def test_fremdwaehrung_ist_fehler(text):
    assert not _parse(text).rows[0].is_valid


def test_verschobene_spalten_sind_fehler():
    row = _parse('Datum,Betrag,Gegenpartei,Verwendungszweck\n03.03.2026,-12,50,Muster GmbH,Test\n').rows[0]
    assert not row.is_valid and row.import_key is None


def test_euro_zeichen_und_eur_spalte_bleiben_gueltig():
    row = _parse('Datum;Betrag;Währung\n01.03.2026;-12,50 €;EUR\n').rows[0]
    assert row.is_valid and row.amount == 12.5


def test_nullwert_in_unbenutzter_paarspalte():
    row = _parse('Date;Credit;Debit\n2026-03-01;0.00;12.50\n').rows[0]
    assert row.is_valid and (row.direction, row.amount) == ('outflow', 12.5)


@pytest.mark.parametrize('trenner', [',', '\t'])
def test_datev_spalten_mit_anderem_trenner_werden_gelesen(trenner):
    text = trenner.join(['Buchungsdatum', 'Betrag in EUR', 'Gegenpartei']) + '\n'
    text += trenner.join(['2026-03-01', '-12.50', 'Muster GmbH']) + '\n'
    result = _parse(text)
    row = result.rows[0]
    assert result.format == 'bank_standard' and row.is_valid
    assert (row.direction, row.amount) == ('outflow', 12.5)


def test_gegenpartei_aus_der_belegten_spalte():
    text = ('Datum;Betrag;Empfänger;Auftraggeber;Verwendungszweck\n'
            '01.03.2026;100,00;;Muster GmbH;Rechnung\n'
            '01.03.2026;100,00;;Erika Beispiel;Rechnung\n'
            '02.03.2026;-20,00;Beispiel Software AG;;Abo\n')
    rows = _parse(text).rows
    assert [r.counterparty for r in rows] == ['Muster GmbH', 'Erika Beispiel', 'Beispiel Software AG']
    assert rows[0].import_key != rows[1].import_key


@pytest.mark.parametrize('trenner', [',', '\t'])
def test_kategorisierte_datei_mit_anderem_trenner_wird_abgelehnt(trenner):
    text = trenner.join(['Datum', 'Betrag', 'Empfaenger_Auftraggeber', 'Kategorie']) + '\n'
    text += trenner.join(['01.03.2026', '"12,50"', 'Beispiel Software AG', 'SOFTWAREABO']) + '\n'
    with pytest.raises(FyrstCsvValidationError, match='Semikolon'):
        _parse(text)


@pytest.mark.parametrize('kopf', ['Buchungsdatum;Betrag;Kategorie', 'Date;Amount;Category'])
def test_kategorie_ohne_minus_wird_abgelehnt(kopf):
    with pytest.raises(FyrstCsvValidationError, match='Minus'):
        _parse(f'{kopf}\n01.03.2026;12,50;SOFTWAREABO\n')


def test_kategorie_mit_vorzeichen_bleibt_bankformat():
    rows = _parse('Date;Amount;Category\n2026-03-01;-12.50;Software\n2026-03-02;100.00;Sales\n').rows
    assert [(r.direction, r.amount) for r in rows] == [('outflow', 12.5), ('inflow', 100.0)]


def test_gegenpartei_nach_richtung_wenn_beide_gefuellt():
    text = ('Datum;Betrag;Empfänger;Auftraggeber;Verwendungszweck\n'
            '01.03.2026;100,00;Eigene Firma;Muster GmbH;Rechnung\n'
            '01.03.2026;100,00;Eigene Firma;Erika Beispiel;Rechnung\n'
            '02.03.2026;-20,00;Beispiel Software AG;Eigene Firma;Abo\n')
    rows = _parse(text).rows
    assert [r.counterparty for r in rows] == ['Muster GmbH', 'Erika Beispiel', 'Beispiel Software AG']
    assert rows[0].import_key != rows[1].import_key


def test_soll_haben_kennzeichen_gibt_richtung():
    rows = _parse('Buchungstag;Betrag;Soll/Haben;Name\n01.03.2026;12,50;S;Beispiel Software AG\n'
                  '02.03.2026;100,00;H;Muster GmbH\n03.03.2026;5,00;X;Fremd\n').rows
    assert [(r.direction, r.amount) for r in rows[:2]] == [('outflow', 12.5), ('inflow', 100.0)]
    assert all(r.is_valid for r in rows[:2]) and not rows[2].is_valid


@pytest.mark.parametrize('kopf', ['Date;Amount ($)', 'Datum;Betrag (£)', 'Date;Amount (USD)', 'Datum;Eingang (CHF);Ausgang (CHF)'])
def test_fremdwaehrung_im_spaltenkopf_wird_abgelehnt(kopf):
    # Abgelehnt wird immer; ob als Fremdwährung oder als unbekannte Spalte, ist gleich sicher.
    with pytest.raises(FyrstCsvValidationError):
        _parse(f'{kopf}\n01.03.2026;-12.50;\n')


def test_euro_im_spaltenkopf_bleibt_gueltig():
    for kopf in ('Datum;Betrag (€)', 'Datum;Betrag (EUR)', 'Date;Amount (EUR)'):
        assert _parse(f'{kopf}\n01.03.2026;-12,50\n').rows[0].is_valid


def test_fyrst_gegenpartei_mit_komma():
    text = ('Buchungsdatum,Betrag,Begünstigter / Auftraggeber,Verwendungszweck\n'
            '01.03.2026,-20.00,Muster GmbH,Abo\n01.03.2026,-20.00,Erika Beispiel,Abo\n')
    rows = _parse(text).rows
    assert [r.counterparty for r in rows] == ['Muster GmbH', 'Erika Beispiel']
    assert rows[0].import_key != rows[1].import_key


@pytest.mark.parametrize('roh,erwartet', [
    ('1.234,56', 1234.56), ('1,234.56', 1234.56), ('1.234.567,8', 1234567.8), ('12,5', 12.5),
    ('12.5', 12.5), ('-0,99', -0.99), ('100', 100.0),
])
def test_eindeutige_betraege(roh, erwartet):
    assert _parse_bank_amount(roh) == (erwartet, None)


@pytest.mark.parametrize('roh', ['12.34,56', '1,23.45', '1.2345,6', '1,234,5.6', '1..234,5', '12,34,56'])
def test_falsch_gruppierte_betraege_werden_abgelehnt(roh):
    betrag, fehler = _parse_bank_amount(roh)
    assert betrag is None and fehler


def test_minus_mit_soll_ist_ausgang_minus_mit_haben_ist_fehler():
    rows = _parse('Datum;Betrag;Soll/Haben\n01.03.2026;-12,50;S\n02.03.2026;-5,00;H\n').rows
    assert (rows[0].is_valid, rows[0].direction, rows[0].amount) == (True, 'outflow', 12.5)
    assert not rows[1].is_valid


@pytest.mark.parametrize('roh', ['1.234', '-12.345', '+123.456', '1,234', '€ + 1.234 EUR'])
def test_mehrdeutige_beträge_mit_drei_nachkommastellen(roh):
    betrag, fehler = _parse_bank_amount(roh)
    assert betrag is None and fehler.startswith('Betrag mehrdeutig')
    row = _parse(f'Datum;Betrag\n01.03.2026;{roh}').rows[0]
    assert not row.is_valid and row.import_key is None
