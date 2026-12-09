"""Richtung kategorisierter FYRST-Arbeitsdateien (Beträge ohne Vorzeichen)."""
from __future__ import annotations

from app.services.fyrst_csv_import import parse_fyrst_csv_bytes

KOPF = 'Datum;Betrag;Empfaenger_Auftraggeber;Verwendungszweck;Kategorie;Rechnung_Status;Anmerkung'


def _parse(*zeilen: str):
    daten = '\n'.join([KOPF, *zeilen]).encode('utf-8-sig')
    ergebnis = parse_fyrst_csv_bytes(daten)
    assert ergebnis.format == 'fyrst_categorized'
    return ergebnis.rows


def test_ausgabekategorien_ohne_vorzeichen_sind_ausgang():
    rows = _parse(
        '2.5.2030;30,00;Anthropic;;SOFTWAREABO;vorhanden;',
        '3.5.2030;10,00;Deutsche Bank AG;;BANKGEBUEHREN;nicht erforderlich;',
        '4.5.2030;20,00;DHL;;VERSAND_LOGISTIK;vorhanden;',
        '5.5.2030;1000;Max Mustermann;;PRIVATENTNAHME;nicht erforderlich;',
        '6.5.2030;40;Tankstelle;;KRAFTSTOFF;nicht erforderlich;',
        '7.5.2030;80;Kanzlei;;BUCHHALTUNG_STEUER;vorhanden;',
    )
    assert [r.direction for r in rows] == ['outflow'] * 6
    assert all(r.is_valid for r in rows)


def test_einnahme_ist_eingang():
    rows = _parse('2.5.2030;1200,00;Max Mustermann;;BETRIEBSEINNAHME;vorhanden;')
    assert rows[0].direction == 'inflow' and rows[0].is_valid


def test_zweiseitige_oder_unbekannte_kategorie_wird_nicht_geraten():
    rows = _parse(
        '2.5.2030;500;Darlehen;;FINANZIERUNG;nicht erforderlich;',
        '3.5.2030;20;Rücksendung;;INTERN;nicht erforderlich;',
        '4.5.2030;300;Finanzamt;;STEUER_ZAHLUNG;nicht erforderlich;',
        '5.5.2030;10;Irgendwer;;NEUE_KATEGORIE;;',
    )
    assert [r.direction for r in rows] == [None] * 4
    assert not any(r.is_valid for r in rows)
    assert all('Keine Richtung erkannt.' in (r.error_message or '') for r in rows)


def test_ausdrueckliches_minus_bleibt_ausgang_widerspruch_wird_gemeldet():
    rows = _parse(
        '2.5.2030;-300;Finanzamt;;STEUER_ZAHLUNG;;',
        '3.5.2030;-5;Kunde;;BETRIEBSEINNAHME;;',
        '4.5.2030;-9,99;Anbieter;;SOFTWAREABO;;',
    )
    assert [r.direction for r in rows] == ['outflow', None, 'outflow']
