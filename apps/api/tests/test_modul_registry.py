"""Stabilitäts-Gates der Modul-Registry (PRD docs/module/PRD.md, Abschnitt 5).

Deckt die Backend-Seite der Gates ab. Die Frontend-Seite (Fehlerisolation beim
Rendern) liegt in `apps/web/src/app/modules/*.test.ts`.

Der TestClient wird bewusst OHNE `with`-Block benutzt: nur der Kontextmanager
fährt den lifespan hoch, und der ruft `init_db()` gegen die echte Datenbank.
Diese Tests brauchen keine Datenbank, also bleibt sie aussen vor.

⛔ Das Weglassen des lifespan genügt dafür NICHT. Die Gates rufen jeden in
`api_praefixe` genannten Pfad wirklich auf; trifft einer davon einen Handler mit
`Depends(get_v2_db)`, öffnet dieser die konfigurierte Datenbank - bei `APP_ENV=live`
also die echte. Der Test bliebe grün und läse dabei Echtdaten. Die Fixture hängt
deshalb eine leere Wegwerf-Datenbank ein: die Gates prüfen die Sperre, nicht die
Antwort dahinter (Codex-Review 26.08.2026, P1).
"""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import modules as mod
from app.core.database import get_v2_db
from app.core.modules import MODUL_KATALOG
from app.main import app


@pytest.fixture(autouse=True)
def _isolierter_zustand(monkeypatch: pytest.MonkeyPatch, tmp_path):
    """Kein Test darf die echte Instanz-Zustandsdatei anfassen.

    Zusätzlich wird der Sperr-Cache geleert: er ist Modul-global und würde
    sonst zwischen Tests durchschlagen.
    """
    ziel = tmp_path / 'module-state.json'
    monkeypatch.setattr(mod, 'zustand_datei', lambda: ziel)
    mod._cache_verwerfen()
    yield
    mod._cache_verwerfen()


@pytest.fixture
def client(tmp_path):
    """TestClient ohne jeden Zugriff auf die konfigurierte Datenbank.

    Siehe Modul-Docstring: ein Gate-Aufruf darf niemals in der echten Datenbank landen.
    Die Wegwerf-Datei ist leer - die Gates interessiert der Sperrstatus, nicht der Inhalt.
    """
    import aiosqlite

    async def _wegwerf_db():
        db = await aiosqlite.connect(str(tmp_path / 'gate.db'))
        db.row_factory = aiosqlite.Row
        try:
            yield db
        finally:
            await db.close()

    app.dependency_overrides[get_v2_db] = _wegwerf_db
    try:
        # ⛔ `raise_server_exceptions=False` gehört zur selben Zusage: die Wegwerf-Datenbank
        # ist leer, ein Handler dahinter scheitert also an fehlenden Tabellen. Diese Gates
        # prüfen die SPERRE, nicht ob die Route inhaltlich antwortet - ein 500 hinter einer
        # nicht gesperrten Route ist für sie dasselbe Signal wie ein 200. Ohne das Flag
        # bräche die Exception durch und der Gate-Test scheiterte an etwas, das er gar nicht
        # prüft.
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.pop(get_v2_db, None)


def _abschaltbare() -> list[mod.ModulEintrag]:
    return [e for e in mod.MODUL_KATALOG if not e.kern]


def _mit_api() -> list[mod.ModulEintrag]:
    return [e for e in mod.MODUL_KATALOG if not e.kern and e.api_praefixe]


# --- Gate 1: Anwendung läuft ohne aktive Module -----------------------------

def test_alle_abschaltbaren_module_aus_kern_antwortet_weiter(client):
    for eintrag in _abschaltbare():
        mod.setze_aktiv(eintrag.id, False)

    assert client.get('/health').status_code == 200
    assert client.get('/api/modules').status_code == 200


def test_alle_module_aus_sperrt_jede_zugeordnete_route(client):
    for eintrag in _abschaltbare():
        mod.setze_aktiv(eintrag.id, False)

    for eintrag in _mit_api():
        for praefix in eintrag.api_praefixe:
            antwort = client.get(f'/api{praefix}')
            assert antwort.status_code == 404, f'{eintrag.id} {praefix} nicht gesperrt'
            assert antwort.json()['detail'] == 'Modul ist in dieser Instanz abgeschaltet'


