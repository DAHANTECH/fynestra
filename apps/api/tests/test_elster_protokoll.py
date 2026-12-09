"""ELSTER-Übertragungsprotokoll: Auslesen und Abgleich (Teilauftrag 1, reine Logik).

Fixtures enthalten ausschließlich synthetische Protokollwerte im pdfplumber-Textformat.
"""
from decimal import Decimal
from pathlib import Path

import pytest

from app.services.elster_protokoll import (
    KEIN_PROTOKOLL,
    ProtokollFehler,
    Sollfassung,
    abgleichen,
    kennzahlen_aus_meldung,
    meldung_aus_kennzahlen,
    protokoll_aus_text,
)

_FIX = Path(__file__).resolve().parent / 'fixtures' / 'elster_protokoll'
BERICHTIGUNG = (_FIX / 'juli_2026_berichtigung_14-08-2026.txt').read_text(encoding='utf-8')
ERSTMELDUNG = (_FIX / 'juli_2026_erstmeldung_14-08-2026.txt').read_text(encoding='utf-8')

D = Decimal
ZWEITE_BERICHTIGUNG = {'81': D('4200'), '43': D('1500'), '46': D('300'), '47': D('57.00'),
                       '84': D('600'), '85': D('114.00'), '66': D('1100.00'), '67': D('171.00'),
                       '83': D('-302.00')}


def _soll(kennzahlen, berichtigt=True):
    return Sollfassung(quelle='meldung', ref_id='x', zeitpunkt='2026-09-11 09:00:00',
                       berichtigt=berichtigt, kennzahlen=kennzahlen)


def _abgleich(protokoll, soll, steuernummer='12/345/67890'):
    return abgleichen(protokoll, soll, steuernummer_soll=steuernummer,
                      period_year=2026, period_kind='monat', period_index=7)


def test_juli_berichtigung_wird_vollständig_gelesen():
    p = protokoll_aus_text(BERICHTIGUNG)
    assert p.transferticket == 'synthetisch00000000000000000002'
    assert p.eingang_server_at == '2026-08-18T11:30:00'
    assert p.steuernummer == '12/345/67890'
    assert (p.jahr, p.period_kind, p.period_index) == (2026, 'monat', 7)
    assert p.berichtigt is True
    assert p.kennzahlen == {'81': D('4200'), '43': D('1500'), '66': D('400.50'), '83': D('397.50')}
    assert p.ganze_euro == {'81', '43'}


def test_umgebrochene_kennzahlzeile_endet_trotzdem_auf_euro():
    # Kz 43 und Kz 66 stehen hinter einem mehrzeiligen Text; der Betrag hängt an der ersten Zeile.
    p = protokoll_aus_text(BERICHTIGUNG)
    assert p.kennzahlen['43'] == D('1500')
    assert p.kennzahlen['66'] == D('400.50')
    # "§ 4 43 1.500 €": die 4 aus dem Paragraphen ist keine Kennzahl.
    assert '4' not in p.kennzahlen


def test_erstmeldung_ist_nicht_berichtigt():
    p = protokoll_aus_text(ERSTMELDUNG)
    assert p.transferticket == 'synthetisch00000000000000000001'
    assert p.eingang_server_at == '2026-08-18T10:00:00'
    assert p.berichtigt is False
    assert p.kennzahlen['66'] == D('410.25')
    assert p.kennzahlen['83'] == D('387.75')


def test_ohne_transferticket_kein_protokoll():
    ohne = '\n'.join(z for z in BERICHTIGUNG.splitlines() if 'Transferticket' not in z)
    with pytest.raises(ProtokollFehler) as fehler:
        protokoll_aus_text(ohne)
    assert str(fehler.value) == KEIN_PROTOKOLL


def test_fehlender_eingang_ist_unvollständig():
    ohne = BERICHTIGUNG.replace('Eingang auf Server: 18.08.2026, 11:30:00', '')
    with pytest.raises(ProtokollFehler, match='Eingang auf Server fehlt'):
        protokoll_aus_text(ohne)


def test_negativer_überschuss_und_quartal():
    text = (BERICHTIGUNG.replace('Zeitraum Juli', 'Zeitraum 1. Kalendervierteljahr')
            .replace('Überschuss 83 397,50 €', 'Überschuss 83 -1.302,00 €'))
    p = protokoll_aus_text(text)
    assert (p.period_kind, p.period_index) == ('quartal', 1)
    assert p.kennzahlen['83'] == D('-1302.00')


def test_abgleich_gleich_ohne_abweichung():
    p = protokoll_aus_text(BERICHTIGUNG)
    soll = _soll({'81': D('4200'), '43': D('1500'), '66': D('400.50'), '83': D('397.50'), '61': D('0')})
    assert _abgleich(p, soll) == []


