"""Der Fallkatalog als Testsuite: jede Variante eines Dublettenlaufs, durchgespielt und geprüft.

Drei Ebenen:
1. Je Szenario: erwartete Zähler je Lauf und erwarteter Endzustand je Fall.
2. Der ganze Katalog in EINER Datenbank (Grundlage des Demo-Seeds): disjunkte GUIDs, keine
   Wechselwirkung zwischen den Szenarien.
3. Invarianten über alle Szenarien: Importer und Schnittstelle konvergieren (was der Importer als
   Entscheidung schreibt, würde die Schnittstelle annehmen; nie eine zerstörende Entscheidung auf
   gesperrten oder unvollständigen Fällen), und der Trockenlauf meldet dieselben Zähler wie der
   Echtlauf.
"""
import sqlite3
import sys
from pathlib import Path

import pytest

API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_DIR / 'scripts'))

from belegpruefung_testfaelle import (  # noqa: E402
    KATALOG,
    TROCKENLAUF_ZAEHLER,
    importiere,
    lies_entscheidungen,
    lies_faelle,
    lies_quellstaende,
    spiele,
)
from app.repositories.beleg_pruefung_repo import EntscheidungUngueltig, _pruefe_entscheidung  # noqa: E402
from app.services.beleg_pruefung import belege_mit_rollenstreit, ist_nicht_loeschbar  # noqa: E402

MIGRATION = API_DIR / 'migrations' / '097_beleg_pruefung.sql'
ZERSTOEREND = ('entfernen', 'komplett_entfernen')


@pytest.fixture
def db():
    verbindung = sqlite3.connect(':memory:')
    verbindung.executescript(MIGRATION.read_text(encoding='utf-8'))
    yield verbindung
    verbindung.close()


def _finde(faelle: dict, erwartet: dict, kennung: str) -> tuple[str, dict]:
    if erwartet.get('art') == 'fachlich':
        treffer = [(i, f) for i, f in faelle.items() if f['art'] == 'fachlich']
    else:
        ids = tuple(sorted(erwartet['beleg_ids']))
        treffer = [(i, f) for i, f in faelle.items() if f['beleg_ids'] == ids]
    assert len(treffer) == 1, f'{kennung}: Fall {erwartet} nicht eindeutig gefunden ({len(treffer)}x)'
    return treffer[0]


def _spiele_alle(db, tmp_path):
    for szenario in KATALOG:
        pfad = tmp_path / szenario.kennung
        pfad.mkdir()
        spiele(szenario, db, pfad)


def _pruefe_zaehler(kennung, erwartet_je_lauf, beobachtet):
    for nr, (erwartet, zahlen) in enumerate(zip(erwartet_je_lauf, beobachtet), start=1):
        for name, wert in erwartet.items():
            assert zahlen[name] == wert, f'{kennung} Lauf {nr}: Zähler {name}={zahlen[name]}, erwartet {wert}'


def _pruefe_faelle(kennung, erwartete_faelle, db):
    faelle, entscheidungen = lies_faelle(db), lies_entscheidungen(db)
    for erwartet in erwartete_faelle:
        fall_id, fall = _finde(faelle, erwartet, kennung)
        entscheidung = entscheidungen.get(fall_id)
        for name, wert in erwartet.items():
            if name in ('beleg_ids', 'art'):
                continue
            if name == 'ergebnis':
                assert (entscheidung['ergebnis'] if entscheidung else None) == wert, \
                    f'{kennung}: Ergebnis von {erwartet}'
            elif name in ('behalten_id', 'entfernen_ids', 'antwort_text', 'herkunft'):
                assert entscheidung is not None and entscheidung[name] == wert, \
                    f'{kennung}: {name} von {erwartet}'
            else:
                assert fall[name] == wert, f'{kennung}: {name} von {erwartet}'
    return faelle


