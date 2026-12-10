"""Synthetische Daten, lokale Ziele und gemockte Betriebssystemprogramme."""
from __future__ import annotations

import base64
from datetime import datetime, timedelta
import importlib.util
import io
import json
import os
import signal
import tempfile
import time
from pathlib import Path
import sqlite3
import struct
import subprocess
import tarfile

import pytest

from app.services.datensicherung import ablauf, archiv, aufbewahrung, entfernt, krypto, schluessel


@pytest.fixture(autouse=True)
def keine_echten_programme(monkeypatch, tmp_path):
    temp = tmp_path / 'system-temp'
    temp.mkdir()
    monkeypatch.setattr(tempfile, 'tempdir', str(temp))
    # Tests rechnen mit der Umgebung dev, unabhängig von der Vorbelegung der Installation.
    monkeypatch.setattr(ablauf.settings, 'app_env', 'dev')
    handlers = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP)}
    original = subprocess.run

    def geschuetzt(argv, *args, **kwargs):
        assert Path(argv[0]).name != 'security'
        assert not Path(argv[0]).name.startswith('mega-')
        return original(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, 'run', geschuetzt)
    yield
    for sig, handler in handlers.items():
        signal.signal(sig, handler)


@pytest.fixture
def bestand(tmp_path):
    daten = tmp_path / 'bestand'
    (daten / 'dev').mkdir(parents=True)
    db = sqlite3.connect(daten / 'dev/fynestra_v2.db')
    db.executescript('''
        PRAGMA journal_mode=WAL;
        PRAGMA wal_autocheckpoint=0;
        CREATE TABLE "mit""zeichen" (wert TEXT);
        INSERT INTO "mit""zeichen" VALUES ('Größe'), ('Prüfung');
        CREATE TABLE _migrations (name TEXT PRIMARY KEY, applied_at TEXT);
        INSERT INTO _migrations VALUES ('9_a.sql', '2026-01-01'), ('10_b.sql', '2026-01-02');
    ''')
    db.commit()
    (daten / 'beleg.txt').write_text('Übung', encoding='utf-8')
    with sqlite3.connect(daten / 'neben?.db') as neben:
        neben.execute('CREATE TABLE beispiel (id INTEGER)')
        neben.execute('INSERT INTO beispiel VALUES (42)')
    ablage = schluessel.DateiAblage(tmp_path / 'schluessel.txt')
    ablage.anlegen()
    ziel = entfernt.OrdnerZiel(tmp_path / 'entfernt')
    yield daten, ablage, ziel
    db.close()


def verschluesselt(inhalt, key, groesse=7):
    ziel = io.BytesIO()
    krypto.verschluesseln(io.BytesIO(inhalt), ziel, key, blockgroesse=groesse)
    return ziel.getvalue()


@pytest.mark.parametrize('inhalt', [b'', b'1234567', b'abc' * 100])
def test_krypto_rundlauf(inhalt):
    key = krypto.neuer_schluessel()
    container = verschluesselt(inhalt, key)
    ausgang = io.BytesIO()
    krypto.entschluesseln(io.BytesIO(container), ausgang, key)
    assert ausgang.getvalue() == inhalt
    assert len(krypto.fingerabdruck(key)) == 16
    if not inhalt:
        assert len(container) == krypto.KOPF.size + 5 + 16
        assert container[krypto.KOPF.size] == 1


@pytest.mark.parametrize('angriff', ['byte', 'kuerzen', 'ende_entfernen', 'anhaengen', 'tauschen',
                                    'schluessel', 'magic', 'version', 'blockgroesse'])
def test_krypto_erkennt_angriffe(angriff):
    key = krypto.neuer_schluessel()
    container = verschluesselt(b'abc' * 10, key)
    kopf = krypto.KOPF.size
    if angriff == 'byte':
        container = container[:kopf + 6] + bytes([container[kopf + 6] ^ 1]) + container[kopf + 7:]
    elif angriff == 'kuerzen':
        container = container[:-1]
    elif angriff == 'ende_entfernen':
        container = container[:kopf + 4 * (5 + 7 + 16)]
    elif angriff == 'anhaengen':
        container += b'x'
    elif angriff == 'tauschen':
        n = 5 + 7 + 16
        container = container[:kopf] + container[kopf+n:kopf+2*n] + container[kopf:kopf+n] + container[kopf+2*n:]
    elif angriff == 'schluessel':
        key = krypto.neuer_schluessel()
    elif angriff == 'magic':
        container = b'X' + container[1:]
    elif angriff == 'version':
        container = container[:8] + b'\x02' + container[9:]
    else:
        container = container[:9] + struct.pack('>I', 2**32-1) + container[13:]
    with pytest.raises(krypto.EntschluesselungsFehler) as fehler:
        krypto.entschluesseln(io.BytesIO(container), io.BytesIO(), key)
    if angriff == 'schluessel':
        assert 'falscher Schlüssel' in str(fehler.value)


def test_blockzaehler_und_kurze_reads(monkeypatch):
    class KurzeReads(io.BytesIO):
        def read(self, n=-1):
            assert n >= 0
            return super().read(min(n, 3))

    key = krypto.neuer_schluessel()
    ausgang = io.BytesIO()
    krypto.verschluesseln(KurzeReads(b'a' * 25), ausgang, key, blockgroesse=7)
    klar = io.BytesIO()
    krypto.entschluesseln(KurzeReads(ausgang.getvalue()), klar, key)
    assert klar.getvalue() == b'a' * 25
    monkeypatch.setattr(krypto, 'MAX_BLOECKE', 2)
    with pytest.raises(krypto.EntschluesselungsFehler, match=r'2\^32'):
        krypto.entschluesseln(io.BytesIO(ausgang.getvalue()), io.BytesIO(), key)
    with pytest.raises(ValueError, match=r'2\^32'):
        verschluesselt(b'a' * 25, key)


def test_archiv_wal_manifest_sonderzeichen_und_symlink(bestand, tmp_path):
    daten, _, _ = bestand
    (daten / 'verweis').symlink_to(daten / 'beleg.txt')
    (daten / 'ordnerverweis').symlink_to(daten / 'dev', target_is_directory=True)
    assert (daten / 'dev/fynestra_v2.db-wal').stat().st_size > 0
    tar, manifest, digest = archiv.erstelle_archiv(daten, 'dev/fynestra_v2.db', tmp_path / 'arbeit', 'dev')
    assert digest == archiv.sha256(tar)
    assert manifest['schema_version'] == '10_b.sql'
    assert manifest['datenbanken']['dev/fynestra_v2.db']['tabellen'] == {'_migrations': 2, 'mit"zeichen': 2}
    assert manifest['datenbanken']['neben?.db']['tabellen'] == {'beispiel': 1}
    assert {e['pfad'] for e in manifest['uebersprungen']} == {'verweis', 'ordnerverweis'}
    with tarfile.open(tar) as paket:
        assert all((m.isfile() and m.mode == 0o600 or m.isdir() and m.mode == 0o700)
                   and not m.uname and not m.gname for m in paket)
        assert not any(n.endswith(('-wal', '-shm', '-journal')) for n in paket.getnames())
    ort = tmp_path / 'ausgepackt'
    archiv.entpacken(tar, ort)
    assert ablauf.vergleiche(ort, manifest) == []
    for datei in manifest['dateien']:
        assert datei['sha256'] == archiv.sha256(ort / 'daten' / datei['pfad'])
    assert json.loads((ort / 'MANIFEST.json').read_text()) == manifest


