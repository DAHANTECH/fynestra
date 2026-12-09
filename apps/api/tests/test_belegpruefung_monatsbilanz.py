"""Reine Unit-Tests der Monatsbilanz-Logik der Belegprüfung - ohne Datenbank.

`baue_monatsbilanz` ist bewusst als reine Funktion geschnitten (siehe Docstring
dort), damit ihre Semantik hier ohne DB-Fixtures geprüft werden kann. Die
Hilfsfunktionen aus `beleg_pruefung_anreicherung` liefern die Bausteine
(`fall_monat` je Fall), auf denen sie aufbaut.
"""
from app.services.beleg_pruefung_anreicherung import (
    BelegAnzeige,
    _datum_aus_herkunft,
    _iso_datum,
    fall_monat,
)
from app.services.beleg_pruefung_monatsbilanz import (
    STATUS_KEINE,
    STATUS_TEIL,
    STATUS_VOLL,
    _beleg_ids,
    baue_monatsbilanz,
)


class TestIsoDatum:
    """`invoice_date` ist schemaseitig freies TEXT - `_iso_datum` ist die einzige Stelle, die vor einem geratenen Monat aus Zeichensalat schützt."""

    def test_reines_iso_datum_wird_durchgereicht(self):
        assert _iso_datum('2025-10-15') == '2025-10-15'

    def test_datum_mit_uhrzeit_wird_auf_den_tag_gekuerzt(self):
        """Ein Zeitstempel darf den Monat nicht verfälschen."""
        assert _iso_datum('2025-10-15T09:30') == '2025-10-15'

    def test_leerer_text_ergibt_kein_datum(self):
        assert _iso_datum('') is None

    def test_none_ergibt_kein_datum(self):
        assert _iso_datum(None) is None

    def test_unparsbares_wort_ergibt_kein_datum(self):
        """Sonst würde ein Wert wie 'Oktober' über [:10] einen Fantasie-Monat liefern."""
        assert _iso_datum('Oktober') is None

    def test_deutsches_datumsformat_wird_nicht_geraten(self):
        """Ein nicht-ISO-Format zählt ehrlich als 'kein Datum', statt falsch geparst zu werden."""
        assert _iso_datum('15.10.2025') is None

    def test_sentinel_datum_jahr_eins_ergibt_kein_datum(self):
        """'0001-01-01' ist syntaktisch ein gültiges ISO-Datum, aber fachlich unmöglich - ohne die Jahresgrenze würde `fall_monat` ihn als frühestes Datum der Gruppe missbrauchen."""
        assert _iso_datum('0001-01-01') is None

    def test_datum_kurz_vor_der_unteren_grenze_ergibt_kein_datum(self):
        assert _iso_datum('1999-12-31') is None

    def test_datum_am_unteren_rand_wird_durchgereicht(self):
        assert _iso_datum('2000-01-01') == '2000-01-01'

    def test_datum_am_oberen_rand_wird_durchgereicht(self):
        assert _iso_datum('2100-12-31') == '2100-12-31'

    def test_datum_kurz_nach_der_oberen_grenze_ergibt_kein_datum(self):
        assert _iso_datum('2101-01-01') is None


class TestDatumAusHerkunft:
    """Notweg für Belege ohne Rechnungsdatum über den Herkunft-Dateinamen 'JJJJMMTT_...'."""

    def test_gueltiges_datum_wird_aus_dem_praefix_gezogen(self):
        assert _datum_aus_herkunft('20251015_beleg.pdf') == '2025-10-15'

    def test_acht_ziffern_ohne_gueltiges_kalenderdatum_ergeben_kein_datum(self):
        """Acht Ziffern sind noch kein Datum ('20259999_') - der Monat 99 existiert nicht."""
        assert _datum_aus_herkunft('20259999_x.pdf') is None

    def test_dateiname_ohne_praefix_ergibt_kein_datum(self):
        assert _datum_aus_herkunft('beleg.pdf') is None

    def test_none_ergibt_kein_datum(self):
        assert _datum_aus_herkunft(None) is None

    def test_sentinel_datum_im_dateinamen_ergibt_kein_datum(self):
        """Dieselbe Jahresgrenze wie bei `_iso_datum` gilt auch für den Notweg über den Dateinamen - sonst wäre die Grenze nur ein halber Schutz."""
        assert _datum_aus_herkunft('00010101_beleg.pdf') is None

    def test_datum_am_unteren_rand_wird_aus_dem_dateinamen_gezogen(self):
        assert _datum_aus_herkunft('20000101_beleg.pdf') == '2000-01-01'

    def test_datum_nach_der_oberen_grenze_im_dateinamen_ergibt_kein_datum(self):
        assert _datum_aus_herkunft('21010101_beleg.pdf') is None


