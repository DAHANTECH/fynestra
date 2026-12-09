"""Golden-/Regressionstests fuer den kanonischen Gmail-Beleg-Naming-Kern (Option C, Slice 1)."""
from datetime import date

import pytest

from app.services.gmail_beleg_naming import (
    BelegTyp,
    klassifiziere,
    datev_tab,
    format_betrag,
    ziel_dateiname,
)


def test_klassifikation_richtung():
    assert klassifiziere(eigene_ausgangsrechnung=False) is BelegTyp.EK
    assert klassifiziere(eigene_ausgangsrechnung=True) is BelegTyp.AR
    assert klassifiziere(eigene_ausgangsrechnung=False, eigenbeleg=True) is BelegTyp.EB
    # Eigenbeleg schlaegt Ausgangsrechnung (Reihenfolge), und Nicht-Beleg -> SO.
    assert klassifiziere(eigene_ausgangsrechnung=True, eigenbeleg=True) is BelegTyp.EB
    assert klassifiziere(eigene_ausgangsrechnung=True, ist_beleg=False) is BelegTyp.SO


def test_datev_tab_routing():
    assert datev_tab(BelegTyp.EK) == 'Rechnungseingang'
    assert datev_tab(BelegTyp.EB) == 'Rechnungseingang'
    assert datev_tab(BelegTyp.AR) == 'Rechnungsausgang'
    assert datev_tab(BelegTyp.SO) == 'Sonstige'


def test_format_betrag_deutsch():
    assert format_betrag(50.00) == '50,00'
    assert format_betrag(1234.50) == '1.234,50'
    assert format_betrag(23.45) == '23,45'
    assert format_betrag(0) == '0,00'
    assert format_betrag(-321.50) == '321,50'  # Vorzeichen ignoriert
    # Kaufmaennische Rundung (Decimal/HALF_UP), nicht binaeres Float-Runden:
    assert format_betrag(2.675) == '2,68'
    assert format_betrag('2.675') == '2,68'


def test_ziel_dateiname_schema():
    # Eingangsrechnung mit Belegnummer + Betrag
    assert ziel_dateiname(
        datum=date(2026, 2, 10), typ=BelegTyp.EK, anbieter='Anthropic',
        beleg_nr='Invoice-TEST0001-0011', betrag=50.00,
    ) == '20260210_EK_Anthropic_Invoice-TEST0001-0011_50,00EUR.pdf'
    # Ausgangsrechnung (WooCommerce-Self-Billing)
    assert ziel_dateiname(
        datum=date(2026, 1, 1), typ=BelegTyp.AR, anbieter='Erika Musterfrau',
        beleg_nr='WC9100000015', betrag=1234.50,
    ) == '20260101_AR_Erika-Musterfrau_WC9100000015_1.234,50EUR.pdf'
    # Eigenbeleg ohne Belegnummer
    assert ziel_dateiname(
        datum=date(2026, 1, 6), typ=BelegTyp.EB, anbieter='Amazon.de', betrag=23.45,
    ) == '20260106_EB_Amazon.de_23,45EUR.pdf'
    # Mehrere Anhaenge derselben Mail -> idx-Suffix erst ab 2
    assert ziel_dateiname(
        datum=date(2026, 3, 1), typ=BelegTyp.EK, anbieter='Google', betrag=10.0, idx=1,
    ) == '20260301_EK_Google_10,00EUR.pdf'
    assert ziel_dateiname(
        datum=date(2026, 3, 1), typ=BelegTyp.EK, anbieter='Google', betrag=10.0, idx=2,
    ) == '20260301_EK_Google_10,00EUR_2.pdf'
    # Ohne Betrag
    assert ziel_dateiname(
        datum=date(2026, 5, 9), typ=BelegTyp.EK, anbieter='DHL',
    ) == '20260509_EK_DHL.pdf'


def test_slug_haelt_umlaute_und_trennt_unterstrich_nicht_ein():
    # Umlaute bleiben (Fachregel), '_' im Anbieter wird zu '-' (Feldtrenner-Schutz)
    name = ziel_dateiname(datum=date(2026, 2, 1), typ=BelegTyp.EK, anbieter='Muster_Büro GmbH', betrag=5.0)
    assert name == '20260201_EK_Muster-Büro-GmbH_5,00EUR.pdf'
    assert name.count('_') == 3  # Datum_TYP_Anbieter_BetragEUR -> genau 3 Trenner


def test_sonstige_bekommt_keinen_auto_namen():
    with pytest.raises(ValueError):
        ziel_dateiname(datum=date(2026, 1, 1), typ=BelegTyp.SO, anbieter='x')