def test_defekte_nebendatenbank_ueberspringen_hauptdatenbank_abbrechen(bestand, tmp_path):
    daten, _, _ = bestand
    (daten / 'defekt.db').write_bytes(archiv.SQLITE_MAGIC + b'\0' * 300)
    _, manifest, _ = archiv.erstelle_archiv(daten, 'dev/fynestra_v2.db', tmp_path / 'arbeit', 'dev')
    assert manifest['uebersprungen'][0]['pfad'] == 'defekt.db'
    assert 'defekt.db' not in {d['pfad'] for d in manifest['dateien']}
    with pytest.raises(ValueError, match='Hauptdatenbank'):
        archiv.erstelle_archiv(daten, 'defekt.db', tmp_path / 'arbeit2', 'dev')


@pytest.mark.parametrize('name,typ', [('../ausbruch', tarfile.REGTYPE), ('/absolut', tarfile.REGTYPE),
                                    ('daten/../ausbruch', tarfile.REGTYPE), ('daten/link', tarfile.SYMTYPE),
                                    ('daten/hart', tarfile.LNKTYPE), ('daten/geraet', tarfile.CHRTYPE),
                                    ('.download/neue_datei', tarfile.REGTYPE)])
def test_entpacken_verweigert_unsichere_mitglieder(tmp_path, name, typ):
    pfad = tmp_path / 'angriff.tar.gz'
    with tarfile.open(pfad, 'w:gz') as tar:
        info = tarfile.TarInfo(name)
        info.type, info.linkname = typ, '../../ziel'
        tar.addfile(info, io.BytesIO())
    with pytest.raises(ValueError):
        archiv.entpacken(pfad, tmp_path / 'auspacken')
    assert not (tmp_path / 'ausbruch').exists()


def test_ende_zu_ende_und_live_ersatz(bestand, tmp_path):
    daten, ablage, ziel = bestand
    ergebnis = ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage, ziel, '/sicherung')
    assert list(ablauf.liste(ziel, '/sicherung')) == [ergebnis['name']]
    assert ergebnis['zeilen_hauptdatenbank'] == 4
    assert not list(Path(tempfile.gettempdir()).glob(ablauf.ARBEITSPRAEFIX + '*'))
    ort = tmp_path / 'probe'
    bericht = ablauf.pruefen(daten, ort, ablage, stand='neueste', entfernt=ziel, ziel='/sicherung')
    assert bericht['ok'], bericht
    assert not (ort / '.download').exists()
    assert json.loads((ort / 'PRUEFBERICHT.json').read_text())['ok'] is True
    (daten / 'beleg.txt').write_text('Alter Live-Stand')
    plan = ablauf.live_ersetzen(daten, ort)
    assert not plan['bestaetigt']
    assert not Path(plan['alte_daten']).exists()
    assert (daten / 'beleg.txt').read_text() == 'Alter Live-Stand'
    (ort / 'daten/beleg.txt').write_text('Manipulation')
    with pytest.raises(ablauf.PruefFehler, match='Erneute Prüfung'):
        ablauf.live_ersetzen(daten, ort, bestaetigen=True, ohne_prozesspruefung=True)
    (ort / 'daten/beleg.txt').write_text('Übung', encoding='utf-8')
    plan = ablauf.live_ersetzen(daten, ort, bestaetigen=True, ohne_prozesspruefung=True)
    assert (daten / 'beleg.txt').read_text() == 'Übung'
    assert (Path(plan['alte_daten']) / 'beleg.txt').read_text() == 'Alter Live-Stand'


def test_nur_lokal_und_falscher_schluessel(bestand, tmp_path):
    daten, ablage, _ = bestand
    ergebnis = ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage, nur_lokal=tmp_path / 'lokal')
    falsch = schluessel.DateiAblage(tmp_path / 'anderer-schluessel')
    falsch.anlegen()
    bericht = ablauf.pruefen(daten, tmp_path / 'probe', falsch, datei=tmp_path / 'lokal' / ergebnis['name'])
    assert not bericht['ok']
    assert 'falscher Schlüssel' in bericht['abweichungen'][0]
    assert not (tmp_path / 'probe/.download').exists()


@pytest.mark.parametrize('art', ['befuellt', 'innerhalb', 'enthaelt', 'gleich', 'symlink'])
def test_pruefort_schutz(bestand, tmp_path, art):
    daten, ablage, _ = bestand
    ort = tmp_path / 'probe'
    if art == 'befuellt':
        ort.mkdir()
        (ort / 'fremd').write_text('erhalten')
    elif art == 'innerhalb':
        ort = daten / 'probe'
    elif art == 'enthaelt':
        ort = tmp_path
    elif art == 'gleich':
        ort = daten
    else:
        ort.symlink_to(daten, target_is_directory=True)
    meldung = 'leer' if art == 'befuellt' else 'Symlink' if art == 'symlink' else 'getrennt'
    with pytest.raises(ValueError, match=meldung):
        ablauf.pruefen(daten, ort, ablage, datei=tmp_path / 'fehlt.fbk')