def test_abgleich_gegen_zweite_berichtigung_nennt_kz66_und_kz83():
    p = protokoll_aus_text(BERICHTIGUNG)
    abw = {a['feld']: a for a in _abgleich(p, _soll(ZWEITE_BERICHTIGUNG))}
    assert abw['Kz 66'] == {'feld': 'Kz 66', 'soll': '1.100,00 €', 'ist': '400,50 €'}
    assert abw['Kz 83'] == {'feld': 'Kz 83', 'soll': '-302,00 €', 'ist': '397,50 €'}
    # Was nur die Sollfassung kennt, fehlt im Protokoll.
    assert abw['Kz 47'] == {'feld': 'Kz 47', 'soll': '57,00 €', 'ist': None}
    assert abw['Kz 46']['soll'] == '300 €'
    assert set(abw) == {'Kz 46', 'Kz 47', 'Kz 66', 'Kz 67', 'Kz 83', 'Kz 84', 'Kz 85'}


def test_abgleich_kennzahl_fehlt_im_protokoll():
    p = protokoll_aus_text(BERICHTIGUNG)
    soll = _soll({'81': D('4200'), '43': D('1500'), '66': D('400.50'), '67': D('12.00'), '83': D('397.50')})
    assert _abgleich(p, soll) == [{'feld': 'Kz 67', 'soll': '12,00 €', 'ist': None}]


def test_abgleich_euro_genau_bei_bemessung_centgenau_bei_steuer():
    p = protokoll_aus_text(BERICHTIGUNG)
    # Bemessung mit Cent in der Meldung: ELSTER rundet auf volle Euro ab, das ist gleich.
    soll = _soll({'81': D('4200.87'), '43': D('1500'), '66': D('400.50'), '83': D('397.50')})
    assert _abgleich(p, soll) == []
    # Ein Cent bei der Vorsteuer ist eine Abweichung.
    soll = _soll({'81': D('4200'), '43': D('1500'), '66': D('400.51'), '83': D('397.50')})
    assert _abgleich(p, soll) == [{'feld': 'Kz 66', 'soll': '400,51 €', 'ist': '400,50 €'}]


def test_abgleich_falsche_steuernummer_und_berichtigt():
    p = protokoll_aus_text(BERICHTIGUNG)
    soll = _soll({'81': D('4200'), '43': D('1500'), '66': D('400.50'), '83': D('397.50')}, berichtigt=False)
    abw = _abgleich(p, soll, steuernummer='12/345/67891')
    assert {'feld': 'Steuernummer', 'soll': '12/345/67891', 'ist': '12/345/67890'} in abw
    assert {'feld': 'Kz 10 (berichtigte Anmeldung)', 'soll': 'Nein', 'ist': 'Ja'} in abw
    # Ohne hinterlegte Steuernummer gibt es keinen stillen Treffer.
    assert _abgleich(p, _soll(soll.kennzahlen), steuernummer=None)[0]['soll'] == 'nicht hinterlegt'


def test_abgleich_falscher_zeitraum():
    p = protokoll_aus_text(BERICHTIGUNG)
    abw = abgleichen(p, _soll(p.kennzahlen), steuernummer_soll='12/345/67890',
                     period_year=2026, period_kind='monat', period_index=8)
    assert abw == [{'feld': 'Zeitraum', 'soll': 'August', 'ist': 'Juli'}]


def test_kennzahlen_aus_meldung_liest_spalten_ohne_spalte_und_berichtigung():
    zeile = {'kz81_base': 4200.0, 'kz81_tax': 798.00, 'kz37_summe_ust': 969.0, 'kz43_base': 1500.0,
             'kz66_vorsteuer': 1100.00, 'kz67': 171.00, 'kz83_zahllast': -302.00,
             'kz84_base': 600.0, 'kz84_tax': 114.00, 'kz61': None}
    provenance = {'kz46_base_ohne_spalte': 300, 'kz47_tax_ohne_spalte': 57.00, 'berichtigung': 2}
    assert kennzahlen_aus_meldung(zeile, provenance) == ZWEITE_BERICHTIGUNG


def test_meldung_aus_kennzahlen_berechnet_die_synthetische_zweite_berichtigung():
    # Gegenrechnung: 4200 × 19 % = 798; 798 + 57 + 114 = 969.
    spalten, zusatz = meldung_aus_kennzahlen(ZWEITE_BERICHTIGUNG)
    assert spalten['kz81_tax'] == 798.00
    assert spalten['kz37_summe_ust'] == 969.00
    assert spalten['kz84_tax'] == 114.00
    assert zusatz['kz46_base_ohne_spalte'] == 300.0
    assert zusatz['kz47_tax_ohne_spalte'] == 57.00
