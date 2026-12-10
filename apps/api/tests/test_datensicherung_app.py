"""App-Sicherung ausschließlich mit synthetischen Daten und privaten Testordnern."""
import importlib.util
import io
import json
import os
import signal
import tarfile
from pathlib import Path
import sqlite3
import subprocess
import tempfile

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.services.datensicherung import ablauf, app_ablauf, archiv, krypto

PASSWORT = 'Synthetische Prüfung 123'


@pytest.fixture(autouse=True)
def isoliert(tmp_path, monkeypatch):
    daten = tmp_path / 'daten'
    (daten / 'dev').mkdir(parents=True)
    with sqlite3.connect(daten / 'dev/fynestra_v2.db') as db:
        db.executescript("CREATE TABLE beispiel (wert TEXT); INSERT INTO beispiel VALUES ('Übung');")
    (daten / 'beleg.txt').write_text('Gesichert', encoding='utf-8')
    temp = tmp_path / 'temp'
    temp.mkdir()
    monkeypatch.setattr(settings, 'fynestra_data_dir', daten)
    monkeypatch.setattr(settings, 'app_env', 'dev')
    monkeypatch.setattr(settings, 'fynestra_backup_work_dir', temp)
    monkeypatch.setattr(settings, 'fynestra_backup_upload_max_mb', 4096)
    monkeypatch.setattr(tempfile, 'tempdir', str(temp))
    monkeypatch.setattr(krypto, 'KDF_PARAMETER', {'log2N': 14, 'r': 8, 'p': 1})
    original = subprocess.run

    def geschützt(argv, *args, **kwargs):
        assert Path(argv[0]).name != 'security'
        assert not Path(argv[0]).name.startswith('mega-')
        return original(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, 'run', geschützt)
    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGHUP)}
    yield daten
    for sig, handler in handlers.items():
        signal.signal(sig, handler)


def container(inhalt='Prüfung'.encode(), **kwargs):
    ziel = io.BytesIO()
    krypto.verschluesseln(io.BytesIO(inhalt), ziel, passwort=PASSWORT, **kwargs)
    return ziel.getvalue()


@pytest.mark.parametrize('inhalt', [b'', b'1234567', b'x' * 123])
def test_passwort_rundlauf(inhalt):
    verschlüsselt = container(inhalt, blockgroesse=7)
    assert krypto.container_art(verschlüsselt) == 'passwort'
    assert verschlüsselt[8] == 2
    klar = io.BytesIO()
    krypto.entschluesseln(io.BytesIO(verschlüsselt), klar, passwort=PASSWORT)
    assert klar.getvalue() == inhalt


def test_falsches_passwort_vor_klartext():
    ziel = io.BytesIO()
    with pytest.raises(krypto.EntschluesselungsFehler, match='falsches Passwort'):
        krypto.entschluesseln(io.BytesIO(container()), ziel, passwort='Falsches Passwort')
    assert ziel.getvalue() == b''


@pytest.mark.parametrize('offset,wert', [(21, 2), (22, 13), (22, 21), (23, 0), (23, 17), (24, 0), (24, 5)])
def test_kdf_grenzen_vor_ableitung(offset, wert, monkeypatch):
    daten = bytearray(container())
    daten[offset] = wert
    monkeypatch.setattr(krypto, 'Scrypt', lambda **kw: pytest.fail('Ungültige Parameter dürfen keine KDF starten.'))
    with pytest.raises(krypto.EntschluesselungsFehler):
        krypto.entschluesseln(io.BytesIO(daten), io.BytesIO(), passwort=PASSWORT)


def test_v1_weiter_lesbar_und_auswahl_eindeutig():
    key = bytes(range(32))
    ziel = io.BytesIO()
    krypto.verschluesseln(io.BytesIO(b'alt'), ziel, key)
    assert krypto.container_art(ziel.getvalue()) == 'schluessel'
    klar = io.BytesIO()
    krypto.entschluesseln(io.BytesIO(ziel.getvalue()), klar, key)
    assert klar.getvalue() == b'alt'
    with pytest.raises(ValueError):
        krypto.verschluesseln(io.BytesIO(), io.BytesIO(), key, passwort=PASSWORT)
    with pytest.raises(krypto.PasswortFehler, match='12 Zeichen'):
        krypto.verschluesseln(io.BytesIO(), io.BytesIO(), passwort='kurz')