# --- Gate 2: jedes Modul einzeln --------------------------------------------

def test_jedes_modul_einzeln_aktiv_sperrt_nur_die_anderen(client):
    for aktives in _mit_api():
        for eintrag in _abschaltbare():
            mod.setze_aktiv(eintrag.id, eintrag.id == aktives.id)

        # Das aktive Modul ist erreichbar (kein Sperr-404).
        for praefix in aktives.api_praefixe:
            assert client.get(f'/api{praefix}').status_code != 404 or \
                client.get(f'/api{praefix}').json().get('detail') != 'Modul ist in dieser Instanz abgeschaltet'

        # Ein beliebiges anderes Modul mit API ist gesperrt.
        andere = [e for e in _mit_api() if e.id != aktives.id]
        if andere:
            praefix = andere[0].api_praefixe[0]
            assert client.get(f'/api{praefix}').status_code == 404


# --- Gate 3: alle Module gleichzeitig ---------------------------------------

def test_alle_module_an_sperrt_nichts(client):
    for eintrag in _abschaltbare():
        mod.setze_aktiv(eintrag.id, True)

    assert mod.inaktive_praefixe() == ()
    for eintrag in _mit_api():
        for praefix in eintrag.api_praefixe:
            antwort = client.get(f'/api{praefix}')
            if antwort.status_code == 404:
                assert antwort.json().get('detail') != 'Modul ist in dieser Instanz abgeschaltet'


# --- Gate 4: Fehlerisolation ------------------------------------------------
# Die Fehlerisolation liegt vollstaendig in der Oberflaeche (ModulFehlerGrenze).
# Das Backend schaltet NICHTS automatisch ab - ein voruebergehender Renderfehler
# darf kein funktionierendes Modul dauerhaft entfernen (Vorfall 13.08.2026).

# --- Gate 5: spurloses Abschalten -------------------------------------------

def test_abschalten_sperrt_nur_das_eigene_modul(client):
    mod.setze_aktiv('breakeven', False)

    assert client.get('/api/breakeven').status_code == 404
    # Ein fremdes Modul bleibt unberührt.
    assert '/classification' not in mod.inaktive_praefixe()


def test_sperre_achtet_auf_die_segmentgrenze(client):
    """Die Sperre greift nur auf Segmentgrenze.

    Ohne diese Prüfung würde ein kurzer Pfad jeden laengeren mitsperren, der
    zufaellig mit demselben Text beginnt - und damit fremde, aktive Module.
    """
    mod.setze_aktiv('breakeven', False)
    gesperrt = mod.inaktive_praefixe()

    assert '/breakeven' in gesperrt
    # Ein Pfad, der nur zufällig mit demselben Text beginnt, bleibt frei.
    assert client.get('/api/breakeven-irgendwas').json().get('detail') != \
        'Modul ist in dieser Instanz abgeschaltet'


def test_modul_ohne_api_zuordnung_sperrt_keine_route(client):
    """Module ohne belegte Backend-Zuordnung schalten nur die Oberfläche ab.

    Das muss ehrlich so bleiben - eine geratene Zuordnung würde fremde Routen
    mitsperren. Die API weist das über `sperrt_api` aus.
    """
    mod.setze_aktiv('calculator', False)

    assert mod.inaktive_praefixe() == ()
    eintrag = next(m for m in client.get('/api/modules').json() if m['id'] == 'calculator')
    assert eintrag['sperrt_api'] is False
    assert eintrag['aktiv'] is False


# --- Gate 7: Datenerhalt ----------------------------------------------------

def test_aus_und_wieder_ein_stellt_den_ausgangszustand_her():
    vorher = {mid: z.aktiv for mid, z in mod.lade_zustand().items()}

    mod.setze_aktiv('documents', False)
    mod.setze_aktiv('documents', True)

    assert {mid: z.aktiv for mid, z in mod.lade_zustand().items()} == vorher


# --- Robustheit der Zustandsdatei -------------------------------------------