def test_aufbewahrung_genaue_menge_und_fremde_dateien(tmp_path):
    tage = [datetime(2026, 12, 10) - timedelta(days=i) for i in range(40)]
    name = lambda d: d.strftime('fynestra-sicherung_dev_%Y-%m-%d_%H%M%S.fbk')
    morgens = [name(d.replace(hour=8)) for d in tage]
    abends = [name(d.replace(hour=20)) for d in tage]
    monate = [datetime(2026 - i // 12, 12 - i % 12, 15, 12) for i in range(1, 15)]
    monatsnamen = [name(d) for d in monate]
    alle = morgens + abends + monatsnamen
    # Tagesstände: 10.12. bis 11.11.; Monatsstände: Dez 2026 bis Jan 2026.
    erwartet = set(abends[:30]) | {abends[10]} | set(monatsnamen[1:11])
    assert set(alle) - set(aufbewahrung.zu_loeschen(alle)) == erwartet
    assert aufbewahrung.zu_loeschen(alle, 0, 0) == sorted(set(alle) - {max(alle)})
    ziel = entfernt.OrdnerZiel(tmp_path / 'entfernt')
    lokal = tmp_path / 'datei'
    lokal.write_text('Test')
    fremd = ['fremd.txt', 'fynestra-sicherung_dev_2026-99-99_120000.fbk', morgens[0] + '.teil',
             morgens[-1] + '.teil', 'schluessel/geheim.txt', 'fremder-ordner/behalten']
    for n in alle + fremd:
        ziel.hochladen(lokal, '/sicherung/' + n)
    plan = ablauf.aufraeumen(ziel, '/sicherung')
    assert set(plan['zu_loeschen']) == set(alle) - erwartet
    assert len(ablauf.liste(ziel, '/sicherung')) == len(alle)
    ablauf.aufraeumen(ziel, '/sicherung', ausfuehren=True)
    assert set(ablauf.liste(ziel, '/sicherung')) == erwartet
    assert all(ziel.existiert('/sicherung/' + n) for n in fremd)


def test_dateischluessel_rechte_und_ueberschreibschutz(tmp_path):
    ablage = schluessel.DateiAblage(tmp_path / 'key')
    assert ablage.laden() is None
    key = ablage.anlegen()
    assert ablage.laden() == key
    assert ablage.pfad.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError, match='existiert bereits'):
        ablage.anlegen()
    assert ablage.laden() == key


def test_schluesselbund_geheimnis_nur_stdin(monkeypatch):
    aufrufe, gespeichert = [], []

    def security(argv, **kwargs):
        aufrufe.append((argv, kwargs))
        if argv[-1] == '-i':
            gespeichert.append(kwargs['input'].split(' -w ')[1].strip().removeprefix('"').removesuffix('"'))
            return subprocess.CompletedProcess(argv, 0, '', '')
        return subprocess.CompletedProcess(argv, 0 if gespeichert else 44,
                                           gespeichert[0] if gespeichert else '', '')

    monkeypatch.setattr(subprocess, 'run', security)
    ablage = schluessel.SchluesselbundAblage('test-dienst')
    key = ablage.anlegen()
    geheim = base64.urlsafe_b64encode(key).decode()
    assert all(geheim not in ' '.join(argv) for argv, _ in aufrufe)
    assert any(geheim in kw.get('input', '') for _, kw in aufrufe)
    assert ablage.laden() == key
    with pytest.raises(ValueError):
        schluessel.SchluesselbundAblage('dienst\nboese')
    with pytest.raises(ValueError, match='existiert'):
        ablage.anlegen()


def test_schluesselkopie_und_aufraeumen_bei_fehler(bestand, tmp_path, capsys):
    _, ablage, ziel = bestand
    ergebnis = ablauf.schluessel_nach_ziel(ablage, ziel, '/sicherung', tmp_path)
    assert not ergebnis['bereits_vorhanden']
    pfad = ziel.wurzel / 'sicherung/schluessel' / ergebnis['name']
    assert pfad.read_text().splitlines() == ['FYNESTRA-Datensicherungsschluessel v1',
                                            base64.urlsafe_b64encode(ablage.laden()).decode()]
    assert ablauf.schluessel_nach_ziel(ablage, ziel, '/sicherung', tmp_path)['bereits_vorhanden']
    assert not list(tmp_path.glob('.schluessel-*'))
    with pytest.raises(ValueError, match='Ziel fehlt'):
        ablauf.schluessel_nach_ziel(ablage, ziel, None, tmp_path)

    class Defekt(entfernt.OrdnerZiel):
        def hochladen(self, *args):
            raise ValueError('Upload fehlgeschlagen')

    with pytest.raises(ValueError, match='Upload'):
        ablauf.schluessel_nach_ziel(ablage, Defekt(tmp_path / 'defekt'), '/sicherung', tmp_path)
    assert not list(tmp_path.glob('.schluessel-*'))
    ausgabe = capsys.readouterr()
    assert base64.urlsafe_b64encode(ablage.laden()).decode() not in ausgabe.out + ausgabe.err


def test_megacmd_parser_und_aufrufe(tmp_path, monkeypatch):
    text = '''FLAGS VERS SIZE DATE TIME NAME
----    1     55754846 10Dec2026 08:44:46 datei.bundle
d---    -     -        10Dec2026 08:44:46 ordner
----    2     12       10Dec2026 09:44:46 Datei mit Leerzeichen.fbk
keine Datenzeile
'''
    assert entfernt.MegaCmd.parse_liste(text) == {'datei.bundle': 55754846, 'Datei mit Leerzeichen.fbk': 12}
    aufrufe = []

    def run(argv, **kwargs):
        aufrufe.append(argv)
        assert kwargs == {'check': False, 'capture_output': True, 'text': True,
                          'timeout': 3600 if Path(argv[0]).name in ('mega-put', 'mega-get') else 120}
        return subprocess.CompletedProcess(argv, 0, text, '')

    monkeypatch.setattr(subprocess, 'run', run)
    monkeypatch.setenv('FYNESTRA_MEGACMD_DIR', str(tmp_path / 'programme'))
    client = entfernt.MegaCmd()
    assert client.liste('/sicherung')['datei.bundle'] == 55754846
    lokal = tmp_path / 'datei'
    lokal.write_text('Test')
    client.hochladen(lokal, '/sicherung/anderer name.fbk.teil')
    assert aufrufe[-1][1] == '-c'
    assert Path(aufrufe[-1][2]).name == 'anderer name.fbk.teil'
    assert aufrufe[-1][-1] == '/sicherung'
    assert not list(tmp_path.glob('.mega-upload-*'))
    client.verschieben('/sicherung/a.teil', '/sicherung/a.fbk')
    client.loeschen('/sicherung/a.fbk')
    assert aufrufe[-1][1:] == ['/sicherung/a.fbk']
    assert all(Path(a[0]).parent == tmp_path / 'programme' for a in aufrufe)


@pytest.mark.parametrize('pfad', ['relativ', '/a//b', '/a/../b', '/a/', '/a/*', '/a/./b'])
def test_entfernte_pfade_ungueltig(pfad):
    with pytest.raises(ValueError):
        entfernt.pruefe_pfad(pfad)


def test_prozesspruefung_verweigert_offene_dateien(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil := ablauf.shutil, 'which', lambda _: '/test/lsof')
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess(a, 0, 'p999999\n', ''))
    with pytest.raises(ValueError, match='anderer Prozess'):
        ablauf._prozesse_pruefen(tmp_path)
    monkeypatch.setattr(shutil, 'which', lambda _: None)
    with pytest.raises(ValueError, match='lsof fehlt'):
        ablauf._prozesse_pruefen(tmp_path)


