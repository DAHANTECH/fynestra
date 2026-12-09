"""Tests der Aufteilung einer Bestellung nach Shiptastic-Sendungen.

Die synthetischen Fälle prüfen Positionen ohne Sendung, unbekannte Positionen und
unlesbare Antworten. Das API-Format enthält Nutzlast unter `data`, daneben
`headers` und den HTTP-`status`. Produkte, IDs und Beträge sind erfunden.
"""

from decimal import Decimal

import pytest

from app.services.woocommerce_shipment_origin import (
    ART_EINHEITLICH,
    ART_GEMISCHT,
    ART_OHNE_WARE,
    ART_PRÜFFALL,
    ART_UNAUFGELÖST,
    AT,
    DE,
    GEPRÜFT,
    QUELLE_SENDUNG,
    QUELLE_VORLÄUFIG,
    REVALIDIERBAR,
    STATE_VERIFIED_NONE,
    _cent,
    aufteilung,
    braucht_sendungen,
    positionen_herkunft,
    regel_je_produkt,
    sendungen_lesen,
)

PRODUKT_D, PRODUKT_A, ZUBEHOER, PRODUKT_B, PRODUKT_C = 101, 102, 103, 104, 105
DRITTANBIETER, MITGLIEDSCHAFT, OHNE_ATTRIBUT = 106, 107, 108

REGELN = {
    PRODUKT_D: 'de',
    PRODUKT_A: 'at-bei-at-ch',
    ZUBEHOER: 'at-bei-at',
    PRODUKT_B: 'de',
    PRODUKT_C: 'at-bei-at',
    DRITTANBIETER: 'drittanbieter',
    MITGLIEDSCHAFT: 'keine-warenlieferung',
}


def _position(item_id, produkt_id, netto, steuer='0.00', menge=1):
    return {'id': item_id, 'product_id': produkt_id, 'name': f'Produkt {produkt_id}',
            'quantity': menge, 'total': netto, 'total_tax': steuer}


def _bestellung(land, positionen, versand='0.00', versand_steuer='0.00', gebühren=(),
                zusatz_cent=0):
    """Kopf = Positionen + Versand + Gebühren, wahlweise mit abweichendem Rundungscent."""
    netto = sum(Decimal(p['total']) for p in positionen) + Decimal(versand)
    steuer = sum(Decimal(p['total_tax']) for p in positionen) + Decimal(versand_steuer)
    for betrag, betrag_steuer in gebühren:
        netto += Decimal(betrag)
        steuer += Decimal(betrag_steuer)
    total = netto + steuer + Decimal(zusatz_cent) / 100
    return {
        'id': 900001,
        'shipping': {'country': land},
        'billing': {'country': land},
        'line_items': positionen,
        'shipping_lines': [{'id': 9001, 'total': versand, 'total_tax': versand_steuer}],
        'fee_lines': [{'id': 9100 + i, 'total': b, 'total_tax': s}
                      for i, (b, s) in enumerate(gebühren)],
        'total': f'{total:.2f}',
        'total_tax': f'{steuer:.2f}',
    }


def _sendung(sid, *positionen, typ='simple', status='processing'):
    """Echte Antwortform. Eine Position ist eine order_item_id oder (id, menge)."""
    items = []
    for nr, pos in enumerate(positionen):
        oid, menge = pos if isinstance(pos, tuple) else (pos, 1)
        items.append({'id': 7000 + sid * 10 + nr, 'order_item_id': oid, 'quantity': menge,
                      'product_id': 0, 'parent_id': 0})
    return {'data': {'id': sid, 'status': status, 'type': typ, 'order_id': 900001,
                     'shipping_provider': 'dhl', 'items': items},
            'headers': [], 'status': 200}


def _summe_der_teile(erg):
    return (sum(t.netto_cent for t in erg.teile), sum(t.steuer_cent for t in erg.teile))


def _kopf(order):
    brutto, steuer = _cent(order['total']), _cent(order['total_tax'])
    return (brutto - steuer, steuer)


def _teil(erg, herkunft):
    [teil] = [t for t in erg.teile if t.herkunft == herkunft]
    return teil


