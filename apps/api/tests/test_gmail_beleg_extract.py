"""Tests fuer gmail_beleg_extract: Datum/Betrag/RechnungsNr/Aussteller aus PDF-Text (Option C, Slice 3)."""
import json
from datetime import date

from app.services.gmail_beleg_extract import (
    extrahiere_datum,
    extrahiere_betrag,
    extrahiere_rechnungsnr,
    extrahiere_aussteller,
    _parse_betrag,
)

_DE_RECHNUNG = """
Beispiel GmbH
Rechnungsdatum: 15.03.2026
Rechnungsnummer: 2026/701
Rechnungsbetrag: 1.234,50 EUR
"""

# Anthropic: Null-Byte zwischen Invoice-number-Teilen, englisches Datum, USD-Betrag.
_ANTHROPIC = (
    "Anthropic, PBC\n"
    "Date of issue April 10, 2026\n"
    "Invoice number TEST0001" + "\x00" + "0011\n"
    "Amount due $50.00\n"
)


def test_parse_betrag_de_und_en():
    assert _parse_betrag('1.234,50') == 1234.5      # de: Punkt=Tausender, Komma=Dezimal
    assert _parse_betrag('1,234.50') == 1234.5      # en: Komma=Tausender, Punkt=Dezimal
    assert _parse_betrag('50,00') == 50.00
    assert _parse_betrag('50.00') == 50.00
    assert _parse_betrag('abc') is None


def test_extrahiere_datum():
    assert extrahiere_datum(_DE_RECHNUNG) == date(2026, 3, 15)
    assert extrahiere_datum(_ANTHROPIC) == date(2026, 4, 10)         # 'Date of issue April 10, 2026'
    assert extrahiere_datum('2026-01-07 irgendwas') == date(2026, 1, 7)
    assert extrahiere_datum('kein datum hier') is None
    assert extrahiere_datum('Datum 99.99.2026') is None             # unplausibel -> None


def test_extrahiere_betrag_prioritaet_und_range():
    assert extrahiere_betrag(_DE_RECHNUNG) == 1234.5                 # 'Rechnungsbetrag' vor generisch
    assert extrahiere_betrag(_ANTHROPIC) == 50.00                    # '$' / 'Amount due'
    assert extrahiere_betrag('Betrag: 0,20 EUR') is None            # unter 0,50 -> raus
    assert extrahiere_betrag('') is None
    # Tausenderbetrag (Fix gegenueber alter Regex): nicht als Teilbetrag '74.58' lesen
    assert extrahiere_betrag('Rechnungsbetrag: 65.432,10 EUR') == 65432.10
    assert extrahiere_betrag('Gesamtsumme (brutto): 3.210,98 EUR') == 3210.98
    # Ungruppiert vierstellig (kein Tausendertrenner) - darf NICHT auf '165,50' verstuemmeln
    assert extrahiere_betrag('Rechnungsbetrag: 1234,50 EUR') == 1234.50
    assert extrahiere_betrag('Amount due 1234.50 USD') == 1234.50
    # Ueberlanger ungruppierter Betrag -> KEIN Suffix-Match, faellt aus Plausibilitaet -> None
    assert extrahiere_betrag('Rechnungsbetrag: 1111234,50 EUR') is None
    # Ueber-praezise/fehlerhafte Betraege -> KEIN Prefix-Trunkat (rechte Grenze) -> None
    assert extrahiere_betrag('Rechnungsbetrag: 123,456 EUR') is None
    assert extrahiere_betrag('Amount due 123.456 USD') is None


def test_extrahiere_rechnungsnr():
    assert extrahiere_rechnungsnr(_ANTHROPIC) == 'TEST0001-0011'    # Null-Byte -> Bindestrich
    assert extrahiere_rechnungsnr(_DE_RECHNUNG) == '2026-701'       # '2026/701' -> '2026-701'
    assert extrahiere_rechnungsnr('keine nummer') is None


def test_extrahiere_aussteller(monkeypatch, tmp_path):
    monkeypatch.delenv('FYNESTRA_RULES_FILE', raising=False)
    assert extrahiere_aussteller(_DE_RECHNUNG) == 'unbekannt'
    rules = tmp_path / 'rules.json'
    rules.write_text(json.dumps({'issuer_aliases': [['Beispiel', 'Beispiel']]}))
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(rules))
    assert extrahiere_aussteller(_DE_RECHNUNG) == 'Beispiel'
    assert extrahiere_aussteller(_ANTHROPIC) == 'Anthropic'
    assert extrahiere_aussteller('voellig unbekannter Absender', fallback='mail.example.com') == 'mail.example.com'