def test_cli_exitcodes_und_geheime_ausgaben(bestand, tmp_path, monkeypatch, capsys):
    daten, ablage, ziel = bestand
    spec = importlib.util.spec_from_file_location('backup_cli', Path(__file__).parents[1] / 'scripts/datensicherung.py')
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, 'MegaCmd', lambda: ziel)
    monkeypatch.setattr(cli.settings, 'fynestra_backup_remote_dir', None)
    assert cli.main(['liste']) == 2
    assert 'FYNESTRA_BACKUP_REMOTE_DIR' in capsys.readouterr().err
    assert cli.main(['schluessel-nach-ziel', '--ziel', '/sicherung', '--schluessel', 'file:' + str(ablage.pfad)]) == 0
    ausgabe = capsys.readouterr()
    assert base64.urlsafe_b64encode(ablage.laden()).decode() not in ausgabe.out + ausgabe.err
    assert cli.main(['live-ersetzen', '--pruefort', str(tmp_path / 'fehlt'), '--data-dir', str(daten)]) == 0
    assert not list(tmp_path.glob('bestand.vor-*'))


def test_uploadgroesse_stoppt_vor_umbenennen_und_loeschen(bestand, tmp_path):
    daten, ablage, ziel = bestand

    class FalscheGroesse(entfernt.OrdnerZiel):
        def liste(self, ordner):
            return {n: g + 1 for n, g in super().liste(ordner).items()}

        def verschieben(self, *args):
            pytest.fail('Bei falscher Größe darf nicht umbenannt werden.')

        def loeschen(self, *args):
            pytest.fail('Bei falscher Größe darf nicht aufgeräumt werden.')

    with pytest.raises(ablauf.PruefFehler, match='Uploadgröße'):
        ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage,
                       FalscheGroesse(ziel.wurzel), '/sicherung')
    assert not list(Path(tempfile.gettempdir()).glob(ablauf.ARBEITSPRAEFIX + '*'))
    assert all(n.endswith('.teil') for n in ziel.liste('/sicherung'))


def test_fehler_beim_upload_entfernt_klartext(bestand, tmp_path):
    daten, ablage, ziel = bestand

    class UploadFehler(entfernt.OrdnerZiel):
        def hochladen(self, *args):
            raise ValueError('Uploadfehler')

    with pytest.raises(ValueError, match='Uploadfehler'):
        ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage,
                       UploadFehler(ziel.wurzel), '/sicherung')
    assert not list(Path(tempfile.gettempdir()).glob(ablauf.ARBEITSPRAEFIX + '*'))
    assert ziel.liste('/sicherung') == {}


def test_pruefbericht_erkennt_zusaetze_und_datenbankabweichungen(bestand, tmp_path):
    daten, ablage, _ = bestand
    ergebnis = ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage, nur_lokal=tmp_path / 'lokal')
    ort = tmp_path / 'probe'
    assert ablauf.pruefen(daten, ort, ablage, datei=tmp_path / 'lokal' / ergebnis['name'])['ok']
    manifest = json.loads((ort / 'MANIFEST.json').read_text())
    (ort / 'daten/extra').write_text('unerwartet')
    assert 'Zusätzliche Datei: extra' in ablauf.vergleiche(ort, manifest)
    (ort / 'daten/extra').unlink()
    manifest['datenbanken']['dev/fynestra_v2.db']['tabellen']['mit"zeichen'] += 1
    assert ablauf.vergleiche(ort, manifest) == ['Datenbankprüfung abweichend: dev/fynestra_v2.db']
    manifest['datenbanken']['dev/fynestra_v2.db']['tabellen']['mit"zeichen'] -= 1
    (ort / 'MANIFEST.json').write_text(json.dumps(manifest, indent=4))
    with pytest.raises(ablauf.PruefFehler):
        ablauf.live_ersetzen(daten, ort, True, True)
    assert not list(tmp_path.glob('bestand.vor-*'))


def test_schema_hinweis_und_lokaler_cli_rundlauf(bestand, tmp_path, monkeypatch, capsys):
    daten, ablage, _ = bestand
    spec = importlib.util.spec_from_file_location('backup_cli_2', Path(__file__).parents[1] / 'scripts/datensicherung.py')
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    monkeypatch.setattr(archiv, 'MIGRATIONEN', tmp_path / 'ohne-migrationen')
    gemeinsam = ['--data-dir', str(daten), '--env', 'dev', '--schluessel', 'file:' + str(ablage.pfad)]
    assert cli.main(['sichern', *gemeinsam, '--nur-lokal', str(tmp_path / 'lokal')]) == 0
    ausgabe = json.loads(capsys.readouterr().out)
    datei = tmp_path / 'lokal' / ausgabe['name']
    assert cli.main(['pruefen', *gemeinsam, '--datei', str(datei), '--pruefort', str(tmp_path / 'probe')]) == 0
    bericht = json.loads((tmp_path / 'probe/PRUEFBERICHT.json').read_text())
    assert bericht['ok'] and bericht['hinweise']
    datei.write_bytes(datei.read_bytes()[:-1])
    assert cli.main(['pruefen', *gemeinsam, '--datei', str(datei), '--pruefort', str(tmp_path / 'probe2')]) == 1
    assert not (tmp_path / 'probe2/.download').exists()


def test_live_kopierfehler_laesst_daten_unberuehrt(bestand, tmp_path, monkeypatch):
    daten, ablage, _ = bestand
    ergebnis = ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage, nur_lokal=tmp_path / 'lokal')
    ort = tmp_path / 'probe'
    assert ablauf.pruefen(daten, ort, ablage, datei=tmp_path / 'lokal' / ergebnis['name'])['ok']

    def fehler(*args, **kwargs):
        raise OSError('Kein Speicher')

    monkeypatch.setattr(ablauf.shutil, 'copytree', fehler)
    with pytest.raises(OSError, match='Kein Speicher'):
        ablauf.live_ersetzen(daten, ort, True, True)
    assert (daten / 'beleg.txt').read_text() == 'Übung'
    assert not list(tmp_path.glob('bestand.vor-*'))
    assert not list(tmp_path.glob('.wiederherstellung-*'))


def test_live_umbenennfehler_stellt_alten_ordner_zurueck(bestand, tmp_path, monkeypatch):
    daten, ablage, _ = bestand
    ergebnis = ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage, nur_lokal=tmp_path / 'lokal')
    ort = tmp_path / 'probe'
    assert ablauf.pruefen(daten, ort, ablage, datei=tmp_path / 'lokal' / ergebnis['name'])['ok']
    (daten / 'beleg.txt').write_text('Alter Stand')
    original = ablauf.os.rename

    def fehler(quelle, ziel):
        if Path(quelle).name == 'daten':
            raise OSError('Umbenennen fehlgeschlagen')
        return original(quelle, ziel)

    monkeypatch.setattr(ablauf.os, 'rename', fehler)
    with pytest.raises(OSError):
        ablauf.live_ersetzen(daten, ort, True, True)
    assert (daten / 'beleg.txt').read_text() == 'Alter Stand'
    assert not list(tmp_path.glob('bestand.vor-*'))


