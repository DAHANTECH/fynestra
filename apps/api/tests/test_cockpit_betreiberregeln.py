"""Betreiberregeln ausschließlich mit erfundenen Daten prüfen."""
import json
from dataclasses import asdict

import aiosqlite
import pytest

from app.repositories import finance_cockpit_repo as cockpit
from app.services.tax_13b import is_junk_name


@pytest.fixture(autouse=True)
def ohne_regeln(monkeypatch):
    monkeypatch.setenv('FYNESTRA_RULES_FILE', '')


def regeln(monkeypatch, tmp_path, value):
    path = tmp_path / 'regeln.json'
    path.write_text(json.dumps(value), encoding='utf-8')
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(path))


@pytest.mark.parametrize('partei,zweck,erwartet', [
    ('Tankstelle', '', True), ('', 'Krankenkasse', True),
    ('Beispiel Versicherung', '', False), (None, None, False),
    ('JetBrains', 'Software', False),
])
def test_ohne_datei_bleibt_privatprüfung_unverändert(partei, zweck, erwartet):
    assert cockpit.ist_privater_abfluss(partei, zweck) is erwartet


@pytest.mark.parametrize('partei,zweck,erwartet', [
    ('BEISPIEL VERSICHERUNG', '', True), ('', 'Beispiel Versicherung', False),
    ('Beispiel Verein', 'BEITRAG', True), ('Beispiel Verein', 'Spende', False),
    ('Beispiel Verband', 'Umlage', True), ('Beitrag', 'Beispiel Verein', False),
    ('', 'Wohnkosten', True), ('Wohnkosten', '', False),
    ('Tankstelle', '', False), (None, None, False),
    ('Beispiel Versicherung\x00Zusatz', '', True),
    ('Zusatz\x00Beispiel Versicherung', '', False),
    ('Beispiel Verein', 'Zusatz\x00Beitrag', False),
    ('MÄRCHEN', '', False), ('Märchen', '', True),
])
def test_feldregeln_ascii_nullgrenze_und_heuristik(monkeypatch, tmp_path, partei, zweck, erwartet):
    regeln(monkeypatch, tmp_path, {
        'privatabfluss_heuristik': False,
        'privatabfluss_regeln': [
            {'gegenpartei': ['Beispiel Versicherung', 'Märchen']},
            {'gegenpartei': ['Beispiel Verein', 'Beispiel Verband'], 'zweck': ['Beitrag', 'Umlage']},
            {'zweck': ['Wohnkosten']},
        ],
    })
    assert cockpit.ist_privater_abfluss(partei, zweck) is erwartet


@pytest.mark.parametrize('value', [True, None, 'false', 0])
def test_nur_false_schaltet_heuristik_ab(monkeypatch, tmp_path, value):
    regeln(monkeypatch, tmp_path, {'privatabfluss_heuristik': value})
    assert cockpit.ist_privater_abfluss('Tankstelle', '')


def test_alte_regeln_bleiben_ohne_feldregeln_aktiv(monkeypatch, tmp_path):
    regeln(monkeypatch, tmp_path, {
        'privatabfluss_heuristik': False,
        'owner_names': ['Erika Musterfrau'],
        'private_bank_markers': ['Beispielmarker'],
    })
    assert cockpit.ist_privater_abfluss('', 'Beispielmarker')
    assert cockpit.ist_privater_abfluss('Erika Musterfrau', 'Gehalt')
    assert cockpit.ist_privater_abfluss('Max Mustermann', 'Gehalt', ('Max Mustermann',))
    assert not cockpit.ist_privater_abfluss('Beispiel', '')


def test_feldregeln_ersetzen_allgemeine_marker(monkeypatch, tmp_path):
    regeln(monkeypatch, tmp_path, {
        'privatabfluss_heuristik': False,
        'owner_names': ['Erika Musterfrau'],
        'private_bank_markers': ['Beispielmarker'],
        'privatabfluss_regeln': [None, {}, {'zweck': []}, {'zweck': [' ', None]},
                               {'gegenpartei': 'Beispiel'}, {'unbekannt': ['Beispiel']},
                               {'gegenpartei': ['Beispiel'], 'zweck': []}],
    })
    assert not cockpit.ist_privater_abfluss('', 'Beispielmarker')
    assert not cockpit.ist_privater_abfluss('Erika Musterfrau', 'Gehalt')
    assert not cockpit.ist_privater_abfluss('Beispiel', '')


@pytest.mark.asyncio
async def test_private_monatssummen(monkeypatch, tmp_path):
    async with aiosqlite.connect(':memory:') as db:
        db.row_factory = aiosqlite.Row
        await db.execute('CREATE TABLE bank_transaction (year, month, amount, direction, counterparty, purpose)')
        await db.executemany('INSERT INTO bank_transaction VALUES (?, ?, ?, ?, ?, ?)', [
            (2030, 1, 7.25, 'outflow', 'Tankstelle', ''),
            (2030, 2, 11.50, 'outflow', 'Beispiel Versicherung', ''),
            (2030, 2, 3.25, 'outflow', '', 'Wohnkosten'),
            (2030, 2, 30, 'inflow', 'Beispiel Versicherung', ''),
            (2029, 2, 40, 'outflow', 'Beispiel Versicherung', ''),
        ])
        vorher = await cockpit._fetch_private_outflow_months(db, 2030)
        assert vorher == {m: 7.25 if m == 1 else 0 for m in range(1, 13)}
        regeln(monkeypatch, tmp_path, {'privatabfluss_heuristik': False, 'privatabfluss_regeln': [
            {'gegenpartei': ['Beispiel Versicherung']}, {'zweck': ['Wohnkosten']},
        ]})
        nachher = await cockpit._fetch_private_outflow_months(db, 2030)
        assert nachher == {m: 14.75 if m == 2 else 0 for m in range(1, 13)}


