"""Tests des Übernahmelaufs gegen eine Temp-Datenbank.

Das Skript ist der gefährlichste Pfad des Moduls: es schreibt direkt in die
Tabellen und umgeht damit die Prüfungen des Repositories. Diese Tests sichern
die Invarianten, die sonst nur der Lauf gegen echte Daten belegt.
"""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_DIR / 'scripts'))

from import_belegpruefung import lade_quellen, schreibe  # noqa: E402
from app.services.beleg_pruefung import fasse_faelle_zusammen  # noqa: E402
# Die Bausteine (Quelldateien, Übernahmelauf, Leser) leben seit dem Fallkatalog in
# scripts/belegpruefung_testfaelle.py - eine Quelle für diese Tests, den Katalog-Test und den
# Demo-Seed. Die lokalen Namen bleiben, damit die Fälle unten lesbar bleiben.
from belegpruefung_testfaelle import (  # noqa: E402
    importiere as _uebernimm,
    lies_entscheidungen as _entscheidungen,
    lies_faelle as _faelle,
    schreibe_ergebnis as _ergebnis,
)

MIGRATION = API_DIR / 'migrations' / '097_beleg_pruefung.sql'

GUID_A = 'AAAAAAAA-0000-0000-0000-000000000001'
GUID_B = 'BBBBBBBB-0000-0000-0000-000000000002'
GUID_C = 'CCCCCCCC-0000-0000-0000-000000000003'
GUID_D = 'DDDDDDDD-0000-0000-0000-000000000004'


@pytest.fixture
def db():
    verbindung = sqlite3.connect(':memory:')
    verbindung.executescript(MIGRATION.read_text(encoding='utf-8'))
    yield verbindung
    verbindung.close()


class TestGrundlauf:
    def test_einiger_stand_wird_uebernommen(self, db, tmp_path):
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _uebernimm(db, tmp_path)
        entscheidung = next(iter(_entscheidungen(db).values()))
        assert entscheidung['ergebnis'] == 'entfernen'
        assert entscheidung['behalten_id'] == GUID_B
        assert entscheidung['entfernen_ids'] == [GUID_A]

    def test_zweiter_lauf_verdoppelt_nichts(self, db, tmp_path):
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        erst = _uebernimm(db, tmp_path)
        zweit = _uebernimm(db, tmp_path)
        assert erst['faelle'] == zweit['faelle']
        assert db.execute('SELECT COUNT(*) FROM beleg_pruefung_quelle').fetchone()[0] == 1

    def test_vollziehbar_nur_bei_bekannten_belegen(self, db, tmp_path):
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _uebernimm(db, tmp_path, bekannt={GUID_A})  # GUID_B fehlt
        assert db.execute('SELECT vollziehbar FROM beleg_pruefung_fall').fetchone()[0] == 0


class TestQuellwiderspruch:
    def test_getauschter_keeper_wird_zum_konflikt_ohne_entscheidung(self, db, tmp_path):
        """Der gefährlichste Fall: sieht nach Einigkeit aus, kostet beide Belege."""
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _ergebnis(tmp_path, 'b', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_B]}, {'D01': GUID_A})
        _uebernimm(db, tmp_path)
        fall = next(iter(_faelle(db).values()))
        assert fall['status'] == 'konflikt'
        assert fall['grund'] == 'quellen'
        assert _entscheidungen(db) == {}


