"""Tests der Belegprüfungs-Kernregeln: Fallkennung, Antwortdeutung, Konflikt."""
import pytest

from app.services.beleg_pruefung import (
    DUBLETTEN_OPTIONEN,
    ERGEBNIS_SONSTIGES,
    QuellStand,
    belege_mit_rollenstreit,
    ergebnis_aus_antwort,
    fallkennung,
    fasse_faelle_zusammen,
    hinweise_je_fall,
    lies_ergebnis_datei,
    normalisiere_guid,
    reichere_fachfaelle_an,
)

GUID_A = 'D7C4AC5E-8B88-4EC5-8C5F-37C2D2B2A631'
GUID_B = '741867D8-5394-434C-8E06-623C4DA76349'


def _ergebnis_datei(monat, antworten, entfernen=None, behalten=None):
    return {
        'monat': monat,
        'antworten': antworten,
        'löschkandidaten': entfernen or {},
        'behalten_ids': behalten or {},
    }


class TestFallkennung:
    def test_gleiche_belegmenge_ergibt_gleiche_kennung_trotz_anderer_reihenfolge(self):
        """Der Kern des Slices: die Reihenfolge in der Quelle darf nichts ändern."""
        assert fallkennung('dublette', [GUID_A, GUID_B]) == fallkennung('dublette', [GUID_B, GUID_A])

    def test_kleinschreibung_ergibt_gleiche_kennung(self):
        """Eine klein geschriebene GUID darf keinen zweiten Fall erzeugen."""
        assert fallkennung('dublette', [GUID_A.lower()]) == fallkennung('dublette', [GUID_A])

    def test_doppelte_guid_aendert_die_kennung_nicht(self):
        assert fallkennung('dublette', [GUID_A, GUID_A]) == fallkennung('dublette', [GUID_A])

    def test_verschiedene_belegmengen_ergeben_verschiedene_kennungen(self):
        assert fallkennung('dublette', [GUID_A]) != fallkennung('dublette', [GUID_A, GUID_B])

    def test_gleiche_menge_bei_anderer_art_ergibt_andere_kennung(self):
        """Ein fachlicher Fall über dieselben Belege ist ein anderer Fall."""
        assert fallkennung('dublette', [GUID_A]) != fallkennung('fachlich', [GUID_A])

    def test_fachfall_ohne_guids_nutzt_den_ersatzbezug(self):
        eins = fallkennung('fachlich', [], 'prüfung_2026-06.json#P1')
        zwei = fallkennung('fachlich', [], 'prüfung_2026-06.json#P2')
        assert eins != zwei

    def test_ohne_guids_und_ohne_ersatzbezug_wird_abgelehnt(self):
        """Ein nicht identifizierbarer Fall darf nicht stillschweigend entstehen."""
        with pytest.raises(ValueError):
            fallkennung('fachlich', [])

    def test_unbekannte_art_wird_abgelehnt(self):
        with pytest.raises(ValueError):
            fallkennung('irgendwas', [GUID_A])

    def test_guid_mit_trennzeichen_wird_abgelehnt(self):
        """Sonst waeren ['A|B'] und ['A', 'B'] derselbe Fall.

        Die GUIDs kommen ungeprueft aus fremden JSON-Dateien.
        """
        with pytest.raises(ValueError):
            fallkennung('dublette', ['A|B'])

    def test_normalisiere_guid_entfernt_leerraum(self):
        assert normalisiere_guid(f'  {GUID_A.lower()} ') == GUID_A