class TestTesttabelleAusDemPlan:
    """Die zwölf Fälle aus Plan Abschnitt 3."""

    def test_palette_in_die_schweiz_geht_ab_österreich(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00')])
        erg = aufteilung(order, REGELN, [_sendung(11, 1)])
        assert (erg.quelle, erg.art, erg.gründe) == (QUELLE_SENDUNG, ART_EINHEITLICH, ())
        [teil] = erg.teile
        assert (teil.herkunft, teil.sendungs_ids, teil.item_ids, teil.rest) == (AT, (11,), (1,), True)

    def test_zubehör_reist_mit_der_palette_ab_österreich(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00'),
                                   _position(2, ZUBEHOER, '240.00')])
        erg = aufteilung(order, REGELN, [_sendung(11, 1, 2)])
        assert erg.art == ART_EINHEITLICH
        [teil] = erg.teile
        assert (teil.herkunft, teil.item_ids) == (AT, (1, 2))

    def test_produkt_d_in_eigener_sendung_teilt_die_bestellung(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00'),
                                   _position(2, PRODUKT_D, '130.00')])
        erg = aufteilung(order, REGELN, [_sendung(11, 1), _sendung(12, 2, status='delivered')])
        assert erg.art == ART_GEMISCHT
        assert [t.herkunft for t in erg.teile] == [AT, DE]
        assert (_teil(erg, AT).sendungs_ids, _teil(erg, AT).item_ids) == ((11,), (1,))
        assert (_teil(erg, DE).sendungs_ids, _teil(erg, DE).item_ids) == ((12,), (2,))

    def test_produkt_d_in_der_palettensendung_ist_ein_prüffall(self):
        """Fachregel: Beispielprodukt De immer ab DE, nie still AT."""
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00'),
                                   _position(2, PRODUKT_D, '130.00')])
        erg = aufteilung(order, REGELN, [_sendung(11, 1, 2)])
        assert erg.art == ART_PRÜFFALL
        assert erg.teile == ()
        assert any('Regel "de" in einer Sendung ab AT' in g for g in erg.gründe)

    def test_schweiz_ohne_palette_bleibt_ganz_in_deutschland(self):
        order = _bestellung('CH', [_position(1, PRODUKT_B, '920.00'),
                                   _position(2, PRODUKT_C, '1350.00'),
                                   _position(3, ZUBEHOER, '230.00')], versand='53.00')
        erg = aufteilung(order, REGELN, [_sendung(21, 2, 3), _sendung(22, 1)])
        assert erg.art == ART_EINHEITLICH
        [teil] = erg.teile
        assert (teil.herkunft, teil.sendungs_ids, teil.item_ids) == (DE, (21, 22), (1, 2, 3))
        assert teil.rest is True

    def test_ohne_sendung_gilt_vorläufig_der_versandverbund(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00'),
                                   _position(2, ZUBEHOER, '240.00'),
                                   _position(3, PRODUKT_D, '130.00')])
        erg = aufteilung(order, REGELN, [])
        assert (erg.quelle, erg.art) == (QUELLE_VORLÄUFIG, ART_GEMISCHT)
        assert (_teil(erg, AT).item_ids, _teil(erg, DE).item_ids) == ((1, 2), (3,))
        assert all(t.sendungs_ids == () for t in erg.teile)

    def test_sendung_die_dem_vorläufigen_widerspricht_ist_ein_prüffall(self):
        """Vorläufig reist der Beispielzubehör mit der Palette ab AT, die Sendung sagt DE."""
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00'),
                                   _position(2, ZUBEHOER, '240.00')])
        assert aufteilung(order, REGELN, []).art == ART_EINHEITLICH
        erg = aufteilung(order, REGELN, [_sendung(11, 1), _sendung(12, 2)])
        assert erg.art == ART_PRÜFFALL
        assert erg.teile == ()
        assert any('Sendung ergibt DE, Versandverbund ergibt AT' in g for g in erg.gründe)

    def test_versand_geht_an_den_palettenteil(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00'),
                                   _position(2, PRODUKT_D, '130.00')], versand='216.00')
        erg = aufteilung(order, REGELN, [_sendung(11, 1), _sendung(12, 2)])
        assert erg.art == ART_GEMISCHT
        assert (_teil(erg, AT).netto_cent, _teil(erg, AT).rest) == (721600, True)
        assert (_teil(erg, DE).netto_cent, _teil(erg, DE).rest) == (13000, False)
        assert _summe_der_teile(erg) == _kopf(order)

    def test_gebührenzeile_und_rundungscent_gehen_auf_den_belegkopf_auf(self):
        """Österreich-Lieferung mit Steuer: Palette ab AT, Beispielprodukt D ab DE."""
        order = _bestellung('AT', [_position(1, PRODUKT_A, '1000.00', '200.00'),
                                   _position(2, PRODUKT_D, '100.00', '20.00')],
                            versand='20.00', versand_steuer='4.00',
                            gebühren=[('3.33', '0.67')], zusatz_cent=1)
        erg = aufteilung(order, REGELN, [_sendung(11, 1), _sendung(12, 2)])
        assert erg.art == ART_GEMISCHT
        assert _summe_der_teile(erg) == _kopf(order)
        at = _teil(erg, AT)
        # Positionen 1000,00 + Versand 20,00 + Gebühr 3,33 + Rundungscent 0,01
        assert (at.netto_cent, at.steuer_cent, at.rest) == (102334, 20467, True)
        assert (_teil(erg, DE).netto_cent, _teil(erg, DE).steuer_cent) == (10000, 2000)

    def test_zwei_herkünfte_ohne_palette_sind_ein_prüffall(self):
        """Plan 3., Schritt 5: Beispielprodukt C ab AT und Beispielprodukt D ab DE nach Österreich, keine
        Palette - wem Versand und Gebühr gehören, sagt die Regel nicht."""
        order = _bestellung('AT', [_position(1, PRODUKT_C, '1000.00', '200.00'),
                                   _position(2, PRODUKT_D, '100.00', '20.00')],
                            versand='20.00', versand_steuer='4.00')
        erg = aufteilung(order, REGELN, [_sendung(11, 1), _sendung(12, 2)])
        assert erg.art == ART_PRÜFFALL
        assert erg.teile == ()
        assert erg.gründe == ('zwei Herkünfte ohne Palette, Versand nicht zuordenbar',)

    def test_rundungscent_ohne_palette_geht_an_die_einzige_herkunft(self):
        order = _bestellung('DE', [_position(1, PRODUKT_D, '100.00', '19.00')],
                            versand='4.90', versand_steuer='0.93', zusatz_cent=-1)
        erg = aufteilung(order, REGELN, [_sendung(11, 1)])
        [teil] = erg.teile
        assert (teil.herkunft, teil.rest) == (DE, True)
        assert _summe_der_teile(erg) == _kopf(order)

    def test_palette_in_die_eu_geht_ganz_ab_deutschland(self):
        order = _bestellung('IT', [_position(1, PRODUKT_A, '7000.00'),
                                   _position(2, ZUBEHOER, '240.00')])
        erg = aufteilung(order, REGELN, [_sendung(11, 1, 2)])
        assert erg.art == ART_EINHEITLICH
        assert erg.teile[0].herkunft == DE

    def test_produkt_mit_zwei_werten_über_varianten_bleibt_unaufgelöst(self):
        """regel_je_produkt verwirft das Produkt; ohne Regel wird nie DE geraten."""
        produkte = [{'id': OHNE_ATTRIBUT, 'attributes': [
            {'id': 13, 'name': 'Versand ab', 'options': ['DE', 'AT bei AT-Ziel, sonst DE']}]}]
        regeln = {**REGELN, **regel_je_produkt(produkte, {'DE': 'de',
                                                           'AT bei AT-Ziel, sonst DE': 'at-bei-at'})}
        assert OHNE_ATTRIBUT not in regeln
        order = _bestellung('CH', [_position(1, OHNE_ATTRIBUT, '50.00')])
        for antwort in ([], [_sendung(11, 1)]):
            erg = aufteilung(order, regeln, antwort)
            assert (erg.art, erg.teile) == (ART_UNAUFGELÖST, ())
            assert any('keine Herkunft' in g for g in erg.gründe)

    def test_geprüfte_ausnahme_liefert_das_regelergebnis_und_der_zustand_schützt_sie(self):
        """Mai-Palette: die Logik sieht den Zustand nicht, sie liefert immer die Regel (AT).

        Dass kein Lauf `verified_none` ändert, hält der Zustand fest: er ist geprüft
        und gehört nicht zu den Zuständen, die ein Lauf neu ableiten darf.
        """
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00')])
        erg = aufteilung(order, REGELN, [_sendung(11, 1)])
        assert (erg.art, erg.teile[0].herkunft) == (ART_EINHEITLICH, AT)
        assert STATE_VERIFIED_NONE in GEPRÜFT
        assert STATE_VERIFIED_NONE not in REVALIDIERBAR