class TestFreitextWiderspruch:
    def test_zwei_verschiedene_freitexte_sind_ein_konflikt(self, db, tmp_path):
        """Bei 'sonstiges' traegt allein der Wortlaut die Bedeutung.

        Ergebnis, Keeper und Zielmenge sind dort immer gleich (sonstiges/None/leer) -
        ohne den Text gingen zwei voellig verschiedene Antworten als Einigkeit durch
        und der erste Wortlaut wuerde willkuerlich zur geltenden Entscheidung.
        """
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Anderer Fall - siehe Nachricht'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _ergebnis(tmp_path, 'b', '2026-06',
                  {'D01': {'antwort': 'Privat - raus aus der Buchhaltung'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _uebernimm(db, tmp_path)
        fall = next(iter(_faelle(db).values()))
        assert fall['status'] == 'konflikt'
        assert _entscheidungen(db) == {}

    def test_gleicher_freitext_ist_kein_konflikt(self, db, tmp_path):
        for name in ('a', 'b'):
            _ergebnis(tmp_path, name, '2026-06',
                      {'D01': {'antwort': 'Anderer Fall - siehe Nachricht'}},
                      {'D01': [GUID_A]}, {'D01': GUID_B})
        _uebernimm(db, tmp_path)
        assert next(iter(_faelle(db).values()))['status'] == 'entschieden'


class TestFehlendeQuelldatei:
    """Ein bewahrter Widerspruch darf nicht durch einen Teillauf verschwinden."""

    def test_konflikt_bleibt_wenn_die_gegenseite_nicht_mitgelesen_wird(self, db, tmp_path):
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _ergebnis(tmp_path, 'b', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_B]}, {'D01': GUID_A})
        _uebernimm(db, tmp_path)
        assert next(iter(_faelle(db).values()))['status'] == 'konflikt'

        # Zweiter Lauf sieht nur noch eine der beiden Dateien.
        (tmp_path / 'Prüfung_Ergebnis_b.json').unlink()
        zahlen = _uebernimm(db, tmp_path)
        assert zahlen['konflikt_aus_protokoll'] == 1
        assert next(iter(_faelle(db).values()))['status'] == 'konflikt'
        assert _entscheidungen(db) == {}

    def test_zurueckgezogener_gegenstand_loest_den_konflikt_sofort(self, db, tmp_path):
        """Die Gegenseite verschwindet aus einer weiterhin gelesenen Datei.

        Dann ist der Widerspruch aufgeloest und der Fall darf nicht bis zu einem
        zweiten Lauf im Konflikt haengen bleiben.
        """
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _ergebnis(tmp_path, 'b', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_B]}, {'D01': GUID_A})
        _uebernimm(db, tmp_path)
        assert next(iter(_faelle(db).values()))['status'] == 'konflikt'

        # Datei b bleibt da, ihre Gruppe verschwindet.
        _ergebnis(tmp_path, 'b', '2026-06', {}, {}, {})
        _uebernimm(db, tmp_path)
        assert next(iter(_faelle(db).values()))['status'] == 'entschieden'
        assert len(_entscheidungen(db)) == 1

    def test_trockenlauf_meldet_den_protokollkonflikt(self, db, tmp_path):
        """Sonst waere die Vorschau als Sicherheitsnetz wertlos."""
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _ergebnis(tmp_path, 'b', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_B]}, {'D01': GUID_A})
        _uebernimm(db, tmp_path)
        (tmp_path / 'Prüfung_Ergebnis_b.json').unlink()

        staende, dateien, hinweise = lade_quellen(tmp_path)
        trocken = schreibe(db, fasse_faelle_zusammen(staende), set(), hinweise, True, dateien)
        assert trocken['konflikt_aus_protokoll'] == 1
        assert trocken['entschieden'] == 0

    def test_ohne_gegenstand_wird_normal_entschieden(self, db, tmp_path):
        """Gegenprobe: ein Fall aus einer Datei bleibt entscheidbar."""
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _uebernimm(db, tmp_path)
        zahlen = _uebernimm(db, tmp_path)
        assert zahlen['konflikt_aus_protokoll'] == 0
        assert len(_entscheidungen(db)) == 1


class TestRollenstreit:
    def test_beleg_bleibt_hier_und_soll_dort_weg(self, db, tmp_path):
        """Zwei überlappende Gruppen, jede für sich widerspruchsfrei."""
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'},
                   'D02': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A], 'D02': [GUID_B]},
                  {'D01': GUID_B, 'D02': GUID_C})
        zahlen = _uebernimm(db, tmp_path)
        # GUID_B bleibt in D01 und soll in D02 weg.
        assert zahlen['rollenstreit'] == 2
        assert all(f['status'] == 'konflikt' and f['grund'] == 'rollenstreit'
                   for f in _faelle(db).values())
        assert _entscheidungen(db) == {}

    def test_alle_behalten_schuetzt_die_ganze_gruppe(self, db, tmp_path):
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Alle behalten (keine Dublette)'},
                   'D02': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A], 'D02': [GUID_B]},
                  {'D01': GUID_B, 'D02': GUID_C})
        zahlen = _uebernimm(db, tmp_path)
        assert zahlen['rollenstreit'] == 2