def test_reservierte_eintraege_fehlen_auch_in_uebersprungen(isoliert, tmp_path):
    for name in ('.wiederherstellung', '.vor-wiederherstellung-alt'):
        (isoliert / name).mkdir()
        (isoliert / name / 'geheim').write_text('Nicht archivieren')
    (isoliert / '.vor-wiederherstellung-link').symlink_to(tmp_path)
    tar, manifest, _ = archiv.erstelle_archiv(isoliert, 'dev/fynestra_v2.db', tmp_path / 'archiv', 'dev')
    assert '.wiederherstellung' not in json.dumps(manifest)
    assert '.vor-wiederherstellung-' not in json.dumps(manifest)
    archiv.entpacken(tar, tmp_path / 'probe')
    assert set(p.name for p in (tmp_path / 'probe/daten').iterdir()) == {'dev', 'beleg.txt'}


def geprueft():
    pfad, name = app_ablauf.exportieren(PASSWORT)
    try:
        bericht = app_ablauf.einspielen_pruefen(pfad, PASSWORT)
    finally:
        app_ablauf.export_aufraeumen(pfad.parent)
    return bericht


def test_export_einspielen_kennzahlen(isoliert):
    bericht = geprueft()
    assert bericht['ok'] and bericht['umgebung_passt']
    assert bericht['anzahl_dateien'] == 2
    assert bericht['anzahl_tabellen'] == bericht['zeilen_hauptdatenbank'] == 1
    assert bericht['tabellen'] == {'beispiel': 1}
    assert bericht['erstellt_am'] and bericht['app_env'] == 'dev'
    assert 'schema_version' in bericht and 'app_commit' in bericht
    assert not (isoliert / '.wiederherstellung/eingang.fbk').exists()
    assert app_ablauf.status()['zustand'] == 'geprueft'
    assert (isoliert / '.wiederherstellung').stat().st_mode & 0o777 == 0o700


def test_vormerken_verlangt_ok_und_unveraendertes_manifest(isoliert):
    with pytest.raises(ValueError):
        app_ablauf.vormerken()
    geprueft()
    ort = isoliert / '.wiederherstellung/pruefort'
    bericht = json.loads((ort / 'PRUEFBERICHT.json').read_text())
    (ort / 'PRUEFBERICHT.json').write_text(json.dumps({**bericht, 'ok': False}))
    with pytest.raises(ValueError, match='erfolgreicher'):
        app_ablauf.vormerken()
    (ort / 'PRUEFBERICHT.json').write_text(json.dumps(bericht))
    with (ort / 'MANIFEST.json').open('a') as datei:
        datei.write(' ')
    with pytest.raises(ValueError, match='verändert'):
        app_ablauf.vormerken()


def test_fremde_umgebung_nur_mit_erlaubnis(isoliert, monkeypatch):
    pfad, _ = app_ablauf.exportieren(PASSWORT)
    monkeypatch.setattr(settings, 'app_env', 'demo')
    bericht = app_ablauf.einspielen_pruefen(pfad, PASSWORT)
    app_ablauf.export_aufraeumen(pfad.parent)
    assert bericht['ok'] and not bericht['umgebung_passt']
    with pytest.raises(ValueError, match='Umgebung'):
        app_ablauf.vormerken()
    assert app_ablauf.vormerken(True)['zustand'] == 'vorgemerkt'