@pytest.mark.parametrize('code,erwartet', [(53, False), (0, True), (-9, None), (1, None), (199, None)])
def test_megacmd_nicht_vorhanden_gegen_anmeldefehler(monkeypatch, code, erwartet):
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess(a, code, '', 'privat'))
    if erwartet is None:
        with pytest.raises(ValueError, match=f'Exit {code}') as fehler:
            entfernt.MegaCmd().existiert('/sicherung/datei')
        assert 'privat' not in str(fehler.value)
    else:
        assert entfernt.MegaCmd().existiert('/sicherung/datei') is erwartet


def test_entpacken_doppelte_pfade_und_symlink_eltern(tmp_path):
    datei = tmp_path / 'doppelt.tar.gz'
    with tarfile.open(datei, 'w:gz') as tar:
        for _ in range(2):
            info = tarfile.TarInfo('daten/gleich')
            tar.addfile(info, io.BytesIO())
    with pytest.raises(ValueError, match='doppelte'):
        archiv.entpacken(datei, tmp_path / 'probe')
    with tarfile.open(datei, 'w:gz') as tar:
        tar.addfile(tarfile.TarInfo('daten/ausbruch'), io.BytesIO())
    (tmp_path / 'probe/daten').symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match='verlässt'):
        archiv.entpacken(datei, tmp_path / 'probe')
    assert not (tmp_path / 'ausbruch').exists()


@pytest.mark.parametrize('befehl', ['ls', 'mkdir', 'mv', 'rm', 'put', 'get', 'security'])
def test_programm_timeout_ist_fehler(monkeypatch, befehl):
    def timeout(argv, **kwargs):
        assert kwargs['timeout'] == (3600 if befehl in ('put', 'get') else 120)
        raise subprocess.TimeoutExpired(argv, kwargs['timeout'], output='vertraulich')

    monkeypatch.setattr(subprocess, 'run', timeout)
    with pytest.raises(ValueError, match='Zeitüberschreitung') as fehler:
        if befehl == 'security':
            schluessel.SchluesselbundAblage('test').laden()
        else:
            entfernt.MegaCmd()._aufruf(befehl, fehlt_erlaubt=True)
    assert 'vertraulich' not in str(fehler.value)


def test_parser_doppelnamen_und_sicherungsordner():
    name = 'fynestra-sicherung_live_2026-12-10_080000.fbk'
    zeile = lambda n: f'---- 1 12 10Dec2026 08:00:00 {n}\n'
    assert entfernt.MegaCmd.parse_liste(zeile('fremd') * 2) == {'fremd': 12}
    for n in (name, name + '.teil'):
        with pytest.raises(ValueError, match='doppelte'):
            entfernt.MegaCmd.parse_liste(zeile(n) * 2)
    assert entfernt.MegaCmd.parse_liste(f'd--- - - 10Dec2026 08:00:00 {name}\n') == {}
    assert entfernt.MegaCmd.parse_liste(f'd--- 1 12 10Dec2026 08:00:00 {name}\n') == {}


def test_aufraeumen_mit_echtem_parser(monkeypatch):
    namen = [f'fynestra-sicherung_{env}_2026-12-{tag}_080000.fbk'
             for env in ('live', 'demo', 'dev') for tag in ('08', '09', '10')]
    text = ''.join(f'---- 1 12 10Dec2026 08:00:00 {n}\n' for n in namen)
    text += '---- 1 12 10Dec2026 08:00:00 fremd\n' * 2
    text += '---- 1 12 10Dec2026 08:00:00 fynestra-sicherung_2026-12-08_080000.fbk\n'
    text += f'd--- - - 10Dec2026 08:00:00 {namen[0]}\n'
    text += f'---- 1 12 10Dec2026 08:00:00 {namen[0]}.teil\n'
    geloescht = []

    def run(argv, **kwargs):
        if Path(argv[0]).name == 'mega-rm':
            geloescht.append(argv[1])
        else:
            assert Path(argv[0]).name == 'mega-ls'
        return subprocess.CompletedProcess(argv, 0, text, '')

    monkeypatch.setattr(subprocess, 'run', run)
    bericht = ablauf.aufraeumen(entfernt.MegaCmd(), '/sicherung', 1, 0, True, umgebung='dev')
    erwartet = [n for n in namen if '_dev_' in n and '_2026-12-10_' not in n]
    assert bericht['zu_loeschen'] == sorted(erwartet)
    assert geloescht == ['/sicherung/' + n for n in sorted(erwartet)]