class TestFallMonat:
    """Fachregel D5: bei Widerspruchsfällen ohne festen Keeper gewinnt das früheste Datum der Gruppe."""

    def test_fruehestes_datum_der_gruppe_gewinnt(self):
        anzeige = {
            'GUID-A': BelegAnzeige(name=None, betrag=None, datum='2025-08-20'),
            'GUID-B': BelegAnzeige(name=None, betrag=None, datum='2025-06-01'),
        }
        assert fall_monat(['GUID-A', 'GUID-B'], anzeige) == '2025-06'

    def test_leere_beleg_ids_ergeben_keinen_monat(self):
        assert fall_monat([], {}) is None

    def test_guids_ohne_bekanntes_datum_ergeben_keinen_monat(self):
        anzeige = {'GUID-A': BelegAnzeige(name=None, betrag=None, datum=None)}
        assert fall_monat(['GUID-A'], anzeige) is None

    def test_eine_datierte_guid_traegt_trotz_undatierter_partnerin(self):
        anzeige = {
            'GUID-A': BelegAnzeige(name=None, betrag=None, datum='2025-05-10'),
        }
        assert fall_monat(['GUID-A', 'GUID-B'], anzeige) == '2025-05'

    def test_sentinel_datum_reisst_den_fall_nicht_aus_seinem_echten_monat(self):
        """Der eigentliche Fund: `min()` über die Gruppe nimmt sonst das SENTINEL als frühestes Datum
        (string-kleiner als jedes echte Datum) statt des echten - hier gefiltert schon vor `fall_monat`,
        weil die betroffene GUID durch `_iso_datum` gar kein Datum mehr trägt."""
        anzeige = {
            'GUID-SENTINEL': BelegAnzeige(name=None, betrag=None, datum=_iso_datum('0001-01-01')),
            'GUID-ECHT': BelegAnzeige(name=None, betrag=None, datum=_iso_datum('2025-06-15')),
        }
        assert fall_monat(['GUID-SENTINEL', 'GUID-ECHT'], anzeige) == '2025-06'


