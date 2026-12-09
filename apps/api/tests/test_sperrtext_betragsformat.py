"""Sperrtexte nennen Beträge im deutschen Format (1.234,56).

Die Monolith-Zeilen des Mailentwurfs bleiben im Format der Referenzdatei: die liest
`_monolith_text_from_reference` englisch und ersetzt dort die Beträge.
"""
from app.repositories.tax_package_bundle_repo import (
    _ausgang_sperrtext,
    _betrag_de,
    _monolith_money_line,
)


def test_betrag_de_trennt_tausender_mit_punkt_und_dezimal_mit_komma():
    assert _betrag_de(1234.56) == '1.234,56'
    assert _betrag_de(1234567.5) == '1.234.567,50'
    assert _betrag_de(-2345.67) == '-2.345,67'
    assert _betrag_de(0) == '0,00'
    assert _betrag_de(None) == '0,00'


def test_ausgang_sperrtext_nennt_den_betrag_deutsch():
    for teilmenge in ('eu_ohne_ust', 'drittland', 'at_ohne_meldung', 'zielland_abweichung'):
        text = _ausgang_sperrtext(teilmenge, 1, 1234.56)
        assert '(1.234,56 EUR netto)' in text
        assert '1,234.56' not in text


def test_monolith_zeile_bleibt_im_format_der_referenzdatei():
    assert _monolith_money_line('Betriebsausgaben:', 1234.56).endswith('1,234.56 EUR')