def test_aufbewahrung_30_tage_12_monate_je_umgebung():
    tage = [datetime(2026, 12, 10) - timedelta(days=i) for i in range(40)]
    monate = [datetime(2026 - i // 12, 12 - i % 12, 15, 12) for i in range(1, 15)]
    alle, behalten = [], set()
    for env in ('live', 'demo', 'dev'):
        namen = [d.strftime(f'fynestra-sicherung_{env}_%Y-%m-%d_%H%M%S.fbk') for d in tage + monate]
        alle.extend(namen)
        behalten.update(namen[:30] + namen[40:51])
        behalten.remove(f'fynestra-sicherung_{env}_2026-11-15_000000.fbk')
    assert set(alle) - set(aufbewahrung.zu_loeschen(alle)) == behalten
    assert aufbewahrung.zeitpunkt('fynestra-sicherung_2026-12-10_080000.fbk') is None


@pytest.mark.parametrize('env,haupt', [('live', 'dev/fynestra_v2.db'), ('dev', 'andere.db')])
def test_live_fremde_umgebung_oder_hauptdatenbank(bestand, tmp_path, env, haupt):
    daten, ablage, _ = bestand
    ergebnis = ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage, nur_lokal=tmp_path / 'lokal')
    ort = tmp_path / 'probe'
    assert ablauf.pruefen(daten, ort, ablage, datei=tmp_path / 'lokal' / ergebnis['name'])['ok']
    with pytest.raises(ValueError, match='Umgebung oder Hauptdatenbank'):
        ablauf.live_ersetzen(daten, ort, True, True, app_env=env, haupt_datenbank=haupt)
    assert not list(tmp_path.glob('bestand.vor-*'))
    assert ablauf.live_ersetzen(daten, ort, True, True, app_env=env,
                               haupt_datenbank=haupt, andere_umgebung_erlauben=True)['bestaetigt']


@pytest.mark.parametrize('schutz', ['einhaengepunkt', 'schreibrechte'])
def test_live_elternordner_und_einhaengepunkt(bestand, tmp_path, monkeypatch, schutz):
    daten, _, _ = bestand
    if schutz == 'einhaengepunkt':
        monkeypatch.setattr(os.path, 'ismount', lambda _: True)
        meldung = 'Einhängepunkt'
    else:
        monkeypatch.setattr(os, 'access', lambda *args: False)
        meldung = 'nicht beschreibbar'
    with pytest.raises(ValueError, match=meldung):
        ablauf.live_ersetzen(daten, tmp_path / 'probe', True, True)
    assert not list(tmp_path.glob('bestand.vor-*'))


def test_leere_ordner_archivieren_und_pruefen(bestand, tmp_path):
    daten, _, _ = bestand
    (daten / 'leer/verschachtelt').mkdir(parents=True)
    tar, manifest, _ = archiv.erstelle_archiv(daten, 'dev/fynestra_v2.db', tmp_path / 'arbeit', 'dev')
    assert manifest['ordner'] == ['dev', 'leer', 'leer/verschachtelt']
    ort = tmp_path / 'probe'
    archiv.entpacken(tar, ort)
    assert (ort / 'daten/leer/verschachtelt').is_dir()
    assert ablauf.vergleiche(ort, manifest) == []
    (ort / 'daten/leer/verschachtelt').rmdir()
    (ort / 'daten/extra').mkdir()
    assert ablauf.vergleiche(ort, manifest) == ['Ordner fehlt: leer/verschachtelt', 'Zusätzlicher Ordner: extra']
    del manifest['ordner']
    assert ablauf.vergleiche(ort, manifest) == []


@pytest.mark.parametrize('eigene_basis', [False, True])
def test_klartext_nur_im_arbeitsordner(bestand, tmp_path, monkeypatch, eigene_basis):
    daten, ablage, ziel = bestand
    cwd = tmp_path / 'cwd'
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    basis = tmp_path / 'arbeit'
    basis.mkdir()
    elternbestand = set(daten.parent.iterdir())
    original_archiv = archiv.erstelle_archiv
    original_upload = ziel.hochladen
    erwartet = basis if eigene_basis else Path(tempfile.gettempdir())

    def pruefe_ort(pfad):
        assert pfad.parent == erwartet
        assert pfad.stat().st_mode & 0o777 == 0o700
        assert list(cwd.iterdir()) == []
        assert set(daten.parent.iterdir()) == elternbestand

    def baue(daten, haupt, arbeit, env):
        pruefe_ort(arbeit)
        return original_archiv(daten, haupt, arbeit, env)

    def upload(lokal, entfernt):
        pruefe_ort(lokal.parent)
        return original_upload(lokal, entfernt)

    # Das lokale Testziel wird angelegt, bevor die Elternmenge festgehalten wird.
    ziel.wurzel.mkdir()
    elternbestand = set(daten.parent.iterdir())
    monkeypatch.setattr(archiv, 'erstelle_archiv', baue)
    monkeypatch.setattr(ziel, 'hochladen', upload)
    ablauf.schluessel_nach_ziel(ablage, ziel, '/sicherung', basis if eigene_basis else None)
    ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage, ziel, '/sicherung',
                   arbeitsordner=basis if eigene_basis else None)
    assert list(cwd.iterdir()) == []
    assert list(erwartet.iterdir()) == []


def test_relative_schluesseldatei_verweigert():
    with pytest.raises(ValueError, match='absoluten Pfad'):
        schluessel.ablage_aus_einstellung('file:relativ.txt')


def test_schluessel_schreibfehler_entfernt_datei(tmp_path, monkeypatch):
    ablage = schluessel.DateiAblage(tmp_path / 'schluessel')

    def fehler(fd):
        raise OSError('Schreiben fehlgeschlagen')

    monkeypatch.setattr(os, 'fsync', fehler)
    with pytest.raises(OSError, match='Schreiben fehlgeschlagen'):
        ablage.anlegen()
    assert not ablage.pfad.exists()


def test_lokaler_fehler_hinterlaesst_keinen_endnamen(bestand, tmp_path, monkeypatch):
    daten, ablage, _ = bestand
    original = ablauf.shutil.copyfileobj

    def fehler(quelle, ziel, *args):
        if str(ziel.name).endswith('.fbk.teil'):
            ziel.write('unvollständig'.encode())
            raise OSError('Kopie fehlgeschlagen')
        return original(quelle, ziel, *args)

    monkeypatch.setattr(ablauf.shutil, 'copyfileobj', fehler)
    with pytest.raises(OSError, match='Kopie fehlgeschlagen'):
        ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage, nur_lokal=tmp_path / 'lokal')
    assert not list((tmp_path / 'lokal').iterdir())
    assert not list(Path(tempfile.gettempdir()).iterdir())


def test_aufraeumfehler_nach_upload_ist_ergebnis(bestand, monkeypatch):
    daten, ablage, ziel = bestand

    def fehler(*args, **kwargs):
        raise RuntimeError(base64.urlsafe_b64encode(ablage.laden()).decode())

    monkeypatch.setattr(ablauf, 'aufraeumen', fehler)
    bericht = ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage, ziel, '/sicherung')
    assert 'aufraeumen_fehler' in bericht
    assert ziel.existiert('/sicherung/' + bericht['name'])
    assert base64.urlsafe_b64encode(ablage.laden()).decode() not in json.dumps(bericht)


@pytest.mark.parametrize('variante', ['direkt', 'hardlink', 'kopie'])
def test_upload_vermeidet_unnoetige_kopie(tmp_path, monkeypatch, variante):
    lokal = tmp_path / 'lokal'
    lokal.write_bytes(b'Inhalt')
    entfernter_name = 'lokal' if variante == 'direkt' else 'anders'
    original = os.link
    links = []

    def link(quelle, ziel):
        links.append(ziel)
        if variante == 'kopie':
            raise OSError('Hardlink nicht möglich')
        original(quelle, ziel)

    def run(argv, **kwargs):
        if Path(argv[0]).name == 'mega-put':
            pfad = Path(argv[2])
            assert pfad.name == entfernter_name
            assert pfad.read_bytes() == b'Inhalt'
            assert (pfad.stat().st_ino == lokal.stat().st_ino) == (variante != 'kopie')
            if variante != 'direkt':
                assert pfad.parent.stat().st_mode & 0o777 == 0o700
        return subprocess.CompletedProcess(argv, 0, '', '')

    monkeypatch.setattr(os, 'link', link)
    monkeypatch.setattr(subprocess, 'run', run)
    entfernt.MegaCmd().hochladen(lokal, '/sicherung/' + entfernter_name)
    assert len(links) == (0 if variante == 'direkt' else 1)
    assert not list(tmp_path.glob('.mega-upload-*'))