class TestAntwortdeutung:
    @pytest.mark.parametrize('antwort,erwartet', [
        ('Dublette(n) löschen (Empfehlung)', 'entfernen'),
        ('Alle behalten (keine Dublette)', 'alle_behalten'),
        ('Komplett entfernen (gehört nicht in DATEV)', 'komplett_entfernen'),
        ('Unsicher - später klären', 'vertagt'),
    ])
    def test_die_vier_standardausgaenge_werden_uebersetzt(self, antwort, erwartet):
        assert ergebnis_aus_antwort(antwort) == erwartet

    @pytest.mark.parametrize('antwort', [
        'Bahnticket - 7%',
        'Privat - raus aus der Buchhaltung',
        'Auslands-/US-Anbieter - 0% (Reverse Charge)',
        'Unklar - PDF prüfen',
        'Anderer Fall - siehe Nachricht',
        'Ja - Zollquittung (EUSt-Fall Kz62, Eigenbeleg TEST-1001 ersetzt)',
    ])
    def test_fallspezifische_antworten_werden_nicht_gedeutet(self, antwort):
        """Steuersemantik wird nicht geraten - der Wortlaut trägt die Bedeutung."""
        assert ergebnis_aus_antwort(antwort) == ERGEBNIS_SONSTIGES


class TestErgebnisDateiLesen:
    def test_dublettengruppe_wird_zu_einem_dublettenfall(self):
        staende = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06',
            {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
            entfernen={'D01': [GUID_A]},
            behalten={'D01': GUID_B},
        ), 'quelle.json')
        assert len(staende) == 1
        stand = staende[0]
        assert stand.art == 'dublette'
        assert stand.ergebnis == 'entfernen'
        assert stand.behalten_id == GUID_B
        assert stand.entfernen_ids == (GUID_A,)
        assert stand.beleg_ids == tuple(sorted([GUID_A, GUID_B]))
        assert stand.optionen == DUBLETTEN_OPTIONEN

    def test_mehrmonats_bereich_wird_in_von_und_bis_zerlegt(self):
        staende = lies_ergebnis_datei(_ergebnis_datei(
            '2025-08 bis 2026-07',
            {'Z-HASH-1': {'antwort': 'Alle behalten (keine Dublette)'}},
            entfernen={'Z-HASH-1': [GUID_A, GUID_B]},
        ), 'quelle.json')
        assert staende[0].periode_von == '2025-08'
        assert staende[0].periode_bis == '2026-07'

    def test_einzelmonat_setzt_von_gleich_bis(self):
        staende = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06', {'D01': {'antwort': 'Alle behalten (keine Dublette)'}},
            entfernen={'D01': [GUID_A]},
        ), 'quelle.json')
        assert staende[0].periode_von == staende[0].periode_bis == '2026-06'

    def test_antwort_ohne_guids_wird_zum_fachfall(self):
        staende = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06', {'P2': {'antwort': 'Bahnticket - 7%', 'notiz': 'DB'}},
        ), 'quelle.json')
        assert staende[0].art == 'fachlich'
        assert staende[0].beleg_ids == ()
        assert staende[0].ergebnis == ERGEBNIS_SONSTIGES

    def test_tausch_dreht_keeper_und_ziel(self):
        """8766 speichert die Rollen STATISCH und rechnet den Tausch nicht ein.

        Der Server schreibt löschkandidaten/behalten_ids aus der Gruppendefinition
        (`daten["gruppen"]`); `tausch` steht nur in der Antwort. Wer ihn ignoriert,
        übernimmt die umgekehrte Entscheidung und entfernt in DATEV am Ende den
        Beleg, den der Mensch behalten wollte.
        """
        staende = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06',
            {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)', 'tausch': True}},
            entfernen={'D01': [GUID_A]}, behalten={'D01': GUID_B},
        ), 'quelle.json')
        assert staende[0].behalten_id == GUID_A
        assert staende[0].entfernen_ids == (GUID_B,)

    def test_tausch_aendert_die_fallkennung_nicht(self):
        """Die Gruppenmitgliedschaft bleibt dieselbe - nur die Rollen drehen."""
        ohne = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06', {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
            entfernen={'D01': [GUID_A]}, behalten={'D01': GUID_B},
        ), 'quelle.json')
        mit = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06',
            {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)', 'tausch': True}},
            entfernen={'D01': [GUID_A]}, behalten={'D01': GUID_B},
        ), 'quelle.json')
        assert ohne[0].fall_id == mit[0].fall_id

    def test_tausch_bei_mehreren_kandidaten_ist_kein_auftrag(self):
        """Zwei Keeper gibt das Modell nicht her - lieber kein Auftrag als geraten."""
        staende = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06',
            {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)', 'tausch': True}},
            entfernen={'D01': [GUID_A, 'CCCCCCCC-0000-0000-0000-000000000003']},
            behalten={'D01': GUID_B},
        ), 'quelle.json')
        assert staende[0].ergebnis == ERGEBNIS_SONSTIGES
        assert staende[0].entfernen_ids == ()

    def test_alle_behalten_traegt_keine_zielbelege(self):
        """`löschkandidaten` ist die Rollenverteilung der Gruppe, nicht der Auftrag.

        Die Quelle führt sie auch bei 'Alle behalten'. Ungeprüft
        übernommen entstünde eine Entscheidung, die sich selbst widerspricht.
        """
        staende = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06', {'D01': {'antwort': 'Alle behalten (keine Dublette)'}},
            entfernen={'D01': [GUID_A]}, behalten={'D01': GUID_B},
        ), 'quelle.json')
        assert staende[0].ergebnis == 'alle_behalten'
        assert staende[0].entfernen_ids == ()

    def test_vertagt_traegt_keine_zielbelege(self):
        staende = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06', {'D01': {'antwort': 'Unsicher - später klären'}},
            entfernen={'D01': [GUID_A]}, behalten={'D01': GUID_B},
        ), 'quelle.json')
        assert staende[0].ergebnis == 'vertagt'
        assert staende[0].entfernen_ids == ()

    def test_komplett_entfernen_ohne_bekannte_gruppe_ist_kein_auftrag(self):
        """Ohne Keeper kennt man nur die Kandidaten, nicht die ganze Gruppe.

        Der unbekannte Keeper bliebe stehen, obwohl nichts von der Gruppe nach
        DATEV gehoert - ein Auftrag ueber eine Teilmenge, der wie einer ueber das
        Ganze aussieht.
        """
        staende = lies_ergebnis_datei(
            {'monat': '2026-06',
             'antworten': {'D01': {'antwort': 'Komplett entfernen (gehört nicht in DATEV)'}},
             'löschkandidaten': {'D01': [GUID_A]}},
            'alt.json')
        assert staende[0].ergebnis == ERGEBNIS_SONSTIGES
        assert staende[0].entfernen_ids == ()

    def test_fehlender_keeper_einer_einzelnen_gruppe_bindet_an_die_quelle(self):
        """Das Feld kann auf Dateiebene da sein und fuer DIESE Gruppe fehlen."""
        mit_keeper = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06', {'D01': {'antwort': 'Alle behalten (keine Dublette)'}},
            entfernen={'D01': [GUID_A]}, behalten={'D01': GUID_B},
        ), 'q.json')
        ohne_keeper = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06', {'D01': {'antwort': 'Alle behalten (keine Dublette)'},
                        'D02': {'antwort': 'Alle behalten (keine Dublette)'}},
            entfernen={'D01': [GUID_A], 'D02': [GUID_A]}, behalten={'D01': GUID_B},
        ), 'q.json')
        # D02 hat keinen Keeper -> andere Kennung als die vollstaendige Gruppe
        d02 = [s for s in ohne_keeper if s.quell_gruppen_id == 'D02'][0]
        assert d02.fall_id != mit_keeper[0].fall_id

    def test_komplett_entfernen_nimmt_die_ganze_gruppe(self):
        """Auch der Keeper - die Gruppe gehört gar nicht nach DATEV."""
        staende = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06', {'D01': {'antwort': 'Komplett entfernen (gehört nicht in DATEV)'}},
            entfernen={'D01': [GUID_A]}, behalten={'D01': GUID_B},
        ), 'quelle.json')
        assert set(staende[0].entfernen_ids) == {GUID_A, GUID_B}
        assert staende[0].behalten_id is None

    def test_datei_ohne_keeper_feld_wird_an_die_quelle_gebunden(self):
        """Eine Teilmenge zu fingerprinten würde Gruppen verschmelzen lassen.

        Ohne 'behalten_ids' kennt man nur die Kandidaten. Derselbe Fall bekäme in
        einem späteren Lauf eine andere Kennung, sein Widerspruch bliebe unentdeckt.
        """
        ohne_feld = lies_ergebnis_datei(
            {'monat': '2026-06',
             'antworten': {'D01': {'antwort': 'Alle behalten (keine Dublette)'}},
             'löschkandidaten': {'D01': [GUID_A]}},
            'alt.json')
        mit_feld = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06', {'D01': {'antwort': 'Alle behalten (keine Dublette)'}},
            entfernen={'D01': [GUID_A]}, behalten={'D01': ''},
        ), 'neu.json')
        assert ohne_feld[0].fall_id != mit_feld[0].fall_id

    def test_alle_behalten_traegt_keinen_keeper(self):
        """Sonst liesse sich die Zeile später als Auftrag zum Entfernen lesen."""
        staende = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06', {'D01': {'antwort': 'Alle behalten (keine Dublette)'}},
            entfernen={'D01': [GUID_A]}, behalten={'D01': GUID_B},
        ), 'quelle.json')
        assert staende[0].behalten_id is None

    def test_entfernen_ohne_zielmenge_wird_nicht_als_auftrag_gefuehrt(self):
        """Ein Entfernen-Auftrag mit leerer Zielmenge ist kein Auftrag."""
        staende = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06', {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
            behalten={'D01': GUID_B},
        ), 'quelle.json')
        assert staende[0].ergebnis == ERGEBNIS_SONSTIGES

    def test_entfernen_ohne_keeper_wird_nicht_als_auftrag_gefuehrt(self):
        """Die älteste Quelldatei kennt kein 'behalten_ids'.

        Den Keeper zu raten könnte die ganze Gruppe kosten - der Stand bleibt
        als Wortlaut erhalten, aber nicht als Auftrag.
        """
        staende = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06', {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
            entfernen={'D01': [GUID_A]},
        ), 'quelle.json')
        assert staende[0].ergebnis == ERGEBNIS_SONSTIGES
        assert staende[0].quell_antwort == 'Dublette(n) löschen (Empfehlung)'

    def test_antwort_ohne_text_wird_uebersprungen(self):
        staende = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06', {'D01': {'notiz': 'nur eine Notiz'}},
            entfernen={'D01': [GUID_A]},
        ), 'quelle.json')
        assert staende == []

    def test_rohdaten_bleiben_vollstaendig_erhalten(self):
        """Notiz, aktion_erledigt und tausch dürfen nicht verloren gehen."""
        roh = {'antwort': 'Alle behalten (keine Dublette)', 'notiz': 'x',
               'aktion_erledigt': True, 'tausch': 'y'}
        staende = lies_ergebnis_datei(_ergebnis_datei(
            '2026-06', {'D01': roh}, entfernen={'D01': [GUID_A]},
        ), 'quelle.json')
        assert staende[0].rohdaten == roh


