"""Tests der Versandherkunft-Auflösung aus dem Shop-Attribut `pa_versand-ab`.

Die synthetischen Fälle prüfen Versandregeln für Deutschland, Österreich und
gemischte Lieferungen mit festen erwarteten Steuergebieten.
"""

from app.services.woocommerce_shipment_origin import (
    AT,
    DE,
    MANUELL,
    OHNE_WARE,
    UNBEKANNT,
    auflösen,
    beleg_herkunft,
    lieferland,
    positionen_herkunft,
    regel_je_produkt,
    schreibfreigabe,
)


class TestAuflösen:
    def test_de_bleibt_de_egal_wohin_geliefert_wird(self):
        for land in ('DE', 'AT', 'CH', 'PL', 'US', None):
            assert auflösen('de', land) == DE

    def test_at_bleibt_at_egal_wohin_geliefert_wird(self):
        for land in ('DE', 'AT', 'CH', None):
            assert auflösen('at', land) == AT

    def test_at_bei_at_liefert_nur_bei_zielland_at_aus_österreich(self):
        assert auflösen('at-bei-at', 'AT') == AT
        assert auflösen('at-bei-at', 'DE') == DE
        assert auflösen('at-bei-at', 'PL') == DE

    def test_at_bei_at_schickt_die_schweiz_ab_deutschland(self):
        """Die konfigurierte Herkunftsregel gilt auch für das jeweilige Lieferland."""
        assert auflösen('at-bei-at', 'CH') == DE

    def test_at_bei_at_ch_schickt_die_schweiz_ab_österreich(self):
        assert auflösen('at-bei-at-ch', 'CH') == AT
        assert auflösen('at-bei-at-ch', 'AT') == AT
        assert auflösen('at-bei-at-ch', 'DE') == DE

    def test_kleinschreibung_und_leerzeichen_stören_nicht(self):
        assert auflösen(' AT-BEI-AT ', ' at ') == AT

    def test_fehlende_regel_wird_nicht_still_zu_de(self):
        """Die stille DE-Annahme wäre die Kundenland-Falle durch die Hintertür."""
        assert auflösen(None, 'AT') == UNBEKANNT
        assert auflösen('', 'AT') == UNBEKANNT
        assert auflösen('irgendwas-neues', 'AT') == UNBEKANNT

    def test_drittanbieter_und_mitgliedschaft_haben_eigene_status(self):
        assert auflösen('drittanbieter', 'DE') == MANUELL
        assert auflösen('keine-warenlieferung', 'DE') == OHNE_WARE


class TestLieferland:
    def test_lieferadresse_geht_vor_rechnungsadresse(self):
        order = {'shipping': {'country': 'PL'}, 'billing': {'country': 'BG'}}
        assert lieferland(order) == 'PL'

    def test_ohne_lieferadresse_gilt_die_rechnungsadresse(self):
        assert lieferland({'shipping': {'country': ''}, 'billing': {'country': 'de'}}) == 'DE'
        assert lieferland({'billing': {'country': 'AT'}}) == 'AT'

    def test_ganz_ohne_land_kommt_none(self):
        assert lieferland({}) is None
        assert lieferland({'shipping': {}, 'billing': {}}) is None


class TestRegelJeProdukt:
    NAME_ZU_SLUG = {
        'DE': 'de',
        'AT': 'at',
        'AT bei AT-Ziel, sonst DE': 'at-bei-at',
        'AT bei AT/CH-Ziel, sonst DE': 'at-bei-at-ch',
    }

    def test_liest_den_slug_über_den_termnamen(self):
        produkte = [{'id': 1004, 'attributes': [
            {'id': 13, 'name': 'Versand ab', 'slug': 'pa_versand-ab',
             'options': ['AT bei AT-Ziel, sonst DE']}]}]
        assert regel_je_produkt(produkte, self.NAME_ZU_SLUG) == {1004: 'at-bei-at'}

    def test_ignoriert_fremde_attribute(self):
        produkte = [{'id': 1, 'attributes': [
            {'name': 'Farbe', 'slug': 'pa_farbe', 'options': ['Gold']}]}]
        assert regel_je_produkt(produkte, self.NAME_ZU_SLUG) == {}

    def test_produkt_mit_zwei_werten_wird_verworfen_statt_geraten(self):
        """Genau ein Wert je Produkt ist die Zusage des Attributs."""
        produkte = [{'id': 7, 'attributes': [
            {'slug': 'pa_versand-ab', 'options': ['DE', 'AT bei AT-Ziel, sonst DE']}]}]
        assert regel_je_produkt(produkte, self.NAME_ZU_SLUG) == {}

    def test_unbekannter_termname_wird_verworfen(self):
        produkte = [{'id': 7, 'attributes': [
            {'slug': 'pa_versand-ab', 'options': ['Ab Mars']}]}]
        assert regel_je_produkt(produkte, self.NAME_ZU_SLUG) == {}


