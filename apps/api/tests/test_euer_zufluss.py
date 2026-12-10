"""Kontoauszug-EÜR ausschließlich mit erfundenen Testumsätzen."""
from decimal import Decimal
import json

import aiosqlite
import pytest

from app.services.euer_zufluss import KATEGORIEN, _privat_empfänger, euer_monate, kanzleiwert, klassifiziere


@pytest.fixture(autouse=True)
def ohne_regeldatei(monkeypatch):
    monkeypatch.setenv('FYNESTRA_RULES_FILE', '')


@pytest.fixture
def regeldatei(tmp_path, monkeypatch):
    pfad = tmp_path / 'regeln.json'
    pfad.write_text(json.dumps({
        'owner_names': ['Erika Muster'],
        'euer_privat_empfaenger': [
            ['[', 'Ungültiges Muster'],
            ['x*', 'Trifft den leeren Text und damit jeden Empfänger'],
            ['Musterkasse Gesundheit', 'Private Krankenversicherung'],
        ],
    }), encoding='utf-8')
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(pfad))
    return pfad


@pytest.mark.parametrize('name,vwz,betrag,kategorie', [
    ('Testkunde', 'Rechnung', '119.19', 'betrieb'),
    ('Finanzamt', 'UVA 2026', '-19.19', 'ust'),
    ('Finanzamt', 'Umsatzsteuer Erstattung', '10.05', 'ust'),
    ('Stadtkasse', 'Gewerbesteuer', '-50', 'gewst'),
    ('Finanzamt', 'Einkommensteuer', '-50', 'est'),
    ('Erika Muster', 'Überweisung', '-100', 'betrieb'),
    ('ABRECHNUNG KARTE', 'ARAL', '-80', 'privat'),
    ('Harald Muster', 'Rechnung', '321.45', 'betrieb'),
    ('Testkunde', 'Projekt JET Rechnung total BP 2026', '123', 'betrieb'),
    ('ABRECHNUNG KARTE', 'ARAL', '80', 'betrieb'),
    ('Finanzamt', 'Säumniszuschlag Umsatzsteuer', '-17.25', 'ust'),
    ('Finanzamt', 'Säumniszuschlag Gewerbesteuer und Umsatzsteuer', '-17.25', 'unklar'),
    ('Finanzamt', 'Erstattungszins Gewerbesteuer', '17.25', 'unklar'),
])
def test_klassifikation(name, vwz, betrag, kategorie):
    assert klassifiziere(name, vwz, Decimal(betrag))[0] == kategorie