class TestBaueMonatsbilanz:
    """Kern der Monatsbilanz - jeder Fall einzeln, weil hier die eigentliche Fachlogik steckt."""

    def test_monat_mit_buchungen_hat_status_voll_und_korrekte_summen(self):
        bilanz = baue_monatsbilanz(
            fall_monate=['2025-06'],
            bank={2025: {6: {'inflow': 100.0, 'outflow': 40.0, 'anzahl': 5}}},
            ohne_richtung={},
            letzter_buchungstag=None,
        )
        monat = bilanz.jahre[0].monate[0]
        assert monat.status == STATUS_VOLL
        assert monat.ein == 100.0
        assert monat.aus == 40.0
        assert monat.saldo == 60.0
        assert monat.bis is None

    def test_fall_monat_ohne_jede_kontobewegung_erscheint_trotzdem_als_gruppe(self):
        """anzahl=0 (kein Eintrag im bank-Dict) darf den Monat nicht verschwinden lassen - sonst gäbe es keine Zeile für 'keine Kontodaten'."""
        bilanz = baue_monatsbilanz(
            fall_monate=['2025-07'],
            bank={},
            ohne_richtung={},
            letzter_buchungstag=None,
        )
        monat = bilanz.jahre[0].monate[0]
        assert monat.status == STATUS_KEINE
        assert monat.ein == 0.0
        assert monat.aus == 0.0
        assert monat.saldo == 0.0

    def test_monat_ohne_gerichtete_aber_mit_richtungslosen_buchungen_ist_nicht_leer(self):
        """Vor dem Fix hätte derselbe Monat gleichzeitig 'keine Kontobewegungen' behauptet und 5 Buchungen über 1234,56 Euro ausgewiesen - ein Selbstwiderspruch. Ein Monat mit nur richtungslosen Zeilen hat Bewegungen, deren Richtung fehlt, und ist deshalb nicht leer."""
        bilanz = baue_monatsbilanz(
            fall_monate=['2025-09'],
            bank={},
            ohne_richtung={2025: {9: {'anzahl': 5, 'summe': 1234.56}}},
            letzter_buchungstag=None,
        )
        monat = bilanz.jahre[0].monate[0]
        assert monat.status != STATUS_KEINE
        assert monat.ein == 0.0
        assert monat.aus == 0.0
        assert monat.saldo == 0.0
        assert monat.ohne_richtung_anzahl == 5
        assert monat.ohne_richtung_summe == 1234.56

    def test_monat_mit_nur_richtungslosen_buchungen_zaehlt_zu_monate_mit_daten(self):
        """Regression zu Fix 1: `monate_mit_daten` zählt jeden Monat mit, dessen Status nicht 'keine' ist - ein Monat mit nur richtungslosen Zeilen muss deshalb mitgezählt werden."""
        bilanz = baue_monatsbilanz(
            fall_monate=['2025-09'],
            bank={},
            ohne_richtung={2025: {9: {'anzahl': 5, 'summe': 1234.56}}},
            letzter_buchungstag=None,
        )
        assert bilanz.jahre[0].monate_mit_daten == 1

    def test_buchungen_mit_summe_null_ergeben_status_voll_nicht_keine(self):
        """WICHTIGSTER FALL: anzahl=3 bei Summe 0,0 muss 'voll' bleiben - genau dafür wurde `anzahl` statt einer Betragsprüfung eingeführt. Ein Rückfall auf die Betragsprüfung wäre hier sonst unbemerkt grün."""
        bilanz = baue_monatsbilanz(
            fall_monate=['2025-08'],
            bank={2025: {8: {'inflow': 0.0, 'outflow': 0.0, 'anzahl': 3}}},
            ohne_richtung={},
            letzter_buchungstag=None,
        )
        monat = bilanz.jahre[0].monate[0]
        assert monat.status == STATUS_VOLL
        assert monat.status != STATUS_KEINE

    def test_monat_des_letzten_buchungstags_ist_teil_alle_anderen_nicht(self):
        bilanz = baue_monatsbilanz(
            fall_monate=['2025-05', '2025-06'],
            bank={2025: {
                5: {'inflow': 10.0, 'outflow': 0.0, 'anzahl': 1},
                6: {'inflow': 20.0, 'outflow': 0.0, 'anzahl': 1},
            }},
            ohne_richtung={},
            letzter_buchungstag='2025-06-15',
        )
        monate = {m.monat: m for m in bilanz.jahre[0].monate}
        assert monate['2025-05'].status == STATUS_VOLL
        assert monate['2025-05'].bis is None
        assert monate['2025-06'].status == STATUS_TEIL
        assert monate['2025-06'].bis == '2025-06-15'

    def test_jahressumme_deckt_nur_die_fall_monate_nicht_das_kalenderjahr(self):
        """Ein dritter Monat mit Kontodaten, aber ohne Fall, darf die Kopfzahl nicht verfälschen - sonst stimmte sie nicht mit den sichtbaren Zeilen überein."""
        bilanz = baue_monatsbilanz(
            fall_monate=['2025-01', '2025-02'],
            bank={2025: {
                1: {'inflow': 100.0, 'outflow': 0.0, 'anzahl': 1},
                2: {'inflow': 50.0, 'outflow': 0.0, 'anzahl': 1},
                3: {'inflow': 999.0, 'outflow': 0.0, 'anzahl': 5},
            }},
            ohne_richtung={},
            letzter_buchungstag=None,
        )
        jahr = bilanz.jahre[0]
        assert jahr.ein == 150.0
        assert [m.monat for m in jahr.monate] == ['2025-01', '2025-02']

    def test_monate_gesamt_und_monate_mit_daten_zaehlen_korrekt(self):
        bilanz = baue_monatsbilanz(
            fall_monate=['2025-01', '2025-02', '2025-03'],
            bank={2025: {
                1: {'inflow': 10.0, 'outflow': 0.0, 'anzahl': 1},
                2: {'inflow': 0.0, 'outflow': 0.0, 'anzahl': 0},
            }},
            ohne_richtung={},
            letzter_buchungstag=None,
        )
        jahr = bilanz.jahre[0]
        assert jahr.monate_gesamt == 3
        assert jahr.monate_mit_daten == 1

    def test_ohne_datum_zaehlt_genau_die_faelle_ohne_monat(self):
        bilanz = baue_monatsbilanz(
            fall_monate=['2025-01', None, None, '2025-02'],
            bank={2025: {
                1: {'inflow': 0.0, 'outflow': 0.0, 'anzahl': 1},
                2: {'inflow': 0.0, 'outflow': 0.0, 'anzahl': 1},
            }},
            ohne_richtung={},
            letzter_buchungstag=None,
        )
        assert bilanz.ohne_datum == 2

    def test_ohne_richtung_wird_je_monat_durchgereicht_und_je_jahr_aufsummiert(self):
        bilanz = baue_monatsbilanz(
            fall_monate=['2025-01', '2025-02'],
            bank={2025: {
                1: {'inflow': 0.0, 'outflow': 0.0, 'anzahl': 1},
                2: {'inflow': 0.0, 'outflow': 0.0, 'anzahl': 1},
            }},
            ohne_richtung={2025: {
                1: {'anzahl': 2, 'summe': 30.0},
                2: {'anzahl': 3, 'summe': 15.0},
            }},
            letzter_buchungstag=None,
        )
        monate = {m.monat: m for m in bilanz.jahre[0].monate}
        assert monate['2025-01'].ohne_richtung_anzahl == 2
        assert monate['2025-01'].ohne_richtung_summe == 30.0
        assert monate['2025-02'].ohne_richtung_anzahl == 3
        assert bilanz.jahre[0].ohne_richtung_anzahl == 5
        assert bilanz.jahre[0].ohne_richtung_summe == 45.0

    def test_mehrere_jahre_werden_getrennt_und_aufsteigend_sortiert(self):
        bilanz = baue_monatsbilanz(
            fall_monate=['2026-01', '2024-01', '2025-03', '2025-01'],
            bank={},
            ohne_richtung={},
            letzter_buchungstag=None,
        )
        assert [j.jahr for j in bilanz.jahre] == ['2024', '2025', '2026']
        jahr_2025 = next(j for j in bilanz.jahre if j.jahr == '2025')
        assert [m.monat for m in jahr_2025.monate] == ['2025-01', '2025-03']

    def test_leere_eingabe_ergibt_keine_jahre_und_keine_undatierten_faelle(self):
        bilanz = baue_monatsbilanz(
            fall_monate=[],
            bank={},
            ohne_richtung={},
            letzter_buchungstag=None,
        )
        assert bilanz.jahre == []
        assert bilanz.ohne_datum == 0