class TestGrenzenDerLeitinvariante:
    """Wo Sendungen die Aufteilung nicht vollständig belegen: unaufgelöst, nie DE."""

    def test_position_in_keiner_sendung_macht_die_aufteilung_unaufgelöst(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00'),
                                   _position(2, PRODUKT_D, '130.00')])
        erg = aufteilung(order, REGELN, [_sendung(11, 1)])
        assert (erg.art, erg.teile) == (ART_UNAUFGELÖST, ())
        assert any('in keiner Sendung' in g for g in erg.gründe)

    def test_teilmenge_in_keiner_sendung_macht_die_aufteilung_unaufgelöst(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '14000.00', menge=2)])
        erg = aufteilung(order, REGELN, [_sendung(11, (1, 1))])
        assert erg.art == ART_UNAUFGELÖST
        assert any('1 in Sendungen, bestellt 2' in g for g in erg.gründe)

    def test_menge_über_mehrere_sendungen_gleicher_herkunft_ist_vollständig(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '14000.00', menge=2)])
        erg = aufteilung(order, REGELN, [_sendung(11, (1, 1)), _sendung(12, (1, 1))])
        assert erg.art == ART_EINHEITLICH
        assert erg.teile[0].sendungs_ids == (11, 12)

    def test_position_auf_sendungen_verschiedener_herkunft_ist_ein_prüffall(self):
        """Ein Beispielzubehör mit der Palette, einer allein: die Position hätte zwei Herkünfte."""
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00'),
                                   _position(2, ZUBEHOER, '480.00', menge=2)])
        erg = aufteilung(order, REGELN, [_sendung(11, 1, (2, 1)), _sendung(12, (2, 1))])
        assert erg.art == ART_PRÜFFALL
        assert any('auf Sendungen ab DE und ab AT verteilt' in g for g in erg.gründe)

    def test_unbekannte_sendungsposition_macht_die_aufteilung_unaufgelöst(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00')])
        erg = aufteilung(order, REGELN, [_sendung(11, 1, 99)])
        assert erg.art == ART_UNAUFGELÖST
        assert any('Position 99 fehlt in der Bestellung' in g for g in erg.gründe)

    @pytest.mark.parametrize('antwort', [
        None,
        {'code': 'rest_no_route', 'message': 'Keine Route', 'data': {'status': 404}},
        [{'data': 'kaputt', 'headers': [], 'status': 200}],
        [{'data': {'code': 'fehler'}, 'headers': [], 'status': 500}],
        [{'data': {'id': 11, 'type': 'simple', 'status': 'processing'}, 'status': 200}],
        [{'data': {'id': 11, 'type': 'irgendwas', 'items': []}, 'status': 200}],
        [{'data': {'id': '11', 'type': 'simple', 'items': []}, 'status': 200}],
        [{'data': {'id': 11, 'type': 'simple',
                   'items': [{'order_item_id': '1', 'quantity': 1}]}, 'status': 200}],
        [{'data': {'id': 11, 'type': 'simple',
                   'items': [{'order_item_id': 1, 'quantity': None}]}, 'status': 200}],
        [{'data': {'id': 11, 'type': 'simple',
                   'items': [{'order_item_id': True, 'quantity': 1}]}, 'status': 200}],
        ['kein Objekt'],
    ], ids=['none', 'fehlerobjekt', 'data-kein-objekt', 'http-500', 'ohne-items',
            'unbekannter-typ', 'id-als-text', 'item-id-als-text', 'menge-fehlt',
            'item-id-bool', 'eintrag-kein-objekt'])
    def test_unlesbare_antwort_macht_die_aufteilung_unaufgelöst(self, antwort):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00')])
        erg = aufteilung(order, REGELN, antwort)
        assert (erg.art, erg.teile, erg.quelle) == (ART_UNAUFGELÖST, (), QUELLE_SENDUNG)
        assert erg.gründe

    def test_ein_unlesbarer_eintrag_neben_lesbaren_wird_nicht_still_verworfen(self):
        """Fehlte still die Palettensendung, entschiede der Rest über eine falsche Herkunft."""
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00'),
                                   _position(2, PRODUKT_D, '130.00')])
        erg = aufteilung(order, REGELN, [{'data': None, 'status': 200}, _sendung(12, 2)])
        assert erg.art == ART_UNAUFGELÖST

    def test_drittanbieter_und_fehlender_attributwert_werden_nie_zu_de(self):
        for produkt in (DRITTANBIETER, OHNE_ATTRIBUT):
            order = _bestellung('DE', [_position(1, PRODUKT_D, '100.00'),
                                       _position(2, produkt, '10.00')])
            erg = aufteilung(order, REGELN, [_sendung(11, 1, 2)])
            assert (erg.art, erg.teile) == (ART_UNAUFGELÖST, ())

    def test_zielabhängige_regel_ohne_lieferland_ist_unaufgelöst(self):
        order = _bestellung('', [_position(1, PRODUKT_A, '7000.00')])
        assert aufteilung(order, REGELN, []).art == ART_UNAUFGELÖST

    def test_unlesbarer_belegkopf_ist_unaufgelöst(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00')])
        order['total_tax'] = None
        assert aufteilung(order, REGELN, [_sendung(11, 1)]).art == ART_UNAUFGELÖST

    def test_unlesbare_positionssteuer_ist_unaufgelöst(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00')])
        order['line_items'][0]['total_tax'] = 'kaputt'
        assert aufteilung(order, REGELN, [_sendung(11, 1)]).art == ART_UNAUFGELÖST


class TestSendungenLesen:
    def test_liest_die_am_shop_beobachtete_form(self):
        sendungen, fehler = sendungen_lesen([_sendung(11, 1, (2, 3)), _sendung(12, 4, status='delivered')])
        assert fehler == []
        assert sendungen == [
            {'id': 11, 'status': 'processing', 'order_id': 900001, 'positionen': {1: 1, 2: 3}},
            {'id': 12, 'status': 'delivered', 'order_id': 900001, 'positionen': {4: 1}}]

    def test_liest_auch_die_direkte_form_ohne_data(self):
        sendungen, fehler = sendungen_lesen([_sendung(11, 1)['data']])
        assert (fehler, sendungen[0]['positionen']) == ([], {1: 1})

    def test_retoure_ist_keine_abgangssendung(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00')])
        erg = aufteilung(order, REGELN, [_sendung(11, 1), _sendung(31, 1, typ='return')])
        assert (erg.art, erg.teile[0].sendungs_ids) == (ART_EINHEITLICH, (11,))

    def test_nur_retouren_heisst_nicht_noch_keine_sendung(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00')])
        erg = aufteilung(order, REGELN, [_sendung(31, 1, typ='return')])
        assert erg.art == ART_UNAUFGELÖST
        assert erg.gründe == ('nur Retouren, keine Hinsendung in der Sendungsantwort',)

    def test_sendung_einer_anderen_bestellung_macht_unaufgelöst(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00')])
        fremd = _sendung(11, 1)
        fremd['data']['order_id'] = 123
        assert aufteilung(order, REGELN, [fremd]).art == ART_UNAUFGELÖST

    def test_nur_versendete_oder_zugestellte_sendungen_sind_verbindlich(self):
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00'),
                                   _position(2, PRODUKT_D, '130.00')])
        def verbindlich(*status):
            return aufteilung(order, REGELN, [_sendung(11, 1, status=status[0]),
                                              _sendung(12, 2, status=status[1])]).verbindlich
        assert verbindlich('shipped', 'delivered') is True
        assert verbindlich('processing', 'delivered') is False
        assert verbindlich('draft', 'shipped') is False
        assert verbindlich('unbekannt', 'shipped') is False
        assert aufteilung(order, REGELN, []).verbindlich is False


class TestPositionenOhneWare:
    def test_mitgliedschaft_zählt_nicht_als_herkunft_und_braucht_keine_sendung(self):
        """Sie reist mit dem Rest und landet deshalb im Palettenteil."""
        order = _bestellung('CH', [_position(1, PRODUKT_A, '7000.00'),
                                   _position(2, MITGLIEDSCHAFT, '50.00'),
                                   _position(3, PRODUKT_D, '130.00')], versand='216.00')
        erg = aufteilung(order, REGELN, [_sendung(11, 1), _sendung(12, 3)])
        assert erg.art == ART_GEMISCHT
        assert (_teil(erg, AT).item_ids, _teil(erg, AT).netto_cent) == ((1, 2), 726600)
        assert _teil(erg, DE).item_ids == (3,)
        assert _summe_der_teile(erg) == _kopf(order)

    def test_bestellung_nur_mit_mitgliedschaft_ist_ohne_ware(self):
        order = _bestellung('DE', [_position(1, MITGLIEDSCHAFT, '50.00')])
        erg = aufteilung(order, REGELN, [])
        assert (erg.art, erg.teile, erg.gründe) == (ART_OHNE_WARE, (), ())


class TestPositionenHerkunftErweiterung:
    def test_bestehende_schlüssel_bleiben_und_neue_kommen_dazu(self):
        order = {'shipping': {'country': 'CH'}, 'line_items': [
            {'id': 6, 'product_id': PRODUKT_A, 'name': 'Beispielprodukt A', 'quantity': 2,
             'total': '7000.50', 'total_tax': '0.00'}]}
        [zeile] = positionen_herkunft(order, REGELN)
        assert zeile == {'product_id': PRODUKT_A, 'name': 'Beispielprodukt A', 'netto': 7000.50,
                         'regel': 'at-bei-at-ch', 'herkunft': AT, 'item_id': 6, 'menge': 2,
                         'netto_cent': 700050, 'steuer_cent': 0}

    def test_fehlende_id_menge_und_steuer_bleiben_none(self):
        order = {'shipping': {'country': 'DE'}, 'line_items': [
            {'product_id': PRODUKT_D, 'total': '10.00'}]}
        [zeile] = positionen_herkunft(order, REGELN)
        assert (zeile['item_id'], zeile['menge'], zeile['steuer_cent']) == (None, None, None)
        assert zeile['herkunft'] == DE


@pytest.mark.parametrize('land, produkte, erwartet', [
    ('CH', [PRODUKT_A, PRODUKT_D], True),          # Palette und Beispielprodukt D: Sendungen entscheiden
    ('CH', [PRODUKT_A, ZUBEHOER], True),    # Zubehör reist nur laut Sendung mit
    ('CH', [PRODUKT_A], False),                   # lauter AT-Positionen
    ('CH', [PRODUKT_D, PRODUKT_C], False),     # keine AT-Position, alles ab DE
    ('AT', [PRODUKT_A, ZUBEHOER], False),   # beide nach Grundregel AT
    ('CH', [PRODUKT_A, MITGLIEDSCHAFT], False),   # Position ohne Ware zählt nicht
])
def test_sendungen_werden_nur_gelesen_wenn_sie_die_herkunft_ändern_können(land, produkte, erwartet):
    positionen = [_position(i, p, '100.00') for i, p in enumerate(produkte, start=1)]
    assert braucht_sendungen(_bestellung(land, positionen), REGELN) is erwartet