def test_start_ersetzt_innerhalb_des_datenordners(isoliert, monkeypatch):
    geprueft()
    (isoliert / 'beleg.txt').write_text('Alter Stand')
    (isoliert / 'nur-alt.txt').write_text('Alt')
    inode = isoliert.stat().st_ino
    app_ablauf.vormerken()
    assert (isoliert / 'beleg.txt').read_text() == 'Alter Stand'
    monkeypatch.setattr(os.path, 'ismount', lambda _: True)
    assert app_ablauf.vorgemerkte_ausfuehren(isoliert)['ok']
    assert isoliert.stat().st_ino == inode
    assert (isoliert / 'beleg.txt').read_text() == 'Gesichert'
    assert not (isoliert / 'nur-alt.txt').exists()
    alt, = isoliert.glob('.vor-wiederherstellung-*')
    assert (alt / 'beleg.txt').read_text() == 'Alter Stand'
    assert (alt / 'nur-alt.txt').exists()
    assert json.loads((alt / 'WIEDERHERSTELLUNG.json').read_text())['ergebnis'] == 'ok'
    assert not (isoliert / '.wiederherstellung').exists()
    assert app_ablauf.status()['fruehere_staende'][0]['name'] == alt.name


@pytest.mark.parametrize('typ', [OSError, KeyboardInterrupt, SystemExit])
@pytest.mark.parametrize('stelle', [1, 2, 4])
def test_verschiebefehler_rollt_vollstaendig_zurueck(isoliert, monkeypatch, typ, stelle):
    geprueft()
    (isoliert / 'beleg.txt').write_text('Alt')
    app_ablauf.vormerken()
    vorher = {p.relative_to(isoliert): p.read_bytes() for p in isoliert.rglob('*')
              if p.is_file() and '.wiederherstellung' not in p.parts}
    rename, anzahl = os.rename, 0

    def fehler(von, nach):
        nonlocal anzahl
        anzahl += 1
        if anzahl == stelle:
            raise typ('Synthetischer Fehler')
        rename(von, nach)

    monkeypatch.setattr(os, 'rename', fehler)
    if typ is OSError:
        assert not app_ablauf.vorgemerkte_ausfuehren(isoliert)['ok']
    else:
        with pytest.raises(typ):
            app_ablauf.vorgemerkte_ausfuehren(isoliert)
    assert all((isoliert / p).read_bytes() == inhalt for p, inhalt in vorher.items())
    assert not list(isoliert.glob('.vor-wiederherstellung-*'))
    assert (isoliert / '.wiederherstellung/FEHLGESCHLAGEN.json').exists()
    assert not (isoliert / '.wiederherstellung/VORGEMERKT.json').exists()
    assert app_ablauf.status()['zustand'] == 'fehlgeschlagen'
    app_ablauf.verwerfen()
    assert app_ablauf.status()['zustand'] == 'keiner'


@pytest.mark.parametrize('ziel', ['daten/beleg.txt', 'MANIFEST.json'])
def test_manipulation_nach_vormerkung_verhindert_ersatz(isoliert, ziel):
    geprueft()
    app_ablauf.vormerken()
    (isoliert / '.wiederherstellung/pruefort' / ziel).write_text('Manipulation')
    (isoliert / 'beleg.txt').write_text('Alt')
    assert not app_ablauf.vorgemerkte_ausfuehren(isoliert)['ok']
    assert (isoliert / 'beleg.txt').read_text() == 'Alt'
    assert not list(isoliert.glob('.vor-wiederherstellung-*'))


def test_ohne_vormerkung_und_upload_nach_vormerkung(isoliert):
    assert app_ablauf.vorgemerkte_ausfuehren(isoliert) is None
    geprueft()
    assert app_ablauf.vorgemerkte_ausfuehren(isoliert) is None
    app_ablauf.vormerken()
    with pytest.raises(ValueError, match='zuerst verwerfen'):
        app_ablauf.upload_vorbereiten()
    assert app_ablauf.status()['zustand'] == 'vorgemerkt'


@pytest.fixture
def client():
    from app.main import create_app
    # Kein Kontextmanager: lifespan und echte Datenbankinitialisierung laufen nicht.
    return TestClient(create_app())