def test_junk_namen_ergänzen_generische_liste(monkeypatch, tmp_path):
    assert is_junk_name('BESTELLUNG 1')
    assert not is_junk_name('Beispiel Sammelname')
    assert not is_junk_name(None)
    regeln(monkeypatch, tmp_path, {'junk_name_hints': ['BEISPIEL SAMMELNAME', '', None]})
    assert is_junk_name('Beispiel Sammelname Zusatz')
    assert is_junk_name('BESTELLUNG 1')
    assert not is_junk_name('Beispiel Lieferant')
    assert not is_junk_name(None)


@pytest.mark.asyncio
async def test_umsatzquellen_steuern_alle_monats_und_gewinnfelder(monkeypatch, tmp_path):
    async with aiosqlite.connect(':memory:') as db:
        db.row_factory = aiosqlite.Row
        await db.executescript('''
            CREATE TABLE belegtransaktion (
                id TEXT, type TEXT, year INTEGER, month INTEGER, source TEXT,
                external_id TEXT, brutto REAL, netto REAL, ust_amount REAL, is_cancelled INTEGER);
            CREATE TABLE customer_order_snapshot (external_order_id TEXT, source TEXT, status TEXT, paid INTEGER);
        ''')
        daten = [
            ('w1', 'income', 2030, 1, 'woocommerce', 'w1', 59.5, 50, 9.5, 0),
            ('w2', 'income', 2030, 2, 'woocommerce', 'w2', 83.3, 70, 13.3, 0),
            ('m1', 'income', 2030, 1, 'manual', 'm1', 35.7, 30, 5.7, 0),
            ('x1', 'income', 2030, 2, 'beispielquelle', 'x1', 23.8, 20, 3.8, 0),
            ('e1', 'expense', 2030, 1, 'manual', 'e1', 11.9, 10, 1.9, 0),
            ('e2', 'expense', 2030, 2, 'manual', 'e2', 5.95, 5, .95, 0),
            ('storno', 'income', 2030, 1, 'manual', 'storno', 119, 100, 19, 1),
            ('offen', 'income', 2030, 1, 'woocommerce', 'offen', 119, 100, 19, 0),
            ('unbezahlt', 'income', 2030, 1, 'woocommerce', 'unbezahlt', 119, 100, 19, 0),
            ('scan', 'income', 2030, 1, 'vision', 'Eingangsrechnungen/test', 119, 100, 19, 0),
            ('alt', 'income', 2029, 1, 'manual', 'alt', 119, 100, 19, 0),
        ]
        await db.executemany('INSERT INTO belegtransaktion VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', daten)
        await db.executemany('INSERT INTO customer_order_snapshot VALUES (?, ?, ?, ?)', [
            ('w1', 'woocommerce', 'completed', 1), ('w2', 'woocommerce', 'completed', 1),
            ('offen', 'woocommerce', 'processing', 1), ('unbezahlt', 'woocommerce', 'completed', 0),
        ])
        original = await cockpit.fetch_finance_cockpit_summary(db, 2030)
        assert original.total_revenue_netto == 170
        assert original.total_revenue_brutto == 202.3
        assert original.preliminary_result == 155

        for sources, netto, brutto, januar, februar in [
            (['woocommerce'], 120, 142.8, 50, 70),
            (['manual', 'beispielquelle'], 50, 59.5, 30, 20),
            (['woocommerce', 'manual', 'vision'], 150, 178.5, 80, 70),
            ([], 0, 0, 0, 0),
            (["' OR 1=1 --"], 0, 0, 0, 0),
        ]:
            regeln(monkeypatch, tmp_path, {'cockpit_umsatz_quellen': sources})
            result = await cockpit.fetch_finance_cockpit_summary(db, 2030)
            assert result.total_revenue_netto == netto
            assert result.total_revenue_brutto == brutto
            assert result.preliminary_result == netto - 15
            assert result.total_business_expenses_netto == 15
            assert result.effective_statement_totals.revenue_netto == netto
            assert result.effective_statement_totals.preliminary_result == netto - 15
            assert [m.revenue_netto for m in result.months] == [januar, februar] + [0] * 10
            assert [m.revenue_brutto for m in result.months] == [round(januar * 1.19, 2), round(februar * 1.19, 2)] + [0] * 10
            assert [m.preliminary_result for m in result.months] == [januar - 10, februar - 5] + [None] * 10
            if sources == ['woocommerce']:
                # Der unveränderte Standardpfad des Rechnungsrepositorys entspricht der Referenz.
                reference = await cockpit.fetch_woocommerce_revenue_summary(db, 2030)
                assert result.total_revenue_netto == reference.total_netto
                assert result.total_revenue_brutto == reference.total_brutto
                assert [m.revenue_netto for m in result.months] == [m.netto for m in reference.months]

        regeln(monkeypatch, tmp_path, {'cockpit_umsatz_quellen': 'ungültiger Typ'})
        assert asdict(await cockpit.fetch_finance_cockpit_summary(db, 2030)) == asdict(original)
