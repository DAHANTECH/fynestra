"""Regression: _parse_amount muss Vorzeichen ehrlich lesen.

Bug (Bug-Audit P1): nachgestelltes Minus (DATEV/SAP-Soll '500,00-') warf ValueError -> None
(Ausgabe still verworfen); Unicode-Minus '−49,00' wurde vom Regex entfernt -> +49 (Ausgabe als
Einnahme gelesen). Beides betrifft Import UND Bankanalyse (gemeinsamer Helfer).
"""
import pytest

from app.services.breakeven_import import _parse_amount, _is_ambiguous_thousands


@pytest.mark.parametrize('raw,expected', [
    ('500,00-', -500.0),          # DATEV/SAP-Soll: nachgestelltes Minus
    ('1.234,56-', -1234.56),
    ('−49,00', -49.0),            # echtes Unicode-Minus U+2212
    ('–49,00', -49.0),            # En-Dash U+2013
    ('-500,00', -500.0),          # fuehrendes ASCII-Minus (unveraendert)
    ('500,00', 500.0),            # positiv unveraendert
    ('1.234,56', 1234.56),        # deutsches Tausender + Dezimal
    ('2.000', 2000.0),            # deutscher Tausenderpunkt
    ('180.00', 180.0),            # englischer Dezimalpunkt
    ('1,234.56', 1234.56),        # englisches Format
    ('', None),
    ('-', None),
    ('abc', None),
    ('12-34', None),          # eingebettetes Minus = Trenner, kein Vorzeichen -> ungueltig
    ('2024-06-01', None),     # Datum faelschlich in Betragszelle -> ungueltig, nicht 20240601
])
def test_parse_amount_sign(raw, expected):
    assert _parse_amount(raw) == expected


@pytest.mark.parametrize('raw,expected', [
    ('4.500', True),       # mehrdeutig: deutsch 4500 vs englisch 4,50
    ('4.500-', True),      # nachgestelltes Minus (DATEV-Soll) zaehlt ebenfalls (Codex-B2-Folge)
    ('−4.500', True),      # Unicode-Minus
    ('4.500,00', False),   # mit Komma = eindeutig
    ('1.234.567', False),  # mehrere 3er-Gruppen = eindeutig Tausender
    ('500', False),
])
def test_is_ambiguous_thousands_sign(raw, expected):
    assert _is_ambiguous_thousands(raw) is expected