@pytest.mark.asyncio
async def test_monate_formel_centgenau_und_fehlende_richtung(regeldatei):
    async with aiosqlite.connect(':memory:') as db:
        await db.execute('CREATE TABLE company_profile (inhaber TEXT)')
        await db.execute('CREATE TABLE bank_transaction '
                         '(date TEXT, month INTEGER, year INTEGER, counterparty TEXT, '
                         'purpose TEXT, amount REAL, direction TEXT)')
        await db.executemany('INSERT INTO bank_transaction VALUES (?, ?, ?, ?, ?, ?, ?)', [
            ('2026-01-03', 1, 2026, 'Testkunde', 'Rechnung', 119.19, 'inflow'),
            ('2026-01-04', 1, 2026, 'Lieferant', 'Material', 20.10, 'outflow'),
            ('2026-01-05', 1, 2026, 'Finanzamt', 'UVA', 19.19, 'outflow'),
            ('2026-01-06', 1, 2026, 'Finanzamt', 'Umsatzsteuer Erstattung', 10.05, 'inflow'),
            ('2026-01-07', 1, 2026, 'Stadtkasse', 'GewSt', 50, 'outflow'),
            ('2026-01-08', 1, 2026, 'Finanzamt', 'ESt', 50, 'outflow'),
            ('2026-01-09', 1, 2026, 'Erika Muster', '', 100, 'outflow'),
            ('2026-01-10', 1, 2026, 'ABRECHNUNG KARTE', 'ARAL\nTankstelle', 80, 'outflow'),
            ('2026-01-11', 1, 2026, 'Finanzamt', 'ESt und USt', 30, 'outflow'),
            ('2026-01-31', 1, 2026, None, None, 999, None),
            ('2026-02-02', 2, 2026, None, None, 0.1, 'inflow'),
            ('2026-02-01', 2, 2026, 'Kunde', '', 0.2, 'inflow'),
            ('2026-02-03', 2, 2026, 'Lieferant', '', 0.3, 'outflow'),
            ('2026-03-01', 3, 2026, 'Kunde', '', 999, None),
            ('2025-01-01', 1, 2025, 'Kunde', '', 999, 'inflow'),
        ])
        await db.execute('PRAGMA query_only = ON')
        vorher = db.total_changes
        monate = await euer_monate(db, 2026)
        assert db.total_changes == vorher
        assert list(monate) == [1, 2, 3]
        januar = monate[1]
        assert januar['ergebnis'] == Decimal('89.95')
        assert januar['betrieb_ein'] == Decimal('119.19')
        assert januar['betrieb_aus'] == Decimal('-20.1')
        assert januar['ust_ein'] == Decimal('10.05')
        assert januar['ust_aus'] == Decimal('-19.19')
        assert januar['privat_aus'] == Decimal('-180')
        assert januar['gewst_aus'] == Decimal('-50')
        assert januar['est_aus'] == Decimal('-50')
        assert januar['unklar_aus'] == Decimal('-30')
        assert januar['anzahl'] == 9
        assert januar['unklar_anzahl'] == 1
        assert januar['ohne_richtung'] == 1
        assert januar['stand'] == '2026-01-31'
        assert monate[2]['ergebnis'] == Decimal('0')
        assert monate[2]['stand'] == '2026-02-03'
        assert monate[3]['anzahl'] == 0
        assert monate[3]['ohne_richtung'] == 1
        assert monate[3]['ergebnis'] == Decimal('0')
        assert all(isinstance(m[f'{k}_{seite}'], Decimal) for m in monate.values()
                   for k in KATEGORIEN for seite in ('ein', 'aus'))
        assert await euer_monate(db, 2027) == {}


def test_kartenzahlung_aus_zeitstempel_im_verwendungszweck():
    from app.services.euer_zufluss import _umsatzart
    vwz = 'TOTAL Tankstelle//Musterort/DE 08-04-2031T09:15:22'
    assert _umsatzart(vwz) == 'Kartenzahlung'
    assert _umsatzart('SVWZ+Testauftrag 12345') == ''
    assert klassifiziere('Musterbank', vwz, Decimal('-42.37'), _umsatzart(vwz))[0] == 'privat'
    assert klassifiziere('Musterbank', vwz, Decimal('-42.37'), '')[0] == 'betrieb'


@pytest.mark.asyncio
async def test_private_empfänger_aus_regeln_und_profil(regeldatei):
    async with aiosqlite.connect(':memory:') as db:
        await db.execute('CREATE TABLE company_profile (inhaber TEXT)')
        await db.execute("INSERT INTO company_profile VALUES ('Max (Muster)')")
        await db.execute('PRAGMA query_only = ON')
        muster = await _privat_empfänger(db)
        for name in ('ERIKA   MUSTER', 'Max (Muster)', 'MUSTERKASSE GESUNDHEIT'):
            assert klassifiziere(name, '', Decimal('-75'), privat_empfaenger=muster)[0] == 'privat'
        assert klassifiziere('Max Muster', '', Decimal('-75'), privat_empfaenger=muster)[0] == 'betrieb'
        assert klassifiziere('Testlieferant', 'Erika Muster', Decimal('-75'), privat_empfaenger=muster)[0] == 'betrieb'
        assert len(muster) == 3