class TestUnvollstaendigeGruppe:
    def test_ohne_keeper_feld_wird_keine_entscheidung_gefuehrt(self, db, tmp_path):
        """Über Belege, die man nicht kennt, lässt sich nichts entscheiden."""
        _ergebnis(tmp_path, 'alt', '2026-06',
                  {'D01': {'antwort': 'Alle behalten (keine Dublette)'}},
                  {'D01': [GUID_A]}, behalten=None)
        zahlen = _uebernimm(db, tmp_path)
        assert zahlen['unvollstaendig_offen'] == 1
        fall = next(iter(_faelle(db).values()))
        assert fall['status'] == 'offen'
        assert fall['ganze_gruppe'] == 0
        assert _entscheidungen(db) == {}

    def test_der_quellstand_bleibt_nachlesbar(self, db, tmp_path):
        """Die Entscheidung entfällt, ihre Herkunft darf nicht verloren gehen."""
        _ergebnis(tmp_path, 'alt', '2026-06',
                  {'D01': {'antwort': 'Alle behalten (keine Dublette)'}},
                  {'D01': [GUID_A]}, behalten=None)
        _uebernimm(db, tmp_path)
        assert db.execute('SELECT COUNT(*) FROM beleg_pruefung_quelle').fetchone()[0] == 1