class TestBelegIds:
    """`beleg_ids_json` ist schemaseitig freies TEXT ohne CHECK - `_beleg_ids` ist die einzige Stelle, die vor Formen schützt, die zwar gültiges JSON, aber keine Liste von GUID-Zeichenketten sind."""

    def test_gueltige_liste_von_zeichenketten_wird_durchgereicht(self):
        assert _beleg_ids('["A","B"]') == ['A', 'B']

    def test_json_null_ergibt_leere_liste(self):
        """'null' parst fehlerfrei zu None - `list(None)` liess den Endpunkt vorher mit einem 500er abbrechen."""
        assert _beleg_ids('null') == []

    def test_liste_von_zahlen_ergibt_leere_liste(self):
        """Gültiges JSON, aber keine GUID-Zeichenketten - eine Zahl würde tief in der Normalisierung scheitern."""
        assert _beleg_ids('[1,2,3]') == []

    def test_verschachtelte_liste_ergibt_leere_liste(self):
        assert _beleg_ids('[["x"]]') == []

    def test_json_objekt_ergibt_leere_liste(self):
        assert _beleg_ids('{"a":1}') == []

    def test_unparsbarer_text_ergibt_leere_liste(self):
        assert _beleg_ids('nicht json') == []

    def test_leerer_text_ergibt_leere_liste(self):
        assert _beleg_ids('') == []

    def test_none_ergibt_leere_liste(self):
        assert _beleg_ids(None) == []

    def test_gemischte_liste_behaelt_nur_die_zeichenketten(self):
        """Eine einzelne fremde Form in der Liste darf nicht die ganze Liste verwerfen - nur den Fremdkörper."""
        assert _beleg_ids('["A",1,"B"]') == ['A', 'B']