class TestSynthetischeBestellungen:
    """Fünf Bestellungen mit unabhängig geklärter Steuerfolge."""

    ZUORDNUNG = {
        1001: 'de',            # Beispielprodukt B
        1002: 'de',            # Beispielprodukt F
        1003: 'de',            # Beispielprodukt D
        1004: 'at-bei-at',     # Beispielprodukt C
        1005: 'at-bei-at',     # Beispielprodukt E
        1006: 'at-bei-at',     # Beispielzubehör
        1007: 'at-bei-at-ch',  # Beispielprodukt A
    }

    def _herkünfte(self, land: str, produkt_ids: list[int]) -> list[str]:
        order = {
            'shipping': {'country': land},
            'line_items': [{'product_id': pid, 'total': '100.00'} for pid in produkt_ids],
        }
        return [z['herkunft'] for z in positionen_herkunft(order, self.ZUORDNUNG)]

    def test_910000004_musterkundeb_produkt_b_nach_at_kommt_aus_deutschland(self):
        """Deutscher OSS, nicht österreichische UVA."""
        assert self._herkünfte('AT', [1001]) == [DE]

    def test_910000003_musterkundea_produkt_de_nach_at_kommen_aus_deutschland(self):
        assert self._herkünfte('AT', [1002, 1003]) == [DE, DE]

    def test_910000024_musterkundec_mustergerät_nach_at_kommt_aus_österreich(self):
        """Österreichische UVA, nicht deutscher OSS."""
        assert self._herkünfte('AT', [1004]) == [AT]

    def test_910000029_musterpartner19_trade_nach_pl_kommt_komplett_aus_deutschland(self):
        """Innergemeinschaftliche Lieferung mit deutscher USt-IdNr. und DE-ZM."""
        assert self._herkünfte('PL', [1007, 1005]) == [DE, DE]

    def test_90042_in_die_schweiz_ist_gemischt(self):
        """Beispielprodukt D und Beispielzubehör ab DE, Beispielprodukt A ab AT."""
        assert self._herkünfte('CH', [1003, 1007, 1006]) == [DE, AT, DE]