class TestKonflikterkennung:
    def _stand(self, quelldatei, ergebnis, behalten, entfernen):
        return QuellStand(
            fall_id='F1', art='dublette', quelldatei=quelldatei,
            quell_gruppen_id='D01', quell_antwort='x', ergebnis=ergebnis,
            behalten_id=behalten, entfernen_ids=entfernen,
            beleg_ids=tuple(sorted([GUID_A, GUID_B])),
            periode_von='2026-06', periode_bis='2026-06',
        )

    def test_gleiche_entscheidung_aus_zwei_laeufen_ist_kein_konflikt(self):
        faelle = fasse_faelle_zusammen([
            self._stand('a.json', 'entfernen', GUID_B, (GUID_A,)),
            self._stand('b.json', 'entfernen', GUID_B, (GUID_A,)),
        ])
        assert len(faelle) == 1
        assert not faelle[0].strittig
        assert faelle[0].geltender_stand is not None

    def test_getauschter_keeper_ist_ein_konflikt(self):
        """Der gefährlichste Fall: sieht nach Einigkeit aus, kostet beide Belege."""
        faelle = fasse_faelle_zusammen([
            self._stand('a.json', 'entfernen', GUID_B, (GUID_A,)),
            self._stand('b.json', 'entfernen', GUID_A, (GUID_B,)),
        ])
        assert faelle[0].strittig
        assert faelle[0].geltender_stand is None

    def test_verschiedene_ergebnisse_sind_ein_konflikt(self):
        faelle = fasse_faelle_zusammen([
            self._stand('a.json', 'entfernen', GUID_B, (GUID_A,)),
            self._stand('b.json', 'alle_behalten', None, ()),
        ])
        assert faelle[0].strittig

    def test_abweichende_notiz_allein_ist_kein_konflikt(self):
        eins = self._stand('a.json', 'alle_behalten', None, ())
        zwei = QuellStand(**{**eins.__dict__, 'quelldatei': 'b.json',
                             'rohdaten': {'notiz': 'anders'}})
        assert not fasse_faelle_zusammen([eins, zwei])[0].strittig

    def test_zeitraum_waechst_auf_die_spannweite_aller_staende(self):
        """Sonst fiele ein Fall aus der Monatsabfrage, in der er vorkam."""
        eins = self._stand('a.json', 'alle_behalten', None, ())
        zwei = QuellStand(**{**eins.__dict__, 'quelldatei': 'b.json',
                             'periode_von': '2025-08', 'periode_bis': '2026-07'})
        fall = fasse_faelle_zusammen([eins, zwei])[0]
        assert (fall.periode_von, fall.periode_bis) == ('2025-08', '2026-07')

    def test_verschiedene_faelle_bleiben_getrennt(self):
        eins = self._stand('a.json', 'alle_behalten', None, ())
        zwei = QuellStand(**{**eins.__dict__, 'fall_id': 'F2'})
        assert len(fasse_faelle_zusammen([eins, zwei])) == 2