def test_schnappschuss_gesamtfrist_trotz_fortschritt(tmp_path, monkeypatch):
    class Datenbank:
        def close(self):
            pass

        def backup(self, ziel, pages, progress):
            progress(sqlite3.SQLITE_OK, 1, 2)
            progress(sqlite3.SQLITE_OK, 1, 2)

    zeiten = iter([0, 0, 1, 1, 1, 1801])
    monkeypatch.setattr(archiv.time, 'monotonic', lambda: next(zeiten))
    monkeypatch.setattr(sqlite3, 'connect', lambda *a, **k: Datenbank())
    with pytest.raises(TimeoutError, match='Gesamtfrist'):
        archiv._schnappschuss(tmp_path / 'quelle', tmp_path / 'ziel')


def test_verwaiste_ordner_nur_eigene_und_inaktive(tmp_path, capsys):
    basis = tmp_path / 'arbeit'
    basis.mkdir()
    alt = time.time() - 7200
    for name in ('alt', 'jung', 'fremd', 'aktiv'):
        pfad = basis / (ablauf.ARBEITSPRAEFIX + name)
        pfad.mkdir(mode=0o700)
        if name != 'fremd':
            (pfad / '.werkzeug').write_bytes(b'fynestra-datensicherung-v1\n')
        if name != 'jung':
            os.utime(pfad, (alt, alt))
    fremd = basis / 'anderes-praefix'
    fremd.mkdir()
    (basis / (ablauf.ARBEITSPRAEFIX + 'link')).symlink_to(fremd, target_is_directory=True)
    (basis / (ablauf.ARBEITSPRAEFIX + 'datei')).write_text('erhalten')
    with (basis / (ablauf.ARBEITSPRAEFIX + 'aktiv') / '.werkzeug').open('rb') as marke:
        ablauf.fcntl.flock(marke, ablauf.fcntl.LOCK_EX)
        ablauf._verwaiste_entfernen(basis)
    assert not (basis / (ablauf.ARBEITSPRAEFIX + 'alt')).exists()
    assert all((basis / (ablauf.ARBEITSPRAEFIX + n)).exists() for n in ('jung', 'fremd', 'aktiv', 'link', 'datei'))
    assert fremd.exists()
    assert 'Verwaister FYNESTRA-Arbeitsordner' in capsys.readouterr().err


def test_neueste_nur_aktuelle_umgebung(bestand, tmp_path):
    daten, ablage, ziel = bestand
    bericht = ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage, ziel, '/sicherung')
    fremd = 'fynestra-sicherung_live_2099-12-10_120000.fbk'
    ziel.hochladen(tmp_path / 'schluessel.txt', '/sicherung/' + fremd)
    assert list(ablauf.liste(ziel, '/sicherung')) == [bericht['name'], fremd]
    assert ablauf.pruefen(daten, tmp_path / 'probe', ablage, stand='neueste',
                          entfernt=ziel, ziel='/sicherung', app_env='dev')['ok']


@pytest.mark.parametrize('sig', [signal.SIGTERM, signal.SIGHUP])
def test_cli_signal_raeumt_arbeitsordner_auf(bestand, tmp_path, monkeypatch, sig):
    daten, ablage, _ = bestand
    spec = importlib.util.spec_from_file_location('backup_signal', Path(__file__).parents[1] / 'scripts/datensicherung.py')
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    vorher = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP)}

    def abbruch(*args):
        signal.getsignal(sig)(sig, None)

    monkeypatch.setattr(archiv, 'erstelle_archiv', abbruch)
    try:
        with pytest.raises(SystemExit) as fehler:
            cli.main(['sichern', '--data-dir', str(daten), '--env', 'dev',
                      '--schluessel', 'file:' + str(ablage.pfad), '--nur-lokal', str(tmp_path / 'lokal')])
        assert fehler.value.code == 2
        assert list(Path(tempfile.gettempdir()).iterdir()) == []
    finally:
        for s, handler in vorher.items():
            signal.signal(s, handler)


def test_cli_aufraeumfehler_exit_null_und_arbeitsordner(bestand, tmp_path, monkeypatch, capsys):
    daten, ablage, ziel = bestand
    spec = importlib.util.spec_from_file_location('backup_aufraeumen', Path(__file__).parents[1] / 'scripts/datensicherung.py')
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    basis = tmp_path / 'arbeit'
    basis.mkdir()
    monkeypatch.setattr(cli.settings, 'fynestra_backup_work_dir', basis)
    assert cli.parser().parse_args(['sichern']).arbeitsordner == basis
    assert cli.parser().parse_args(['schluessel-nach-ziel', '--arbeitsordner', str(tmp_path)]).arbeitsordner == tmp_path
    monkeypatch.setattr(cli, 'MegaCmd', lambda: ziel)

    def fehler(*args, **kwargs):
        raise OSError('Aufräumen fehlgeschlagen')

    monkeypatch.setattr(ablauf, 'aufraeumen', fehler)
    assert cli.main(['sichern', '--data-dir', str(daten), '--env', 'dev', '--ziel', '/sicherung',
                     '--schluessel', 'file:' + str(ablage.pfad)]) == 0
    bericht = json.loads(capsys.readouterr().out)
    assert 'aufraeumen_fehler' in bericht
    assert ziel.existiert('/sicherung/' + bericht['name'])
    assert list(basis.iterdir()) == []


@pytest.mark.parametrize('typ', [RuntimeError, ValueError, OSError, sqlite3.Error])
def test_cli_fehler_ohne_traceback_und_schluessel(bestand, monkeypatch, capsys, typ):
    _, ablage, ziel = bestand
    spec = importlib.util.spec_from_file_location('backup_fehler', Path(__file__).parents[1] / 'scripts/datensicherung.py')
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    geheim = base64.urlsafe_b64encode(ablage.laden()).decode()

    def fehler(*args):
        raise typ(geheim)

    monkeypatch.setattr(cli, 'MegaCmd', lambda: ziel)
    monkeypatch.setattr(ablauf, 'liste', fehler)
    assert cli.main(['liste', '--ziel', '/sicherung']) == 2
    ausgabe = capsys.readouterr()
    assert geheim not in ausgabe.out + ausgabe.err
    assert 'Traceback' not in ausgabe.err
    assert ausgabe.err.strip()