@pytest.mark.asyncio
async def test_einteiliger_inhabername_trifft_nur_ganze_wörter():
    async with aiosqlite.connect(':memory:') as db:
        await db.execute('CREATE TABLE company_profile (inhaber TEXT)')
        await db.execute("INSERT INTO company_profile VALUES ('Muster')")
        muster = await _privat_empfänger(db)
        assert klassifiziere('Muster', '', Decimal('-75'), privat_empfaenger=muster)[0] == 'privat'
        assert klassifiziere('Musterfirma GmbH', '', Decimal('-75'), privat_empfaenger=muster)[0] == 'betrieb'


@pytest.mark.asyncio
async def test_ohne_regeldatei_und_profil_keine_privaten_empfänger():
    async with aiosqlite.connect(':memory:') as db:
        await db.execute('CREATE TABLE company_profile (inhaber TEXT)')
        muster = await _privat_empfänger(db)
        assert muster == []
        for name in ('Erika Muster', 'Musterkasse Gesundheit', 'Max Muster'):
            assert klassifiziere(name, '', Decimal('-75'), privat_empfaenger=muster)[0] == 'betrieb'


@pytest.mark.parametrize('änderung', [
    {'jahr': None}, {'jahr': True}, {'jahr': 2026.0}, {'jahr': 2025},
    {'bis_monat': None}, {'bis_monat': 0}, {'bis_monat': 13},
    {'bis_monat': True}, {'bis_monat': 3.5}, {'bis_monat': '3'},
    {'ergebnis': None}, {'ergebnis': True}, {'ergebnis': '12.34'},
    {'ergebnis': float('nan')}, {'ergebnis': float('inf')}, {'ergebnis': float('-inf')},
    {'nicht_abziehbare_gewst': None}, {'nicht_abziehbare_gewst': False},
    {'nicht_abziehbare_gewst': '12.34'}, {'nicht_abziehbare_gewst': float('nan')},
    {'nicht_abziehbare_gewst': float('inf')}, {'nicht_abziehbare_gewst': float('-inf')},
    {'quelle': None}, {'quelle': 123},
])
def test_kanzleiwert_ignoriert_ungültige_einträge(tmp_path, monkeypatch, änderung):
    eintrag = {'jahr': 2026, 'bis_monat': 3, 'ergebnis': 123.45, 'quelle': 'Testauswertung'}
    pfad = tmp_path / 'regeln.json'
    pfad.write_text(json.dumps({'euer_kanzleiwerte': [None, [], 42, {**eintrag, **änderung}]}), encoding='utf-8')
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(pfad))
    assert kanzleiwert(2026) is None


@pytest.mark.parametrize('fehlend', ['jahr', 'bis_monat', 'ergebnis', 'quelle'])
def test_kanzleiwert_ignoriert_fehlende_pflichtfelder(tmp_path, monkeypatch, fehlend):
    eintrag = {'jahr': 2026, 'bis_monat': 3, 'ergebnis': 123.45, 'quelle': 'Testauswertung'}
    del eintrag[fehlend]
    pfad = tmp_path / 'regeln.json'
    pfad.write_text(json.dumps({'euer_kanzleiwerte': [eintrag]}), encoding='utf-8')
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(pfad))
    assert kanzleiwert(2026) is None


@pytest.mark.parametrize('monate', [(1, 12, 3), (12, 3, 1)])
def test_kanzleiwert_größter_monat_und_decimal(tmp_path, monkeypatch, monate):
    pfad = tmp_path / 'regeln.json'
    pfad.write_text(json.dumps({'euer_kanzleiwerte': [
        {'jahr': 2026, 'bis_monat': monat, 'ergebnis': -123.45, 'quelle': 'Testauswertung'}
        for monat in monate
    ]}), encoding='utf-8')
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(pfad))
    assert kanzleiwert(2026) == {
        'jahr': 2026, 'bis_monat': 12, 'ergebnis': Decimal('-123.45'),
        'nicht_abziehbare_gewst': Decimal('0'), 'quelle': 'Testauswertung',
    }
    assert kanzleiwert(2027) is None


def test_kanzleiwert_ohne_regeldatei():
    assert kanzleiwert(2026) is None