class TestBelegHerkunft:
    def test_einheitlicher_beleg_ist_nicht_gemischt(self):
        zeilen = [{'herkunft': DE, 'netto': 100.0}, {'herkunft': DE, 'netto': 50.0}]
        assert beleg_herkunft(zeilen) == (DE, False)

    def test_gemischter_beleg_meldet_die_dominierende_herkunft_und_das_flag(self):
        zeilen = [{'herkunft': DE, 'netto': 30.0}, {'herkunft': AT, 'netto': 7000.0}]
        assert beleg_herkunft(zeilen) == (AT, True)

    def test_mitgliedschaft_verwässert_die_herkunft_nicht(self):
        zeilen = [{'herkunft': OHNE_WARE, 'netto': 5000.0}, {'herkunft': DE, 'netto': 10.0}]
        assert beleg_herkunft(zeilen) == (DE, False)

    def test_beleg_ganz_ohne_ware_liefert_keine_herkunft(self):
        assert beleg_herkunft([{'herkunft': OHNE_WARE, 'netto': 50.0}]) == (None, False)

    def test_leerer_beleg_liefert_keine_herkunft(self):
        assert beleg_herkunft([]) == (None, False)

    def test_eine_unaufgelöste_position_macht_den_ganzen_beleg_unaufgelöst(self):
        """Sonst geht eine 20-EUR-Lücke neben 100 EUR AT unter (Codex-P1)."""
        herkunft, gemischt = beleg_herkunft(
            [{'herkunft': AT, 'netto': 100.0}, {'herkunft': UNBEKANNT, 'netto': 20.0}])
        assert herkunft == UNBEKANNT

    def test_auch_ein_drittanbieter_macht_den_beleg_unaufgelöst(self):
        herkunft, _ = beleg_herkunft(
            [{'herkunft': DE, 'netto': 900.0}, {'herkunft': MANUELL, 'netto': 5.0}])
        assert herkunft == UNBEKANNT

    def test_betragsgleichstand_zwischen_de_und_at_liefert_keine_dominanz(self):
        """Sonst entschiede die Reihenfolge der Positionen die Jurisdiktion."""
        herkunft, gemischt = beleg_herkunft(
            [{'herkunft': DE, 'netto': 500.0}, {'herkunft': AT, 'netto': 500.0}])
        assert (herkunft, gemischt) == (None, True)

    def test_negative_beträge_stornos_zählen_mit_ihrem_betrag(self):
        zeilen = [{'herkunft': AT, 'netto': -500.0}, {'herkunft': DE, 'netto': 100.0}]
        assert beleg_herkunft(zeilen) == (AT, True)


class TestSchreibfreigabe:
    """Die FiBu-Abstimmung schlägt die Produktregel in abgeglichenen Jahren."""

    def test_at_wechsel_in_abgestimmten_jahren_ist_geschützt(self):
        for jahr in (2023, 2024, 2025):
            assert schreibfreigabe(jahr, AT, DE) == 'geschützt'
            assert schreibfreigabe(jahr, None, AT) == 'geschützt'

    def test_2026_ist_offen_weil_keine_fibu_gegenprobe_existiert(self):
        assert schreibfreigabe(2026, AT, DE) == 'offen'
        assert schreibfreigabe(2026, None, AT) == 'offen'

    def test_wechsel_ohne_at_bleibt_offen_auch_in_abgestimmten_jahren(self):
        """NULL nach DE ist folgenlos, classify_vat_fall reagiert nur auf AT."""
        assert schreibfreigabe(2024, None, DE) == 'offen'

    def test_datenlücke_geht_dem_schutz_vor(self):
        assert schreibfreigabe(2024, AT, UNBEKANNT) == 'datenlücke'

    def test_fehlendes_jahr_sperrt_jeden_at_wechsel(self):
        """Ohne Jahr ist der FiBu-Schutz nicht bestimmbar, also fail closed."""
        assert schreibfreigabe(None, AT, DE) == 'datenlücke'
        assert schreibfreigabe(None, None, AT) == 'datenlücke'

    def test_fehlendes_jahr_ohne_at_bleibt_offen(self):
        assert schreibfreigabe(None, None, DE) == 'offen'


class TestUnaufgelösteDatenlage:
    """Leitinvariante: fehlende Daten werden nie zu einer Aussage."""

    def test_zielabhängige_regel_ohne_lieferland_ist_unbekannt(self):
        """Ohne Zielland kann at-bei-at die Herkunft nicht bestimmen (Codex-P1)."""
        assert auflösen('at-bei-at', None) == UNBEKANNT
        assert auflösen('at-bei-at', '') == UNBEKANNT
        assert auflösen('at-bei-at-ch', None) == UNBEKANNT

    def test_zielunabhängige_regel_braucht_kein_lieferland(self):
        assert auflösen('de', None) == DE
        assert auflösen('at', None) == AT
        assert auflösen('keine-warenlieferung', None) == OHNE_WARE

    def test_unaufgelöster_beleg_zählt_als_datenlücke_nicht_als_geschützt(self):
        assert schreibfreigabe(2024, AT, UNBEKANNT) == 'datenlücke'
        assert schreibfreigabe(2026, DE, MANUELL) == 'datenlücke'