def test_schluesselkopie_mit_kopfzeile_ist_als_datei_lesbar(tmp_path):
    from app.services.datensicherung.schluessel import DateiAblage
    schluessel = bytes(range(32))
    pfad = tmp_path / 'kopie.txt'
    pfad.touch(mode=0o600)
    pfad.write_bytes(b'FYNESTRA-Datensicherungsschluessel v1\n' + base64.urlsafe_b64encode(schluessel) + b'\n')
    assert DateiAblage(str(pfad)).laden() == schluessel


def test_dev_sicherung_erhaelt_alle_live_sicherungen(bestand, tmp_path):
    daten, ablage, ziel = bestand
    namen = [f'fynestra-sicherung_{env}_2020-01-0{tag}_080000.fbk'
             for env in ('dev', 'live') for tag in (1, 2, 3)]
    for name in namen:
        ziel.hochladen(tmp_path / 'schluessel.txt', '/sicherung/' + name)
    ergebnis = ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage, ziel,
                              '/sicherung', taeglich=1, monatlich=0)
    assert set(ablauf.liste(ziel, '/sicherung')) == {
        ergebnis['name'], *(n for n in namen if '_live_' in n)}


@pytest.mark.parametrize('abbruch', [SystemExit, KeyboardInterrupt, OSError])
def test_live_abbruch_stellt_alten_datenordner_wieder_her(bestand, tmp_path, monkeypatch, abbruch):
    daten, ablage, _ = bestand
    ergebnis = ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage, nur_lokal=tmp_path / 'lokal')
    ort = tmp_path / 'probe'
    assert ablauf.pruefen(daten, ort, ablage, datei=tmp_path / 'lokal' / ergebnis['name'])['ok']
    (daten / 'beleg.txt').write_text('Alter Stand', encoding='utf-8')
    inode = daten.stat().st_ino
    rename = os.rename
    aufrufe = []
    maske = signal.pthread_sigmask(signal.SIG_BLOCK, set()) if hasattr(signal, 'pthread_sigmask') else None

    def umbenennen(von, nach):
        aufrufe.append((von, nach))
        if maske is not None:
            assert {signal.SIGTERM, signal.SIGHUP} <= signal.pthread_sigmask(signal.SIG_BLOCK, set())
        if len(aufrufe) == 2:
            raise abbruch('Abbruch beim Ersatz')
        rename(von, nach)

    monkeypatch.setattr(os, 'rename', umbenennen)
    with pytest.raises(abbruch, match='Abbruch beim Ersatz'):
        ablauf.live_ersetzen(daten, ort, True, True, app_env='dev', haupt_datenbank='dev/fynestra_v2.db')
    assert daten.stat().st_ino == inode
    assert (daten / 'beleg.txt').read_text() == 'Alter Stand'
    assert len(aufrufe) == 3
    assert not list(tmp_path.glob('.wiederherstellung-*'))
    if maske is not None:
        assert signal.pthread_sigmask(signal.SIG_BLOCK, set()) == maske


@pytest.mark.parametrize('stelle', ['lstat', 'rmtree'])
def test_verwaiste_fehler_verhindern_sicherung_nicht(bestand, tmp_path, monkeypatch, capsys, stelle):
    daten, ablage, ziel = bestand
    basis = tmp_path / 'arbeit'
    basis.mkdir()
    alt = basis / (ablauf.ARBEITSPRAEFIX + 'alt')
    alt.mkdir(mode=0o700)
    (alt / '.werkzeug').write_bytes(b'fynestra-datensicherung-v1\n')
    os.utime(alt, (time.time() - 7200,) * 2)
    objekt = Path if stelle == 'lstat' else ablauf.shutil
    original = getattr(objekt, stelle)

    def fehler(pfad, *args, **kwargs):
        if Path(pfad) == alt:
            raise PermissionError('Kein Zugriff')
        return original(pfad, *args, **kwargs)

    monkeypatch.setattr(objekt, stelle, fehler)
    ergebnis = ablauf.sichern(daten, 'dev/fynestra_v2.db', 'dev', ablage, ziel,
                              '/sicherung', arbeitsordner=basis)
    assert ziel.existiert('/sicherung/' + ergebnis['name'])
    assert 'Warnung:' in capsys.readouterr().err


def test_schluessel_upload_verwendet_markierten_arbeitsordner(bestand, monkeypatch):
    _, ablage, ziel = bestand
    original = ziel.hochladen

    def hochladen(lokal, pfad):
        assert lokal.parent.name.startswith(ablauf.ARBEITSPRAEFIX)
        assert (lokal.parent / '.werkzeug').read_bytes() == b'fynestra-datensicherung-v1\n'
        original(lokal, pfad)

    monkeypatch.setattr(ziel, 'hochladen', hochladen)
    ablauf.schluessel_nach_ziel(ablage, ziel, '/sicherung')
    assert not list(Path(tempfile.gettempdir()).iterdir())


@pytest.mark.parametrize('env,haupt,passt', [
    ('dev', 'dev/fynestra_v2.db', True),
    ('live', 'dev/fynestra_v2.db', False),
    ('dev', 'andere.db', False),
])
def test_live_plan_prueft_umgebung(bestand, tmp_path, env, haupt, passt):
    daten, _, _ = bestand
    ort = tmp_path / 'probe'
    assert ablauf.live_ersetzen(daten, ort)['umgebung_passt'] is None
    _, manifest, _ = archiv.erstelle_archiv(daten, 'dev/fynestra_v2.db', ort, 'dev')
    (ort / 'MANIFEST.json').write_text(json.dumps(manifest), encoding='utf-8')
    plan = ablauf.live_ersetzen(daten, ort, app_env=env, haupt_datenbank=haupt,
                                andere_umgebung_erlauben=True)
    assert plan['umgebung_passt'] is passt
    assert not list(tmp_path.glob('bestand.vor-*'))


def test_cli_kurztext_erhaelt_lange_pfade():
    spec = importlib.util.spec_from_file_location('backup_kurztext', Path(__file__).parents[1] / 'scripts/datensicherung.py')
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    text = 'Datei fehlt: /sicherungen/' + 'a' * 60 + '/archiv.fbk'
    assert cli._kurztext(ValueError(text)) == text
    assert cli._kurztext(ValueError('Schlüssel: ' + 'a' * 43 + '=')) == 'Schlüssel: [vertraulicher Wert]'


@pytest.mark.parametrize('env', ['dev', 'live'])
def test_cli_aufraeumen_uebergibt_umgebung(monkeypatch, env):
    spec = importlib.util.spec_from_file_location('backup_env', Path(__file__).parents[1] / 'scripts/datensicherung.py')
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    aufrufe = []
    monkeypatch.setattr(ablauf, 'aufraeumen', lambda *args, **kwargs: aufrufe.append(kwargs) or {})
    assert cli.main(['aufraeumen', '--ziel', '/sicherung', '--env', env]) == 0
    assert aufrufe == [{'umgebung': env}]
