"""Tests fuer den fachlichen Dedup-Zweitschluessel (beleg_dedup_key).

Kern: derselbe Beleg muss aus dem ALTEN Belegdatenbank-Dateinamen (langer Anbieter) UND dem NEUEN
ziel_dateiname (gemappter Kurz-Anbieter) denselben semantic_key liefern - der Anbieter darf den
Schluessel NICHT beeinflussen (Parity-Risiko aus dem Plan).
"""
from app.services import beleg_dedup_key as k


def test_parse_neues_schema_mit_belegnr_und_betrag():
    assert k.parse_canonical_filename('20250606_EK_Beispiel-Verpackung-GmbH_7001_123,45EUR.pdf') == (
        '7001', '123,45EUR')


def test_parse_ohne_belegnr_gibt_betrag_aber_keinen_key():
    # Token vor dem Betrag ist der Anbieter (Index 2) -> keine Belegnr.
    assert k.parse_canonical_filename('20260315_EK_Anbieter_12,34EUR.pdf') == (None, '12,34EUR')
    assert k.key_from_filename('20260315_EK_Anbieter_12,34EUR.pdf') is None


def test_parse_ohne_betrag_gibt_nichts():
    assert k.parse_canonical_filename('20250731_ER_Booking_unbek.pdf') == (None, None)
    assert k.key_from_filename('20250731_ER_Booking_unbek.pdf') is None


def test_parity_alt_vs_neu_gleicher_key_trotz_anbieter_divergenz():
    alt = k.key_from_filename('20250606_EK_Beispiel-Verpackung-GmbH_7001_123,45EUR.pdf')
    neu = k.key_from_filename('20260101_EK_Beispiel_7001_123,45EUR.pdf')
    assert alt == neu == '7001|123,45EUR'


def test_fremdwaehrung_bleibt_teil_des_keys():
    assert k.key_from_filename('20250204_EK_Muster-Mobilfunk-AG_90000000000001_-3,00CHF.pdf') == (
        '90000000000001|3,00CHF')
    # EUR und USD gleicher Nummer sind verschiedene Belege.
    assert k.key_from_filename('20250917_ER_Anbieter_RE-9988_5,00USD.pdf') != \
        k.key_from_filename('20250917_ER_Anbieter_RE-9988_5,00EUR.pdf')


def test_generische_kurze_belegnr_wird_verworfen():
    # '1' ist zu generisch (Kollisions-Laerm) -> kein Schluessel, nur SHA greift.
    assert k.normalize_beleg_nr('1') is None
    assert k.key_from_filename('20260101_EK_Anbieter_1_50,00EUR.pdf') is None


def test_ziffernlose_belegnr_wird_verworfen():
    assert k.normalize_beleg_nr('Rechnung') is None
    assert k.normalize_beleg_nr('unbek') is None


def test_semantic_key_braucht_beide_komponenten():
    assert k.semantic_key('7001', None) is None
    assert k.semantic_key(None, '123,45EUR') is None
    assert k.semantic_key('7001', '123,45EUR') == '7001|123,45EUR'


def test_betrag_format_kanonisch_und_idx_suffix_ignoriert():
    # idx-Suffix (mehrere Anhaenge) nach dem Betrag stoert die Erkennung nicht.
    assert k.parse_canonical_filename('20250606_EK_Anbieter_RE-9988_1.234,50EUR_2.pdf') == (
        'RE-9988', '1.234,50EUR')