def test_api_export_upload_status_und_verwerfen(client):
    antwort = client.post('/api/datensicherung/export', json={'passwort': PASSWORT})
    assert antwort.status_code == 200
    assert antwort.headers['content-disposition'].startswith('attachment; filename="fynestra-sicherung_dev_')
    assert antwort.headers['content-type'] == 'application/octet-stream'
    assert not list(settings.fynestra_backup_work_dir.iterdir())
    assert client.get('/api/datensicherung/status').json()['zustand'] == 'keiner'
    falsch = client.post('/api/datensicherung/einspielen', files={'datei': ('test.fbk', antwort.content)},
                         data={'passwort': 'Falsches Passwort'})
    assert falsch.status_code == 422 and 'falsches Passwort' in falsch.text
    geprüft = client.post('/api/datensicherung/einspielen', files={'datei': ('test.fbk', antwort.content)},
                          data={'passwort': PASSWORT})
    assert geprüft.status_code == 200 and geprüft.json()['ok']
    assert client.get('/api/datensicherung/status').json()['zustand'] == 'geprueft'
    assert client.post('/api/datensicherung/vormerken', json={}).status_code == 422
    assert client.post('/api/datensicherung/vormerken', json={'bestaetigen': True}).status_code == 200
    assert client.get('/api/datensicherung/status').json()['zustand'] == 'vorgemerkt'
    assert client.post('/api/datensicherung/verwerfen', json={}).json()['zustand'] == 'keiner'
    assert client.post('/api/datensicherung/export', json={'passwort': 'kurz'}).status_code == 422


@pytest.mark.parametrize('route', ['export', 'einspielen', 'vormerken', 'verwerfen', 'status'])
def test_api_origin_auf_jeder_route(client, route):
    methode = client.get if route == 'status' else client.post
    assert methode('/api/datensicherung/' + route, headers={'Origin': 'https://fremd.invalid'}).status_code == 403


def test_api_formular_und_sperre(client):
    from app.api.routes.datensicherung import sperre
    assert client.post('/api/datensicherung/vormerken', data={'bestaetigen': 'true'}).status_code == 415
    assert client.post('/api/datensicherung/verwerfen', content='{}', headers={'Content-Type': 'text/plain'}).status_code == 415
    with sperre:
        assert client.get('/api/datensicherung/status').status_code == 409
        assert client.post('/api/datensicherung/export', json={'passwort': PASSWORT}).status_code == 409
    assert client.get('/api/datensicherung/status').status_code == 200


def test_api_uploadgrenze(client, monkeypatch):
    monkeypatch.setattr(settings, 'fynestra_backup_upload_max_mb', 1)
    for groesse in (1024 * 1024 + 1, 3 * 1024 * 1024):
        antwort = client.post('/api/datensicherung/einspielen',
                              files={'datei': ('test.fbk', b'x' * groesse)}, data={'passwort': PASSWORT})
        assert antwort.status_code == 413
    assert not (settings.data_dir / '.wiederherstellung/eingang.fbk').exists()


