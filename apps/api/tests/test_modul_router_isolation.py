"""Gate 4, Backend-Hälfte (Task #31): ein defektes Modul darf die App nicht mitreissen.

Vor diesem Slice importierte main.py alle Router auf Modulebene. Warf einer beim
Import, startete der Prozess nicht - und damit war auch /api/modules unerreichbar,
also der Schalter, mit dem man das defekte Modul hätte abschalten können.
"""
import pytest

from app import main as app_main
from app.core import modules as modul_kern


@pytest.fixture(autouse=True)
def _stoerungen_zuruecksetzen():
    vorher = dict(modul_kern._gestoert)
    yield
    modul_kern._gestoert.clear()
    modul_kern._gestoert.update(vorher)


class TestDefekterModulRouter:
    def test_import_fehler_wirft_nicht(self, monkeypatch):
        monkeypatch.setattr(app_main, '_MODUL_ROUTER',
                            (('kaputt', 'app.api.routes.gibt_es_nicht'),))
        assert app_main._lade_modul_router() == []

    def test_import_fehler_wird_als_stoerung_gemeldet(self, monkeypatch):
        monkeypatch.setattr(app_main, '_MODUL_ROUTER',
                            (('kaputt', 'app.api.routes.gibt_es_nicht'),))
        app_main._lade_modul_router()
        assert 'kaputt' in modul_kern.gestoerte_module()

    def test_stoerung_schaltet_das_modul_nicht_ab(self, monkeypatch):
        """Die Automatik meldet, sie entscheidet nicht.

        Im August 2026 hat ein automatisches Abschalten zwei intakte Module
        stillgelegt, weil ein Hot-Reload-Artefakt wie ein Defekt aussah.
        """
        monkeypatch.setattr(app_main, '_MODUL_ROUTER',
                            (('belegpruefung', 'app.api.routes.gibt_es_nicht'),))
        app_main._lade_modul_router()
        assert modul_kern.lade_zustand()['belegpruefung'].aktiv is True

    def test_app_startet_trotz_defektem_modul(self, monkeypatch):
        """Der eigentliche Zweck: die Anwendung bleibt bedienbar."""
        monkeypatch.setattr(app_main, '_MODUL_ROUTER',
                            (('kaputt', 'app.api.routes.gibt_es_nicht'),))
        anwendung = app_main.create_app()
        pfade = {r.path for r in anwendung.routes}
        assert '/api/modules' in pfade

    def test_intaktes_modul_wird_registriert(self):
        anwendung = app_main.create_app()
        pfade = {r.path for r in anwendung.routes}
        assert '/api/belegpruefung/faelle' in pfade


class TestModulKatalog:
    def test_belegpruefung_sperrt_die_eigene_schnittstelle(self):
        """Neu gebaut, also modulrein - anders als die gewachsenen Bereiche."""
        eintrag = modul_kern._NACH_ID['belegpruefung']
        assert eintrag.api_praefixe == ('/belegpruefung',)
        assert not eintrag.kern

    def test_receipts_heisst_jetzt_belegerfassung(self):
        """Der Titel 'Belegprüfung' kollidierte mit dem neuen Modul."""
        assert modul_kern._NACH_ID['receipts'].titel == 'Belegerfassung'

    def test_kein_titel_kommt_doppelt_vor(self):
        titel = [m.titel for m in modul_kern.MODUL_KATALOG]
        assert len(titel) == len(set(titel))