class TestQuelleAendertDieGruppe:
    """Die Quelle korrigiert ihre Gruppe - die Fallkennung wandert mit.

    Die Kennung hängt an der Belegmenge. Verliert derselbe Quelleintrag seinen
    Keeper, entsteht ein anderer Fall. Der alte dürfte seine übernommene
    Löschentscheidung dann nicht behalten: die Quelle deckt sie nicht mehr.
    """

    def _quelle_mit_keeper(self, tmp_path):
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})

    def _quelle_ohne_keeper(self, tmp_path):
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, behalten=None)

    def test_alte_loeschentscheidung_ueberlebt_den_kennungswechsel_nicht(self, db, tmp_path):
        self._quelle_mit_keeper(tmp_path)
        _uebernimm(db, tmp_path)
        assert len(_entscheidungen(db)) == 1

        self._quelle_ohne_keeper(tmp_path)
        zahlen = _uebernimm(db, tmp_path)
        assert zahlen['entwertet'] == 1
        assert _entscheidungen(db) == {}

    def test_der_alte_fall_wird_wieder_offen(self, db, tmp_path):
        self._quelle_mit_keeper(tmp_path)
        _uebernimm(db, tmp_path)
        alte_kennung = next(iter(_faelle(db)))

        self._quelle_ohne_keeper(tmp_path)
        _uebernimm(db, tmp_path)
        assert _faelle(db)[alte_kennung]['status'] == 'offen'

    def test_der_gewanderte_quellstand_haengt_nur_noch_am_neuen_fall(self, db, tmp_path):
        self._quelle_mit_keeper(tmp_path)
        _uebernimm(db, tmp_path)
        self._quelle_ohne_keeper(tmp_path)
        _uebernimm(db, tmp_path)
        kennungen = [z[0] for z in db.execute(
            "SELECT fall_id FROM beleg_pruefung_quelle WHERE quelldatei LIKE '%a.json'")]
        assert len(kennungen) == 1

    def test_menschliche_entscheidung_ueberlebt_den_kennungswechsel(self, db, tmp_path):
        """Wer den Fall gesehen hat, hat ihn verantwortet - das bleibt stehen."""
        self._quelle_mit_keeper(tmp_path)
        _uebernimm(db, tmp_path)
        alte_kennung = next(iter(_faelle(db)))
        db.execute("UPDATE beleg_pruefung_entscheidung SET herkunft='fynestra' WHERE fall_id=?",
                   (alte_kennung,))
        db.execute('UPDATE beleg_pruefung_fall SET von_mensch=1 WHERE id=?', (alte_kennung,))
        db.commit()

        self._quelle_ohne_keeper(tmp_path)
        _uebernimm(db, tmp_path)
        assert alte_kennung in _entscheidungen(db)

    def test_entfernte_gruppe_entwertet_die_entscheidung(self, db, tmp_path):
        """Die Gruppe verschwindet ganz aus der Quelle - ihr Auftrag auch."""
        self._quelle_mit_keeper(tmp_path)
        _uebernimm(db, tmp_path)
        assert len(_entscheidungen(db)) == 1

        _ergebnis(tmp_path, 'a', '2026-06', {}, {}, {})
        zahlen = _uebernimm(db, tmp_path)
        assert zahlen['entwertet'] == 1
        assert _entscheidungen(db) == {}

    def test_geleerte_antwort_entwertet_die_entscheidung(self, db, tmp_path):
        self._quelle_mit_keeper(tmp_path)
        _uebernimm(db, tmp_path)
        _ergebnis(tmp_path, 'a', '2026-06', {'D01': {'antwort': ''}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        zahlen = _uebernimm(db, tmp_path)
        assert zahlen['entwertet'] == 1

    def test_unveraenderte_quelle_entwertet_nichts(self, db, tmp_path):
        self._quelle_mit_keeper(tmp_path)
        _uebernimm(db, tmp_path)
        zahlen = _uebernimm(db, tmp_path)
        assert zahlen['entwertet'] == 0
        assert len(_entscheidungen(db)) == 1


class TestGrabstein:
    def test_menschliche_entscheidung_wird_nicht_ueberschrieben(self, db, tmp_path):
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _uebernimm(db, tmp_path)
        fall_id = next(iter(_faelle(db)))

        # Mensch entscheidet um und markiert den Fall.
        db.execute("""UPDATE beleg_pruefung_entscheidung
                      SET ergebnis='alle_behalten', behalten_id=NULL, entfernen_ids_json='[]',
                          herkunft='fynestra' WHERE fall_id=?""", (fall_id,))
        db.execute('UPDATE beleg_pruefung_fall SET von_mensch=1 WHERE id=?', (fall_id,))
        db.commit()

        zahlen = _uebernimm(db, tmp_path)
        assert zahlen['handarbeit_geschont'] == 1
        assert _entscheidungen(db)[fall_id]['ergebnis'] == 'alle_behalten'

    def test_zurueckgenommene_entscheidung_wird_nicht_wiederbelebt(self, db, tmp_path):
        """Nach der Rücknahme ist die Zeile weg - nur der Grabstein schützt noch."""
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _uebernimm(db, tmp_path)
        fall_id = next(iter(_faelle(db)))

        db.execute('DELETE FROM beleg_pruefung_entscheidung WHERE fall_id=?', (fall_id,))
        db.execute("UPDATE beleg_pruefung_fall SET von_mensch=1, status='offen' WHERE id=?", (fall_id,))
        db.commit()

        _uebernimm(db, tmp_path)
        assert _entscheidungen(db) == {}


class TestLoeschsperreGebucht:
    """Der Importer schreibt direkt per SQL - die Sperre muss auch dort greifen.

    Auch beim direkten Import muss der Hinweis 'gebucht - nicht löschbar' gelten.
    """

    def _zusatzgruppe(self, tmp_path, ids, hinweis):
        (tmp_path / 'Zusatzgruppen_2026-06.json').write_text(
            json.dumps([{'id': 'Z1', 'beleg_ids': ids, 'hinweis': hinweis}], ensure_ascii=False),
            encoding='utf-8')

    def test_loeschentscheidung_wird_nicht_uebernommen(self, db, tmp_path):
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        self._zusatzgruppe(tmp_path, [GUID_A, GUID_B], 'gebucht - nicht löschbar, Partner prüfen')
        zahlen = _uebernimm(db, tmp_path)

        assert zahlen['gesperrt_gebucht'] == 1
        assert _entscheidungen(db) == {}, 'kein Loeschauftrag im Bestand'
        fall = next(iter(_faelle(db).values()))
        assert fall['status'] == 'offen', 'der Fall muss sichtbar bleiben, nicht verschwinden'

    def test_behalten_bleibt_unberuehrt(self, db, tmp_path):
        """Die Sperre trifft nur zerstoerende Ausgaenge."""
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Alle behalten (keine Dublette)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        self._zusatzgruppe(tmp_path, [GUID_A, GUID_B], 'gebucht - nicht löschbar, Partner prüfen')
        zahlen = _uebernimm(db, tmp_path)

        assert zahlen['gesperrt_gebucht'] == 0
        assert _entscheidungen(db) != {}

    def test_bestandsfall_wird_beim_erneuten_lauf_entwertet(self, db, tmp_path):
        """Der Weg, auf dem f6305b73 entstand: erst ohne Hinweis übernommen, dann
        meldet ein späterer Lauf die Sperre - die Löschentscheidung muss weg."""
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _uebernimm(db, tmp_path)
        assert next(iter(_entscheidungen(db).values()))['ergebnis'] == 'entfernen'

        self._zusatzgruppe(tmp_path, [GUID_A, GUID_B], 'gebucht - nicht löschbar, Partner prüfen')
        zahlen = _uebernimm(db, tmp_path)

        assert zahlen['gesperrt_gebucht'] == 1
        assert _entscheidungen(db) == {}, 'die alte Import-Entscheidung muss entwertet sein'
        assert next(iter(_faelle(db).values()))['status'] == 'offen'

    def test_sperre_ueberlebt_lauf_ohne_zusatzgruppen_datei(self, db, tmp_path):
        """Die Sperre gibt nie frei - auch nicht, weil die optionale Datei fehlt."""
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        self._zusatzgruppe(tmp_path, [GUID_A, GUID_B], 'gebucht - nicht löschbar, Partner prüfen')
        _uebernimm(db, tmp_path)
        assert _entscheidungen(db) == {}

        (tmp_path / 'Zusatzgruppen_2026-06.json').unlink()
        zahlen = _uebernimm(db, tmp_path)

        assert zahlen['gesperrt_gebucht'] == 1
        assert _entscheidungen(db) == {}, 'ohne Zusatzgruppen-Datei darf die Sperre nicht fallen'
        fall_id, fall = next(iter(_faelle(db).items()))
        assert fall['status'] == 'offen'
        hinweis = db.execute('SELECT hinweis FROM beleg_pruefung_fall WHERE id=?', (fall_id,)).fetchone()[0]
        assert 'nicht löschbar' in hinweis, 'der gespeicherte Sperr-Hinweis bleibt stehen'

    def test_protokollwiderspruch_geht_der_sperre_vor(self, db, tmp_path):
        """Widersprechen sich die Quellen, ist 'konflikt' der stärkere Zustand -
        die Sperre darf ihn nicht in ein 'offen' ohne Konfliktgrund verwandeln."""
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Alle behalten (keine Dublette)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _uebernimm(db, tmp_path)
        assert next(iter(_entscheidungen(db).values()))['ergebnis'] == 'alle_behalten'

        (tmp_path / 'Prüfung_Ergebnis_a.json').unlink()
        _ergebnis(tmp_path, 'b', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        self._zusatzgruppe(tmp_path, [GUID_A, GUID_B], 'gebucht - nicht löschbar, Partner prüfen')
        zahlen = _uebernimm(db, tmp_path)

        assert zahlen['konflikt_aus_protokoll'] == 1
        assert zahlen['gesperrt_gebucht'] == 0
        fall = next(iter(_faelle(db).values()))
        assert fall['status'] == 'konflikt'
        assert fall['grund'] == 'quellen'
        assert _entscheidungen(db) == {}

    def test_sperre_auf_handentschiedenem_fall_wird_gemeldet_nicht_ueberschrieben(self, db, tmp_path):
        """Handarbeit überschreibt der Lauf nie - aber er meldet, dass die Sperre
        einen von Hand entschiedenen Fall trifft."""
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _uebernimm(db, tmp_path)
        fall_id = next(iter(_faelle(db)))
        db.execute("UPDATE beleg_pruefung_entscheidung SET herkunft='fynestra' WHERE fall_id=?", (fall_id,))
        db.execute('UPDATE beleg_pruefung_fall SET von_mensch=1 WHERE id=?', (fall_id,))
        db.commit()

        self._zusatzgruppe(tmp_path, [GUID_A, GUID_B], 'gebucht - nicht löschbar, Partner prüfen')
        zahlen = _uebernimm(db, tmp_path)

        assert zahlen['gesperrt_handarbeit'] == 1
        assert zahlen['handarbeit_geschont'] == 1
        assert _entscheidungen(db)[fall_id]['ergebnis'] == 'entfernen', 'menschliche Entscheidung bleibt'
        assert _faelle(db)[fall_id]['status'] == 'entschieden'

    def test_handarbeitswarnung_misst_die_gespeicherte_entscheidung(self, db, tmp_path):
        """Gewarnt wird nur, wenn die VON HAND gespeicherte Entscheidung zerstörend
        ist - nicht, weil der Quellstand es wäre (und umgekehrt)."""
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        _uebernimm(db, tmp_path)
        fall_id = next(iter(_faelle(db)))
        # Mensch hat sich für 'alle behalten' entschieden - Quelle sagt weiter löschen.
        db.execute("""UPDATE beleg_pruefung_entscheidung
                      SET ergebnis='alle_behalten', behalten_id=NULL, entfernen_ids_json='[]',
                          herkunft='fynestra' WHERE fall_id=?""", (fall_id,))
        db.execute('UPDATE beleg_pruefung_fall SET von_mensch=1 WHERE id=?', (fall_id,))
        db.commit()
        self._zusatzgruppe(tmp_path, [GUID_A, GUID_B], 'gebucht - nicht löschbar, Partner prüfen')
        zahlen = _uebernimm(db, tmp_path)
        assert zahlen['gesperrt_handarbeit'] == 0, 'sichere Handentscheidung braucht keine Warnung'

        # Umgekehrt: Mensch hat löschen gespeichert, Quelle empfiehlt inzwischen behalten.
        db.execute("""UPDATE beleg_pruefung_entscheidung
                      SET ergebnis='entfernen', behalten_id=?, entfernen_ids_json=?
                      WHERE fall_id=?""", (GUID_B, json.dumps([GUID_A]), fall_id))
        db.commit()
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Alle behalten (keine Dublette)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        zahlen = _uebernimm(db, tmp_path)
        assert zahlen['gesperrt_handarbeit'] == 1, 'zerstörende Handentscheidung trotz Sperre wird gemeldet'
        assert _entscheidungen(db)[fall_id]['ergebnis'] == 'entfernen'

    def test_neuer_hinweis_bleibt_neben_der_sperre_erhalten(self, db, tmp_path):
        """Die Sperre gibt nie frei, aber ein neuer Hinweis der Quelle darf nicht
        verloren gehen - und wiederholte Läufe blähen den Text nicht auf."""
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        self._zusatzgruppe(tmp_path, [GUID_A, GUID_B], 'gebucht - nicht löschbar, Partner prüfen')
        _uebernimm(db, tmp_path)
        fall_id = next(iter(_faelle(db)))

        self._zusatzgruppe(tmp_path, [GUID_A, GUID_B], 'an Bankbewegung zugeordnet - Umsatz zuerst umhängen')
        for _ in range(2):
            zahlen = _uebernimm(db, tmp_path)
            hinweis = db.execute('SELECT hinweis FROM beleg_pruefung_fall WHERE id=?', (fall_id,)).fetchone()[0]
            assert hinweis == ('an Bankbewegung zugeordnet - Umsatz zuerst umhängen'
                               ' | gebucht - nicht löschbar, Partner prüfen')
            assert zahlen['gesperrt_gebucht'] == 1
            assert _entscheidungen(db) == {}

    def test_trockenlauf_meldet_die_sperre_und_schreibt_nichts(self, db, tmp_path):
        _ergebnis(tmp_path, 'a', '2026-06',
                  {'D01': {'antwort': 'Dublette(n) löschen (Empfehlung)'}},
                  {'D01': [GUID_A]}, {'D01': GUID_B})
        self._zusatzgruppe(tmp_path, [GUID_A, GUID_B], 'gebucht - nicht löschbar, Partner prüfen')
        staende, dateien, hinweise = lade_quellen(tmp_path)
        zahlen = schreibe(db, fasse_faelle_zusammen(staende), set(), hinweise, True, dateien)

        assert zahlen['gesperrt_gebucht'] == 1
        assert zahlen['entschieden'] == 0
        assert _faelle(db) == {}
        assert _entscheidungen(db) == {}