def test_cli_passwort_ohne_ablage(tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location('backup_passwort', Path(__file__).parents[1] / 'scripts/datensicherung.py')
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    monkeypatch.setenv('FYNESTRA_BACKUP_PASSWORD', PASSWORT)
    monkeypatch.setattr(cli, 'ablage_aus_einstellung', lambda _: pytest.fail('Passwortmodus braucht keine Ablage.'))
    assert cli.main(['sichern', '--mit-passwort', '--nur-lokal', str(tmp_path / 'export')]) == 0
    pfad, = (tmp_path / 'export').glob('*.fbk')
    assert cli.main(['pruefen', '--datei', str(pfad), '--pruefort', str(tmp_path / 'probe')]) == 0
    assert PASSWORT not in capsys.readouterr().out


def test_fehler_beim_aufraeumen_rollt_zurueck(isoliert, monkeypatch):
    geprueft()
    app_ablauf.vormerken()
    (isoliert / 'beleg.txt').write_text('Alt')
    original = app_ablauf.shutil.rmtree

    def fehler(pfad, *args, **kwargs):
        if Path(pfad) == isoliert / '.wiederherstellung':
            (Path(pfad) / 'pruefort/MANIFEST.json').unlink()
            raise OSError('Aufräumen fehlgeschlagen')
        return original(pfad, *args, **kwargs)

    monkeypatch.setattr(app_ablauf.shutil, 'rmtree', fehler)
    assert not app_ablauf.vorgemerkte_ausfuehren(isoliert)['ok']
    assert (isoliert / 'beleg.txt').read_text() == 'Alt'
    assert not list(isoliert.glob('.vor-wiederherstellung-*'))
    assert app_ablauf.status()['zustand'] == 'fehlgeschlagen'


def test_symlink_arbeitsbereich_wird_nie_verworfen(isoliert, tmp_path):
    fremd = tmp_path / 'fremd'
    fremd.mkdir()
    (fremd / 'erhalten').write_text('Alt')
    (isoliert / '.wiederherstellung').symlink_to(fremd, target_is_directory=True)
    with pytest.raises(ValueError, match='Symlink'):
        app_ablauf.verwerfen()
    with pytest.raises(ValueError, match='Symlink'):
        app_ablauf.upload_vorbereiten()
    assert (fremd / 'erhalten').read_text() == 'Alt'


@pytest.mark.parametrize('angriff', ['hash', 'reserviert'])
def test_api_pruefabweichungen_und_reservierte_pfade(client, isoliert, tmp_path, angriff):
    arbeit = tmp_path / 'archiv'
    tar, manifest, _ = archiv.erstelle_archiv(isoliert, 'dev/fynestra_v2.db', arbeit, 'dev')
    inhalt = arbeit / 'inhalt'
    if angriff == 'hash':
        manifest['dateien'][0]['sha256'] = '0' * 64
    else:
        manifest['ordner'].append('.wiederherstellung')
        (inhalt / 'daten/.wiederherstellung').mkdir()
    (inhalt / 'MANIFEST.json').write_text(json.dumps(manifest))
    with tarfile.open(tar, 'w:gz') as paket:
        paket.add(inhalt / 'daten', arcname='daten')
        paket.add(inhalt / 'MANIFEST.json', arcname='MANIFEST.json')
    antwort = client.post('/api/datensicherung/einspielen',
                          files={'datei': ('test.fbk', container(tar.read_bytes()))}, data={'passwort': PASSWORT})
    assert antwort.status_code == 200 and not antwort.json()['ok']
    assert antwort.json()['abweichungen']
    assert client.post('/api/datensicherung/vormerken', json={'bestaetigen': True}).status_code == 422
    assert (isoliert / 'beleg.txt').read_text() == 'Gesichert'


def test_cli_passwort_interaktiv_mit_vergleich(monkeypatch):
    spec = importlib.util.spec_from_file_location('backup_interaktiv', Path(__file__).parents[1] / 'scripts/datensicherung.py')
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    monkeypatch.delenv('FYNESTRA_BACKUP_PASSWORD', raising=False)
    eingaben = iter([PASSWORT, PASSWORT, PASSWORT, 'anders'])
    monkeypatch.setattr(cli.getpass, 'getpass', lambda _: next(eingaben))
    assert cli._passwort(True) == PASSWORT
    with pytest.raises(krypto.PasswortFehler, match='stimmen nicht überein'):
        cli._passwort(True)


def test_api_status_nach_fehlgeschlagenem_start(client, isoliert):
    geprueft()
    app_ablauf.vormerken()
    (isoliert / '.wiederherstellung/pruefort/daten/beleg.txt').write_text('Verändert')
    app_ablauf.vorgemerkte_ausfuehren(isoliert)
    antwort = client.get('/api/datensicherung/status')
    assert antwort.status_code == 200
    assert antwort.json()['zustand'] == 'fehlgeschlagen'
    assert 'Prüfung fehlgeschlagen' in antwort.json()['fehler']


@pytest.mark.parametrize('origin, erwartet_fremd', [
    ('http://localhost:5200', False),
    ('http://127.0.0.1:8080', False),
    ('http://[::1]:5174', False),
    ('http://localhost.fremd.invalid:5200', True),
    ('http://192.168.1.20:5200', True),
    ('null', True),
])
def test_api_herkunft_nur_dieser_rechner(client, origin, erwartet_fremd):
    antwort = client.get('/api/datensicherung/status', headers={'Origin': origin})
    assert (antwort.status_code == 403) is erwartet_fremd