class TestSzenarien:
    @pytest.mark.parametrize('szenario', KATALOG, ids=lambda s: s.kennung)
    def test_szenario_erzeugt_zaehler_und_endzustand(self, db, tmp_path, szenario):
        beobachtet = spiele(szenario, db, tmp_path)
        _pruefe_zaehler(szenario.kennung, [lauf.zahlen for lauf in szenario.laeufe], beobachtet)
        faelle = _pruefe_faelle(szenario.kennung, szenario.faelle, db)
        assert len(faelle) == len(szenario.faelle), f'{szenario.kennung}: Anzahl Fälle'

    @pytest.mark.parametrize('szenario', [
        pytest.param(s, id=s.kennung, marks=pytest.mark.xfail(strict=True, reason=s.bekannter_fehler))
        for s in KATALOG if s.bekannter_fehler
    ])
    def test_bekannter_fehler_ist_noch_offen(self, db, tmp_path, szenario):
        """Die fachlich richtige Erwartung eines bekannten Fehlers. Läuft als xfail(strict): sobald
        der Fix da ist, schlägt dieser Test an - dann `nach_fix` in die Basis übernehmen und
        `bekannter_fehler` leeren."""
        beobachtet = spiele(szenario, db, tmp_path)
        _pruefe_zaehler(szenario.kennung, szenario.nach_fix.get('zahlen', []), beobachtet)
        _pruefe_faelle(szenario.kennung, szenario.nach_fix.get('faelle', []), db)

    def test_kennungen_und_guids_sind_disjunkt(self):
        kennungen = [s.kennung for s in KATALOG]
        assert len(kennungen) == len(set(kennungen))
        alle = [g for s in KATALOG for g in s.guids]
        assert len(alle) == len(set(alle)), 'zwei Szenarien teilen eine GUID'