class TestAttributErkennung:
    """Die stabile Attribut-ID schlägt Name und Slug (Codex-P2)."""

    NAME_ZU_SLUG = {'DE': 'de', 'AT bei AT-Ziel, sonst DE': 'at-bei-at'}

    def test_stabile_id_wird_auch_bei_umbenanntem_label_erkannt(self):
        produkte = [{'id': 1, 'attributes': [
            {'id': 13, 'name': 'Versand ab (neu)', 'slug': 'pa_irgendwas',
             'options': ['DE']}]}]
        assert regel_je_produkt(produkte, self.NAME_ZU_SLUG) == {1: 'de'}

    def test_fremdes_globales_attribut_gleichen_namens_wird_nicht_übernommen(self):
        produkte = [{'id': 1, 'attributes': [
            {'id': 99, 'name': 'Versand ab', 'slug': 'pa_versand-ab',
             'options': ['DE']}]}]
        assert regel_je_produkt(produkte, self.NAME_ZU_SLUG) == {}

    def test_produktlokales_attribut_ohne_id_wird_über_den_namen_erkannt(self):
        produkte = [{'id': 1, 'attributes': [
            {'id': 0, 'name': 'Versand ab', 'options': ['DE']}]}]
        assert regel_je_produkt(produkte, self.NAME_ZU_SLUG) == {1: 'de'}


class TestGeldUndFehlendeBeträge:
    """Runde 2: die Invariante auch dort, wo Zahlen ungenau oder unlesbar sind."""

    def test_centbeträge_erkennen_den_gleichstand_trotz_float_arithmetik(self):
        """0.10 + 0.20 ist als float nicht 0.30 - das hob den Schutz aus."""
        zeilen = [{'herkunft': DE, 'netto': 0.10}, {'herkunft': DE, 'netto': 0.20},
                  {'herkunft': AT, 'netto': 0.30}]
        assert beleg_herkunft(zeilen) == (None, True)

    def test_unlesbarer_positionsbetrag_macht_die_position_unaufgelöst(self):
        order = {'shipping': {'country': 'AT'}, 'line_items': [
            {'product_id': 1001, 'total': 'kaputt'},
            {'product_id': 1004, 'total': '100.00'}]}
        zeilen = positionen_herkunft(order, {1001: 'de', 1004: 'at-bei-at'})
        assert zeilen[0]['herkunft'] == UNBEKANNT
        assert beleg_herkunft(zeilen)[0] == UNBEKANNT

    def test_fehlendes_total_zählt_nicht_still_als_null(self):
        order = {'shipping': {'country': 'DE'}, 'line_items': [
            {'product_id': 1001}]}
        assert positionen_herkunft(order, {1001: 'de'})[0]['herkunft'] == UNBEKANNT

    def test_betrag_null_ist_lesbar_und_keine_lücke(self):
        """Eine Gratisposition ist eine Aussage, kein Parsefehler."""
        order = {'shipping': {'country': 'DE'}, 'line_items': [
            {'product_id': 1001, 'total': '0.00'}]}
        assert positionen_herkunft(order, {1001: 'de'})[0]['herkunft'] == DE

    def test_mitgliedschaft_ohne_betrag_bleibt_ohne_ware(self):
        order = {'shipping': {'country': 'DE'}, 'line_items': [{'product_id': 9714}]}
        assert positionen_herkunft(order, {9714: 'keine-warenlieferung'})[0]['herkunft'] == OHNE_WARE

    def test_unaufgelöstes_ergebnis_ist_nie_schreibbar(self):
        """None aus Gleichstand darf 2026 nicht als offen durchgehen."""
        assert schreibfreigabe(2026, AT, None) == 'datenlücke'
        assert schreibfreigabe(2026, None, None) == 'datenlücke'

    def test_leerer_ausgangswert_ist_normal_und_keine_lücke(self):
        assert schreibfreigabe(2026, None, DE) == 'offen'