class TestRollenstreit:
    """Ein Beleg bleibt in einem Fall und soll in einem anderen weg.

    Jede Entscheidung ist für sich widerspruchsfrei, im Verbund nicht.
    """

    def test_gemeinsamer_beleg_mit_gegensaetzlicher_rolle_wird_gefunden(self):
        strittig = belege_mit_rollenstreit([
            {'fall_id': 'X', 'behalten_id': GUID_A, 'entfernen_ids': [GUID_B]},
            {'fall_id': 'Y', 'behalten_id': 'CCCC', 'entfernen_ids': [GUID_A]},
        ])
        assert strittig == {GUID_A: {'X', 'Y'}}

    def test_alle_behalten_schuetzt_jeden_beleg_der_gruppe(self):
        """'alle behalten' nennt keinen einzelnen Keeper - es behaelt jeden.

        Ohne diese Regel truege so ein Fall gar keine Bleibe-Rolle bei und ein
        ueberlappender Fall duerfte einen seiner Belege entfernen.
        """
        strittig = belege_mit_rollenstreit([
            {'fall_id': 'X', 'ergebnis': 'alle_behalten', 'behalten_id': None,
             'entfernen_ids': [], 'beleg_ids': [GUID_A, GUID_B]},
            {'fall_id': 'Y', 'ergebnis': 'entfernen', 'behalten_id': 'CCCC',
             'entfernen_ids': [GUID_A], 'beleg_ids': [GUID_A, 'CCCC']},
        ])
        assert strittig == {GUID_A: {'X', 'Y'}}

    def test_derselbe_beleg_in_beiden_faellen_als_ziel_ist_kein_streit(self):
        """Zweimal entfernen ist dasselbe Ziel, kein Widerspruch."""
        assert belege_mit_rollenstreit([
            {'fall_id': 'X', 'behalten_id': GUID_A, 'entfernen_ids': [GUID_B]},
            {'fall_id': 'Y', 'behalten_id': 'CCCC', 'entfernen_ids': [GUID_B]},
        ]) == {}

    def test_derselbe_beleg_zweimal_als_keeper_ist_kein_streit(self):
        assert belege_mit_rollenstreit([
            {'fall_id': 'X', 'behalten_id': GUID_A, 'entfernen_ids': [GUID_B]},
            {'fall_id': 'Y', 'behalten_id': GUID_A, 'entfernen_ids': ['CCCC']},
        ]) == {}

    def test_keeper_und_ziel_im_selben_fall_wird_ebenfalls_gemeldet(self):
        """Diesen Zustand verhindern schon zwei andere Schranken.

        Die Prüfung der einzelnen Entscheidung und der CHECK in Migration 097
        lassen ihn nicht entstehen. Sollte er es doch, ist er ein echter
        Widerspruch - dann ist Melden richtig und Übergehen wäre eine Lücke.
        """
        assert belege_mit_rollenstreit([
            {'fall_id': 'X', 'behalten_id': GUID_A, 'entfernen_ids': [GUID_A]},
        ]) == {GUID_A: {'X'}}

    def test_gross_und_kleinschreibung_verdeckt_den_streit_nicht(self):
        strittig = belege_mit_rollenstreit([
            {'fall_id': 'X', 'behalten_id': GUID_A.lower(), 'entfernen_ids': []},
            {'fall_id': 'Y', 'behalten_id': None, 'entfernen_ids': [GUID_A]},
        ])
        assert strittig == {GUID_A: {'X', 'Y'}}