def test_kaputte_zustandsdatei_laesst_alles_an():
    """Fail-open: ein Dateifehler darf nicht die ganze Anwendung entkernen."""
    mod.zustand_datei().parent.mkdir(parents=True, exist_ok=True)
    mod.zustand_datei().write_text('{kaputt, kein valides json', encoding='utf-8')

    zustand = mod.lade_zustand()
    assert all(z.aktiv for z in zustand.values())


def test_fehlende_zustandsdatei_laesst_alles_an():
    assert not mod.zustand_datei().exists()
    assert all(z.aktiv for z in mod.lade_zustand().values())


def test_unbekannte_modul_id_in_der_datei_wird_ignoriert():
    """Der Katalog ist die Wahrheit, nicht die Datei."""
    mod.zustand_datei().parent.mkdir(parents=True, exist_ok=True)
    mod.zustand_datei().write_text(
        json.dumps({'version': 1, 'module': {'gibt-es-nicht': {'aktiv': False}}}),
        encoding='utf-8',
    )

    zustand = mod.lade_zustand()
    assert 'gibt-es-nicht' not in zustand
    assert all(z.aktiv for z in zustand.values())


def test_kern_bleibt_auch_bei_manipulierter_datei_aktiv():
    """Direkter Dateizugriff darf die Aussperr-Sicherung nicht aushebeln."""
    mod.zustand_datei().parent.mkdir(parents=True, exist_ok=True)
    mod.zustand_datei().write_text(
        json.dumps({'version': 1, 'module': {'kern': {'aktiv': False}}}),
        encoding='utf-8',
    )

    assert mod.lade_zustand()['kern'].aktiv is True


# --- API-Verhalten ----------------------------------------------------------

def test_kern_modul_laesst_sich_nicht_abschalten(client):
    antwort = client.patch('/api/modules/kern', json={'aktiv': False})

    assert antwort.status_code == 409
    assert mod.lade_zustand()['kern'].aktiv is True


def test_unbekanntes_modul_gibt_404(client):
    assert client.patch('/api/modules/gibt-es-nicht', json={'aktiv': False}).status_code == 404


def test_patch_liefert_die_vollstaendige_liste(client):
    antwort = client.patch('/api/modules/documents', json={'aktiv': False})

    assert antwort.status_code == 200
    liste = antwort.json()
    assert len(liste) == len(mod.MODUL_KATALOG)
    assert next(m for m in liste if m['id'] == 'documents')['aktiv'] is False


def test_katalog_ids_existieren_in_der_frontend_registry():
    """Backend-Katalog und Frontend-Registry dürfen nicht auseinanderlaufen.

    Beide Listen beschreiben dieselben Module. Wird im Frontend eine id
    umbenannt, würde der Backend-Eintrag zur Leiche: das Modul ließe sich
    schalten, ohne dass die Oberfläche darauf reagiert. Dieser Test liest die
    Registry als Text - unorthodox, aber die einzige Möglichkeit, die Drift
    ohne laufendes Frontend zu bemerken.
    """
    registry = (
        Path(__file__).resolve().parents[2] / 'web' / 'src' / 'app' / 'modules' / 'registry.ts'
    )
    if not registry.is_file():
        pytest.skip('Frontend-Registry nicht gefunden')

    text = registry.read_text(encoding='utf-8')
    # Nur Modul-Einträge zählen, erkennbar am begleitenden `route:`. Ein
    # bloßes `id:` würde auch die Tab-ids aus dem `tabs`-Array einsammeln
    # (bankzuordnung, export, ...) - der Test wäre dann unscharf und könnte
    # eine echte Umbenennung durchgehen lassen.
    ids = set(re.findall(r"\bid:\s*'([^']+)'[^}]*?\broute:", text))

    fehlend = [
        e.id for e in MODUL_KATALOG
        if not e.kern and e.id not in ids
    ]
    assert not fehlend, f'Katalog-ids ohne Eintrag in registry.ts: {fehlend}'