class TestGeschlosseneSchreibfreigabe:
    """Runde 3: schreibbar ist nur DE oder AT, alles andere ist eine Lücke."""

    def test_ohne_ware_ist_nie_schreibbar(self):
        """Der DB-Constraint kennt nur DE und AT (Migration 022)."""
        assert schreibfreigabe(2026, None, OHNE_WARE) == 'datenlücke'
        assert schreibfreigabe(2024, AT, OHNE_WARE) == 'datenlücke'

    def test_jeder_unbekannte_neue_wert_ist_eine_lücke(self):
        assert schreibfreigabe(2026, None, 'IRGENDWAS') == 'datenlücke'

    def test_leerer_ausgangswert_mit_gültigem_ziel_bleibt_offen(self):
        assert schreibfreigabe(2026, None, DE) == 'offen'
        assert schreibfreigabe(2026, DE, AT) == 'offen'
        assert schreibfreigabe(2025, DE, AT) == 'geschützt'


class TestExakteCentbildung:
    """Runde 3: Geld ohne binäre Zwischenstufe."""

    def test_halbe_cent_werden_kaufmännisch_gerundet(self):
        from app.services.woocommerce_shipment_origin import _cent
        assert _cent('1.005') == 101
        assert _cent('1.015') == 102

    def test_übliche_beträge_bleiben_exakt(self):
        from app.services.woocommerce_shipment_origin import _cent
        assert _cent('1234.56') == 123456
        assert _cent('0.07') == 7
        assert _cent(' 7,50 ') == 750

    def test_nicht_endliche_und_untypisierte_werte_sind_none(self):
        from app.services.woocommerce_shipment_origin import _cent
        for wert in ('NaN', 'inf', '-inf', 'abc', '', None, True, False, []):
            assert _cent(wert) is None

    def test_fehlender_betrag_macht_den_beleg_unaufgelöst_egal_wer_die_zeile_baute(self):
        """Eine weiterverarbeitete Zeilenliste darf keine Herkunft erfinden."""
        assert beleg_herkunft([{'herkunft': AT, 'netto': None}])[0] == UNBEKANNT
        assert beleg_herkunft(
            [{'herkunft': AT, 'netto': None}, {'herkunft': DE, 'netto': 100.0}])[0] == UNBEKANNT


class TestGeschlossenAnJederGrenze:
    """Runde 4: jede Funktion prüft ihre Eingabe selbst, statt dem Aufrufer zu glauben."""

    def test_gemischter_beleg_ist_nie_schreibbar(self):
        """Sonst gäbe ein Schreiblauf, der nach bereich filtert, ihm ein Land."""
        assert schreibfreigabe(2026, None, DE, gemischt=True) == 'datenlücke'
        assert schreibfreigabe(2026, DE, AT, gemischt=True) == 'datenlücke'

    def test_ungemischter_beleg_bleibt_unveraendert_beurteilt(self):
        assert schreibfreigabe(2026, None, DE, gemischt=False) == 'offen'

    def test_fremder_herkunftsstatus_macht_den_beleg_unaufgelöst(self):
        """Auch None, leerer String und künftige Statuswerte."""
        for fremd in (None, '', 'NEUER_STATUS', 'de'):
            herkunft, _ = beleg_herkunft(
                [{'herkunft': DE, 'netto': 100.0}, {'herkunft': fremd, 'netto': 20.0}])
            assert herkunft == UNBEKANNT, f'{fremd!r} wurde stillschweigend ignoriert'

    def test_ungültiges_zielland_liefert_keine_herkunft(self):
        """'Deutschland' oder '??' duerfen nicht in den DE-Zweig fallen."""
        for land in ('Deutschland', '??', 'D', 'DEU', 'A1', '  '):
            assert auflösen('at-bei-at', land) == UNBEKANNT, f'{land!r} ergab eine Herkunft'
            assert auflösen('at-bei-at-ch', land) == UNBEKANNT

    def test_gültige_iso2_codes_werden_weiterhin_aufgelöst(self):
        assert auflösen('at-bei-at', 'at') == AT
        assert auflösen('at-bei-at', 'PL') == DE
        assert auflösen('at-bei-at-ch', 'ch') == AT

    def test_zielunabhängige_regeln_stören_sich_nicht_am_land(self):
        """de und at brauchen kein Zielland, auch kein gueltiges."""
        assert auflösen('de', 'Deutschland') == DE
        assert auflösen('at', '??') == AT
