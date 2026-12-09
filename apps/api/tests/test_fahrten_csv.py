"""Ausschließlich erfundene Fahrten und Tankbuchungen."""
from pathlib import Path

import pytest
from app.services.fahrten_csv import CsvFehler, parse_csv

FIXTURES = Path(__file__).parent / 'fixtures' / 'fahrten'


def test_musterdateien_und_bom():
    p = parse_csv(b'\xef\xbb\xbf' + (FIXTURES / 'fahrten_beispiel.csv').read_bytes(), 'fahrten')
    assert len(p['zeilen']) == 3
    assert p['zeilen'][0]['daten']['datum'] == '2026-02-03'
    assert p['zeilen'][0]['daten']['km'] == '142.5'
    assert p['zeilen'][2]['daten']['betrieblich'] == 0
    assert len(parse_csv((FIXTURES / 'tankbuchungen_beispiel.csv').read_bytes(), 'tankbuchungen')['zeilen']) == 2


@pytest.mark.parametrize('wert,erwartet', [('ja', 1), ('nein', 0), ('1', 1), ('0', 0), ('privat', 0), ('true', 1), ('false', 0), ('geschäftlich', 1), ('betrieblich', 1)])
def test_betriebliche_zuordnung(wert, erwartet):
    p = parse_csv(f'datum,km,betrieblich\n2026-02-03,12.5,{wert}\n'.encode(), 'fahrten')
    assert p['zeilen'][0]['daten']['betrieblich'] == erwartet


def test_aliase_uhrzeiten_tausenderpunkt_gesamt():
    p = parse_csv('Datum;Start;Stopp;Von;Nach;Strecke (km);Typ\n03.02.2026;8:15;12:30;Funkelquell;Wolkensteg;2.085,75;geschäftlich\nGesamt;;;;;2.086,00;\n'.encode(), 'fahrten')
    d = p['zeilen'][0]['daten']
    assert (d['abfahrt'], d['ankunft'], d['start'], d['km']) == ('08:15', '12:30', 'Funkelquell', '2085.75')
    assert len(p['warnungen']) == 1


def test_identische_zeilen_und_normalisierte_schluessel():
    a = parse_csv(b'datum;km;betrieblich\n03.02.2026;12,5;ja\n03.02.2026;12,5;ja', 'fahrten')
    b = parse_csv(b'datum;km;betrieblich\n2026-02-03;12.50;1\n2026-02-03;12.50;1', 'fahrten')
    keys = [z['daten']['import_key'] for z in a['zeilen']]
    assert len(set(keys)) == 2
    assert keys == [z['daten']['import_key'] for z in b['zeilen']]


@pytest.mark.parametrize('csv', [b'datum;km\n2026-02-03;12', b'datum;km;km;betrieblich\n2026-02-03;1;2;ja', b'', b'\xff'])
def test_ungueltige_datei(csv):
    with pytest.raises(CsvFehler):
        parse_csv(csv, 'fahrten')


@pytest.mark.parametrize('datum,km,zeit,typ', [('31.02.2026', '1', '08:00', 'ja'), ('2026-02-03', '-1', '', 'ja'), ('2026-02-03', '5000', '', 'ja'), ('2026-02-03', 'NaN', '', 'ja'), ('2026-02-03', '1', '25:01', 'ja'), ('2026-02-03', '1', '', '')])
def test_zeilenfehler_ohne_rohwert(datum, km, zeit, typ):
    p = parse_csv(f'datum;km;abfahrt;betrieblich;zweck\n{datum};{km};{zeit};{typ};GEHEIMER_TESTINHALT'.encode(), 'fahrten')
    z = p['zeilen'][0]
    assert z['status'] == 'fehler' and z['daten'] is None
    assert 'GEHEIMER_TESTINHALT' not in str(p)


def test_tankbetrag_absolut_und_buchungstag():
    p = parse_csv(b'datum;betrag;buchungstag\n2026-02-03;-12,34;2026-02-05', 'tankbuchungen')
    assert p['zeilen'][0]['daten']['betrag'] == '12.34'
    assert p['zeilen'][0]['daten']['buchungstag'] == '2026-02-05'


def test_fyrst_bankcsv_ohne_zufluss():
    p = parse_csv('Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR\n03.03.2026;Funkeltankstelle;EREF+X SVWZ+Tankstelle//Wolkensteg/DE 28-02-2026T09:30:00;-42,50\n03.03.2026;Funkeltankstelle;Erstattung;42,50'.encode(), 'tankbuchungen')
    assert p['zeilen'][0]['daten']['datum'] == '2026-02-28'
    assert p['zeilen'][0]['daten']['uhrzeit'] == '09:30'
    assert p['zeilen'][1]['status'] == 'fehler'


def test_datev_bankcsv_soll_haben():
    p = parse_csv(b'Datum;Empfaenger_Auftraggeber;Verwendungszweck;Soll;Haben\n2026-02-03;Tankstelle;Kauf;12,34;\n2026-02-03;Tankstelle;Kauf;12,34;4', 'tankbuchungen')
    assert p['zeilen'][0]['daten']['betrag'] == '12.34'
    assert p['zeilen'][1]['status'] == 'fehler'