def test_beschaedigte_struktur_liefert_kein_500(client):
    """`{"module": "x"}` ist gültiges JSON, aber kein Mapping.

    Ohne Typprüfung würde `.items()` einen AttributeError werfen - und weil
    die Sperr-Middleware bei JEDEM /api-Request lädt, antwortete die gesamte
    API mit 500 statt fail-open zu bleiben.
    """
    for kaputt in ('"x"', '[{}]', '42', 'null'):
        mod.zustand_datei().parent.mkdir(parents=True, exist_ok=True)
        mod.zustand_datei().write_text('{"version": 1, "module": %s}' % kaputt, encoding='utf-8')
        mod._cache_verwerfen()

        assert all(z.aktiv for z in mod.lade_zustand().values()), kaputt
        assert client.get('/api/modules').status_code == 200, kaputt


def test_kern_pfade_werden_nie_gesperrt():
    """Auch wenn der Kern-Eintrag manipuliert als inaktiv in der Datei steht."""
    mod.zustand_datei().parent.mkdir(parents=True, exist_ok=True)
    mod.zustand_datei().write_text(
        json.dumps({'version': 1, 'module': {'kern': {'aktiv': False}}}),
        encoding='utf-8',
    )
    mod._cache_verwerfen()

    gesperrt = mod.inaktive_praefixe()
    for pfad in ('/settings', '/modules', '/health', '/overview'):
        assert pfad not in gesperrt


def test_nur_belegte_zuordnungen_sperren_die_api():
    """Geteilt genutzte Router dürfen KEINEM Modul zugeschlagen sein.

    Erhebung 2026-08-13: /reports, /tax-report, /budget-*, /bookings,
    /receipts, /steuerpaket, /tax-package*, /tax-filing und /documents werden
    von mehreren Oberflächen gebraucht - teils vom nicht abschaltbaren
    Finanz-Cockpit. Würde eines davon einem Modul zugeordnet, risse das
    Abschalten fremde und zentrale Bereiche mit.
    """
    geteilt = {
        '/reports', '/tax-report', '/budget-items', '/budget-setting',
        '/bookings', '/receipts', '/steuerpaket', '/tax-package',
        '/tax-package-runs', '/tax-filing', '/documents', '/expenses',
    }
    for eintrag in MODUL_KATALOG:
        if eintrag.kern:
            continue
        ueberlappung = geteilt.intersection(eintrag.api_praefixe)
        assert not ueberlappung, (
            f'{eintrag.id} beansprucht geteilte Pfade: {sorted(ueberlappung)}'
        )


def test_frontend_module_sind_im_katalog_oder_bewusst_ausgenommen():
    """Gegenrichtung zum Paritaetstest: neue Frontend-Module nicht vergessen.

    Ein Modul, das nur in registry.ts steht, erscheint nicht unter /api/modules
    und gilt wegen des Frontend-Fallbacks dauerhaft als aktiv - es waere also
    stillschweigend nicht schaltbar. Die Ausnahmen sind bewusst gesetzt.
    """
    NIE_SCHALTBAR = {
        'dashboard',        # Startseite, ohne sie ist die App leer
        'finanz-cockpit',   # dieselbe Seite unter eigener Route
        'settings',         # sonst kaeme man nicht mehr an die Schalter
    }
    registry = (
        Path(__file__).resolve().parents[2] / 'web' / 'src' / 'app' / 'modules' / 'registry.ts'
    )
    if not registry.is_file():
        pytest.skip('Frontend-Registry nicht gefunden')

    text = registry.read_text(encoding='utf-8')
    ids = set(re.findall(r"\bid:\s*'([^']+)'[^}]*?\broute:", text))
    bekannt = {e.id for e in MODUL_KATALOG} | NIE_SCHALTBAR

    fehlend = sorted(ids - bekannt)
    assert not fehlend, f'Frontend-Module ohne Katalog-Eintrag (nicht schaltbar): {fehlend}'


def test_cache_folgt_dem_schalten_sofort():
    """Zwei Schaltvorgänge in derselben mtime-Auflösung dürfen nicht veralten."""
    mod.setze_aktiv('breakeven', False)
    assert '/breakeven' in mod.inaktive_praefixe()

    mod.setze_aktiv('breakeven', True)
    assert '/breakeven' not in mod.inaktive_praefixe()