class TestHinweise:
    def test_hinweis_wird_ueber_die_belegmenge_zugeordnet(self):
        """Nicht über die 'id' der Datei - die ist wie überall lauf-relativ."""
        hinweise = hinweise_je_fall([
            {'id': '2025-09-D01', 'beleg_ids': [GUID_A, GUID_B],
             'hinweis': 'gebucht - nicht löschbar, Partner prüfen'},
        ])
        assert hinweise[fallkennung('dublette', [GUID_B, GUID_A])] == \
            'gebucht - nicht löschbar, Partner prüfen'

    def test_gruppe_ohne_hinweis_wird_uebersprungen(self):
        assert hinweise_je_fall([{'id': 'X', 'beleg_ids': [GUID_A], 'hinweis': '  '}]) == {}

    def test_gruppe_ohne_belege_wird_uebersprungen(self):
        assert hinweise_je_fall([{'id': 'X', 'beleg_ids': [], 'hinweis': 'egal'}]) == {}

    def test_fremde_eintragsformen_brechen_nicht(self):
        assert hinweise_je_fall(['kein dict', None]) == {}


class TestFachfallAnreicherung:
    def test_frage_und_optionen_werden_ergaenzt(self):
        stand = QuellStand(
            fall_id='F1', art='fachlich', quelldatei='q.json', quell_gruppen_id='P2',
            quell_antwort='Bahnticket - 7%', ergebnis=ERGEBNIS_SONSTIGES,
            behalten_id=None, entfernen_ids=(), beleg_ids=(),
        )
        angereichert = reichere_fachfaelle_an([stand], {
            'P2': {'frage': 'Bahnticket oder andere Leistung?',
                   'optionen': ['Bahnticket - 7%', 'Andere Leistung - 19%'],
                   'datei': 'db.pdf'},
        }, 'q.json')
        assert angereichert[0].frage == 'Bahnticket oder andere Leistung?'
        assert angereichert[0].optionen == ('Bahnticket - 7%', 'Andere Leistung - 19%')
        assert angereichert[0].dateien == ('db.pdf',)

    def test_fremde_quelldatei_wird_nicht_angereichert(self):
        """Prüffall-IDs wie 'P1' sind nur je Quelle eindeutig, nicht global."""
        stand = QuellStand(
            fall_id='F1', art='fachlich', quelldatei='andere.json', quell_gruppen_id='P2',
            quell_antwort='x', ergebnis=ERGEBNIS_SONSTIGES,
            behalten_id=None, entfernen_ids=(), beleg_ids=(),
        )
        angereichert = reichere_fachfaelle_an([stand], {'P2': {'frage': 'falsch'}}, 'q.json')
        assert angereichert[0].frage == ''