class TestGanzerKatalog:
    def test_alle_szenarien_passen_zusammen_in_eine_datenbank(self, db, tmp_path):
        """Grundlage des Demo-Seeds: der ganze Katalog nebeneinander, ohne Wechselwirkung."""
        _spiele_alle(db, tmp_path)
        faelle = lies_faelle(db)
        assert len(faelle) == sum(len(s.faelle) for s in KATALOG)
        # Rollenstreit entsteht nur innerhalb von V3 - kein Szenario streut in ein anderes.
        assert sum(1 for f in faelle.values() if f['grund'] == 'rollenstreit') == 2

    def test_konvergenz_importer_und_schnittstelle(self, db, tmp_path):
        """Was der Importer als geltende Entscheidung schreibt, würde die Schnittstelle annehmen.

        Genau diese Klasse hat Codex in den Bedienleisten-Runden 3 und 4 gefunden: der Importer
        schrieb per SQL an _pruefe_entscheidung vorbei. Die Regel gilt jetzt für den ganzen
        Katalog - und keine zerstörende Entscheidung liegt je auf einem gesperrten oder
        unvollständigen Fall.
        """
        _spiele_alle(db, tmp_path)
        faelle, entscheidungen = lies_faelle(db), lies_entscheidungen(db)
        geprueft = 0
        for fall_id, entscheidung in entscheidungen.items():
            if entscheidung['herkunft'] != 'import':
                # Menschliche Entscheidungen setzt der Katalog selbst (V6b, V9); eine
                # Handentscheidung kann einer später gemeldeten Sperre vorausgehen und bleibt
                # dann bewusst stehen (Fachregel, Codex-Runde 5).
                continue
            fall = faelle[fall_id]
            fall_dict = {'beleg_ids': list(fall['beleg_ids']),
                         'gruppe_vollstaendig': bool(fall['ganze_gruppe']),
                         'hinweis': fall['hinweis']}
            if entscheidung['ergebnis'] in ZERSTOEREND:
                assert fall['ganze_gruppe'], f'zerstörend auf unvollständiger Gruppe: {fall_id}'
                assert not ist_nicht_loeschbar(fall['hinweis']), f'zerstörend trotz Sperre: {fall_id}'
            try:
                _pruefe_entscheidung(fall_dict, entscheidung['ergebnis'], entscheidung['behalten_id'],
                                     entscheidung['entfernen_ids'], entscheidung['antwort_text'])
            except EntscheidungUngueltig as fehler:
                pytest.fail(f'Importer schrieb, was die Schnittstelle ablehnt ({fall_id}): {fehler}')
            geprueft += 1
        assert geprueft >= 6, 'zu wenige Import-Entscheidungen im Katalog, Invariante wäre leer'

        # Und über alle Entscheidungen hinweg: kein Rollenstreit (die Schnittstelle prüft ihn in
        # _pruefe_rollenstreit mit derselben Funktion gegen alle anderen geltenden Entscheidungen -
        # der Importer muss ihn in _loese_rollenstreit_auf vollständig aufgelöst haben).
        geltend = [
            {'fall_id': fall_id, 'ergebnis': e['ergebnis'], 'behalten_id': e['behalten_id'],
             'entfernen_ids': e['entfernen_ids'], 'beleg_ids': list(faelle[fall_id]['beleg_ids'])}
            for fall_id, e in entscheidungen.items()
        ]
        assert belege_mit_rollenstreit(geltend) == {}, 'Rollenstreit zwischen geltenden Entscheidungen'

    def test_fachliche_entscheidungen_tragen_ihre_bedeutung_im_wortlaut(self, db, tmp_path):
        """Gilt heute (V10 hat noch keine Entscheidung) UND nach dem Fix des bekannten Fehlers:
        trägt ein fachlicher Fall eine Entscheidung, dann 'sonstiges' mit dem Wortlaut seines
        Quellstands und ohne Zielmenge - alles andere wäre eine geratene Übersetzung. Diese
        Invariante steht bewusst ausserhalb des xfail, damit ein halb richtiger Fix nicht still als
        'erwarteter Fehler' durchläuft (Codex-Fund, S1-Runde 2). Der Wortlaut-Abgleich gilt nur für
        den Importer, der nichts erfinden darf - eine Handentscheidung (V10b) antwortet dagegen
        bewusst mit eigenen Worten, die in keinem Quellstand stehen."""
        _spiele_alle(db, tmp_path)
        faelle, entscheidungen, quellen = lies_faelle(db), lies_entscheidungen(db), lies_quellstaende(db)
        fachlich = [fall_id for fall_id, f in faelle.items() if f['art'] == 'fachlich']
        assert fachlich, 'der Katalog muss mindestens einen fachlichen Prüffall enthalten'
        for fall_id in fachlich:
            staende = quellen.get(fall_id, [])
            assert staende and all(st['ergebnis'] == 'sonstiges' for st in staende), \
                f'fachlicher Quellstand muss sonstiges sein: {fall_id}'
            entscheidung = entscheidungen.get(fall_id)
            if entscheidung is None:
                continue
            assert entscheidung['ergebnis'] == 'sonstiges'
            assert entscheidung['entfernen_ids'] == [] and entscheidung['behalten_id'] is None
            if entscheidung['herkunft'] == 'import':
                assert entscheidung['antwort_text'] in {st['antwort_text'] for st in staende}
            # Und der Fallzustand muss zur Entscheidung passen - ein Teil-Fix, der die Entscheidung
            # schreibt, aber Status, Gruppe oder Vollziehbarkeit im alten Zustand lässt, fiele sonst
            # still als 'erwarteter Fehler' durch (Codex, S1-Runde 3).
            fall = faelle[fall_id]
            assert fall['status'] == 'entschieden', f'fachlich mit Entscheidung, aber status={fall["status"]}'
            assert fall['ganze_gruppe'] == 1, 'fachlich mit Entscheidung darf nicht als unvollständig gelten'
            assert fall['vollziehbar'] == 1, 'fachlich hat nichts zu vollziehen - darf nicht als unvollziehbar gelten'

    def test_trockenlauf_meldet_dieselben_zaehler_wie_der_echtlauf(self, db, tmp_path):
        """Der Trockenlauf ist das Sicherheitsnetz vor dem echten Lauf - er muss dasselbe sehen.

        Ausgenommen sind Szenarien mit Handarbeit zwischen den Läufen: den Grabstein `von_mensch`
        liest nur der Schreibzweig (bekannte Lücke, Codex-Runde 5 P3).
        """
        for szenario in KATALOG:
            if szenario.handarbeit:
                continue
            pfad = tmp_path / szenario.kennung
            pfad.mkdir()
            for nr, lauf in enumerate(szenario.laeufe, start=1):
                lauf.dateien(pfad)
                bekannt = lauf.bekannt if lauf.bekannt is not None else set(szenario.guids)
                trocken = importiere(db, pfad, bekannt, trocken=True)
                echt = importiere(db, pfad, bekannt)
                for name in TROCKENLAUF_ZAEHLER:
                    assert trocken[name] == echt[name], \
                        f'{szenario.kennung} Lauf {nr}: Trockenlauf {name}={trocken[name]}, Echtlauf {echt[name]}'
