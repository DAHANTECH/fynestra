"""Nur temporäre Git-Repos und Fake-Generatoren; kein Drive und kein Netz."""
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings, settings
from app.main import app
from app.services import steuerpaket_generator, ustva_paritaet

ZEITRAUM = '2026-Q3'
BASIS = '/api/steuerpaket-generator'


def git(ordner, *argumente):
    return subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', '-C', str(ordner), *argumente],
                          check=True, capture_output=True, text=True).stdout.strip()


def fake_schreiben(ordner, *, exit_code=0, maschinenzeile=True, pause=0):
    (ordner / 'scripts/steuerpaket_de.py').write_text(f'''
import json, os, sys, time
from pathlib import Path
argumente = sys.argv[1:]
zeitraum = argumente[argumente.index('--zeitraum') + 1]
Path('aufruf.json').write_text(json.dumps({{'argumente': argumente, 'daten': os.environ['DATEV_DATA_ROOT'], 'pid': os.getpid()}}))
if '--paket-ziel' in argumente:
    Path(argumente[argumente.index('--paket-ziel') + 1]).mkdir(parents=True)
if {maschinenzeile!r}:
    print('__UVA_GENERATOR__:' + json.dumps({{'monat': zeitraum, 'kennzahlen': {{'81': '12345678901234567890.000001', '46': None}}}}), flush=True)
for i in range(75):
    print(str(i) + ':' + 'x' * 600, flush=True)
print('Prüfung abgeschlossen', flush=True)
time.sleep({pause})
sys.exit({exit_code})
''', encoding='utf-8')


@pytest.fixture
async def umgebung(tmp_path, monkeypatch):
    # Auch Modulzustand und alle Git-Konfigurationen kommen aus der Testumgebung.
    monkeypatch.setattr(settings, 'fynestra_data_dir', tmp_path / 'instanz')
    monkeypatch.setattr(settings, 'datev_data_root', tmp_path / 'daten')
    monkeypatch.setattr(settings, 'steuerpaket_echtlauf_erlaubt', False)
    monkeypatch.setattr(ustva_paritaet, '_LAUF_LOCK', asyncio.Lock())
    monkeypatch.setattr(steuerpaket_generator, '_ECHTLAUF', None)
    for key in list(os.environ):
        if key.startswith('GIT_'):
            monkeypatch.delenv(key)
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', os.devnull)
    generator = tmp_path / 'generator'
    (generator / 'scripts').mkdir(parents=True)
    (generator / 'venv/bin').mkdir(parents=True)
    (generator / 'venv/bin/python3').symlink_to(sys.executable)
    fake_schreiben(generator)
    git(generator, 'init', '-b', 'main')
    git(generator, 'add', 'scripts/steuerpaket_de.py', 'venv/bin/python3')
    git(generator, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
        '-c', 'commit.gpgsign=false', 'commit', '-m', 'Fake-Generator')
    monkeypatch.setattr(settings, 'steuerpaket_generator_dir', generator)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
        yield klient, generator


async def starten(klient, art='probelauf', zeitraum=ZEITRAUM, bestaetigung=ZEITRAUM):
    return await klient.post(f'{BASIS}/{zeitraum}/{art}', json={'bestaetigung': bestaetigung})


async def test_probelauf_temp_ausgabe_und_kennzahlen(umgebung):
    klient, generator = umgebung
    antwort = await starten(klient)
    assert antwort.status_code == 200
    body = antwort.json()
    assert body['zeitraum'] == ZEITRAUM and body['art'] == 'probelauf'
    assert body['exit_code'] == 0 and body['ergebnis'] == 'ok'
    assert body['kennzahlen'] == {'81': '12345678901234567890.000001', '46': None}
    assert len(body['ausgabe']) == 60 and max(map(len, body['ausgabe'])) == 500
    assert body['ausgabe'][-1] == 'Prüfung abgeschlossen'
    assert body['dauer_s'] >= 0
    aufruf = json.loads((generator / 'aufruf.json').read_text())
    assert aufruf['argumente'][:3] == ['--zeitraum', ZEITRAUM, '--paket-ziel']
    ziel = Path(aufruf['argumente'][3])
    assert ziel.name == ZEITRAUM and not ziel.parent.exists()
    assert not ziel.is_relative_to(settings.datev_data_root)
    assert aufruf['daten'] == str(settings.datev_data_root)


async def test_echtlauf_nur_zeitraum(umgebung, monkeypatch):
    klient, generator = umgebung
    monkeypatch.setattr(settings, 'steuerpaket_echtlauf_erlaubt', True)
    antwort = await starten(klient, 'echtlauf')
    assert antwort.status_code == 200 and antwort.json()['art'] == 'echtlauf'
    assert json.loads((generator / 'aufruf.json').read_text())['argumente'] == ['--zeitraum', ZEITRAUM]
    assert (await klient.get(f'{BASIS}/status')).json() == {
        'generator_eingerichtet': True, 'echtlauf_erlaubt': True, 'generator_branch': 'main',
        'hauptcheckout': True, 'echtlauf_moeglich': True, 'grund': None,
        'lauf_aktiv': False, 'echtlauf_aktiv': False,
    }


async def test_ausgeschaltet_vor_bestätigung(umgebung):
    klient, generator = umgebung
    assert (await starten(klient, 'echtlauf', bestaetigung='falsch')).status_code == 403
    status = (await klient.get(f'{BASIS}/status')).json()
    assert status['generator_eingerichtet'] and not status['echtlauf_erlaubt']
    assert not status['echtlauf_moeglich'] and status['grund']
    assert status['generator_branch'] == 'main' and status['hauptcheckout']
    assert not (generator / 'aufruf.json').exists()


@pytest.mark.parametrize('eingabe', ['', '2026-Q2', '2026-Q3 ', ' 2026-Q3'])
async def test_bestätigung_exakt(umgebung, monkeypatch, eingabe):
    klient, generator = umgebung
    monkeypatch.setattr(settings, 'steuerpaket_echtlauf_erlaubt', True)
    assert (await starten(klient, 'echtlauf', bestaetigung=eingabe)).status_code == 422
    assert not (generator / 'aufruf.json').exists()


@pytest.mark.parametrize('fall', ['branch', 'worktree', 'kein_git', 'unterordner', 'detached'])
async def test_git_sperre_und_status(umgebung, monkeypatch, tmp_path, fall):
    klient, generator = umgebung
    monkeypatch.setattr(settings, 'steuerpaket_echtlauf_erlaubt', True)
    if fall == 'branch':
        git(generator, 'checkout', '-b', 'testzweig')
    elif fall == 'detached':
        git(generator, 'checkout', '--detach')
    else:
        ziel = generator / 'unterordner' if fall == 'unterordner' else tmp_path / fall
        if fall == 'worktree':
            git(generator, 'worktree', 'add', '-b', 'testzweig', str(ziel))
        else:
            (ziel / 'scripts').mkdir(parents=True)
            (ziel / 'venv/bin').mkdir(parents=True)
            (ziel / 'venv/bin/python3').symlink_to(sys.executable)
            fake_schreiben(ziel)
        monkeypatch.setattr(settings, 'steuerpaket_generator_dir', ziel)
    antwort = await starten(klient, 'echtlauf')
    assert antwort.status_code == 409 and antwort.json()['detail']
    status = (await klient.get(f'{BASIS}/status')).json()
    assert status['generator_eingerichtet'] and not status['echtlauf_moeglich'] and status['grund']
    assert status['hauptcheckout'] == (fall in ('branch', 'detached'))
    assert not (settings.steuerpaket_generator_dir / 'aufruf.json').exists()


@pytest.mark.parametrize('eingerichtet', [None, 'fehlt'])
async def test_ohne_generator_503_vor_freigabe(umgebung, monkeypatch, eingerichtet):
    klient, generator = umgebung
    monkeypatch.setattr(settings, 'steuerpaket_generator_dir', generator / eingerichtet if eingerichtet else None)
    for art in ('probelauf', 'echtlauf'):
        assert (await starten(klient, art)).status_code == 503
    status = (await klient.get(f'{BASIS}/status')).json()
    assert not status['generator_eingerichtet'] and not status['echtlauf_moeglich']
    assert not status['hauptcheckout'] and status['generator_branch'] is None and status['grund']


@pytest.mark.parametrize('code,maschine,ergebnis', [(2, True, 'gate_rot'), (2, False, 'gate_rot'), (1, True, 'fehler'), (0, False, 'ok')])
async def test_exit_codes_bleiben_200(umgebung, code, maschine, ergebnis):
    klient, generator = umgebung
    fake_schreiben(generator, exit_code=code, maschinenzeile=maschine)
    antwort = await starten(klient)
    assert antwort.status_code == 200
    assert antwort.json()['ergebnis'] == ergebnis and antwort.json()['exit_code'] == code
    assert (antwort.json()['kennzahlen'] is not None) == maschine
    assert antwort.json()['ausgabe'][-1] == 'Prüfung abgeschlossen'


@pytest.mark.parametrize('zeitraum,code', [('2026-Q3', 200), ('2026-01', 200), ('2026-13', 422), ('2026-Q5', 422), ('2026-1', 422)])
async def test_zeitraum(umgebung, zeitraum, code):
    klient, _ = umgebung
    assert (await starten(klient, zeitraum=zeitraum)).status_code == code


async def test_probelauf_wartet_auf_paritätssperre(umgebung):
    klient, generator = umgebung
    async with ustva_paritaet._LAUF_LOCK:
        task = asyncio.create_task(starten(klient))
        await asyncio.sleep(0.05)
        assert not task.done() and not (generator / 'aufruf.json').exists()
    assert (await task).status_code == 200


@pytest.mark.parametrize('änderung,code', [('freigabe', 403), ('branch', 409), ('einrichtung', 503)])
async def test_echtlauf_prüft_nach_warten_erneut(umgebung, monkeypatch, änderung, code):
    klient, generator = umgebung
    monkeypatch.setattr(settings, 'steuerpaket_echtlauf_erlaubt', True)
    geprüft = asyncio.Event()
    prüfen = steuerpaket_generator._echtlauf_prüfen

    async def beobachtet(*args):
        await prüfen(*args)
        geprüft.set()

    monkeypatch.setattr(steuerpaket_generator, '_echtlauf_prüfen', beobachtet)
    async with ustva_paritaet._LAUF_LOCK:
        task = asyncio.create_task(starten(klient, 'echtlauf'))
        await asyncio.wait_for(geprüft.wait(), 5)
        if änderung == 'freigabe':
            monkeypatch.setattr(settings, 'steuerpaket_echtlauf_erlaubt', False)
        elif änderung == 'branch':
            git(generator, 'checkout', '-b', 'testzweig')
        else:
            monkeypatch.setattr(settings, 'steuerpaket_generator_dir', None)
    assert (await task).status_code == code
    assert not (generator / 'aufruf.json').exists()


async def test_zeitgrenze_räumt_prozess_und_temp_auf(umgebung, monkeypatch):
    klient, generator = umgebung
    fake_schreiben(generator, pause=20)
    monkeypatch.setattr(ustva_paritaet, 'ZEITGRENZE', 0.3)
    assert (await starten(klient)).status_code == 504
    aufruf = json.loads((generator / 'aufruf.json').read_text())
    assert not Path(aufruf['argumente'][3]).parent.exists()
    with pytest.raises(ProcessLookupError):
        os.kill(aufruf['pid'], 0)


async def test_startfehler_502(umgebung):
    klient, generator = umgebung
    # Symlink ersetzen, niemals das Ziel (den Testinterpreter) verändern.
    python = generator / 'venv/bin/python3'
    python.unlink()
    python.write_text('nicht ausführbar')
    assert (await starten(klient)).status_code == 502


async def test_temp_unter_datenwurzel_gesperrt(umgebung, monkeypatch):
    klient, generator = umgebung
    monkeypatch.setattr(settings, 'datev_data_root', Path('/'))
    assert (await starten(klient)).status_code == 503
    assert not (generator / 'aufruf.json').exists()


def test_freigabe_standard_aus_und_env(monkeypatch):
    monkeypatch.delenv('STEUERPAKET_ECHTLAUF_ERLAUBT', raising=False)
    assert Settings(_env_file=None).steuerpaket_echtlauf_erlaubt is False
    monkeypatch.setenv('STEUERPAKET_ECHTLAUF_ERLAUBT', 'true')
    assert Settings(_env_file=None).steuerpaket_echtlauf_erlaubt is True


async def test_zweiter_echtlauf_wird_abgewiesen(umgebung, monkeypatch):
    klient, generator = umgebung
    monkeypatch.setattr(settings, 'steuerpaket_echtlauf_erlaubt', True)
    fake_schreiben(generator, pause=1)
    erster = asyncio.create_task(starten(klient, 'echtlauf'))
    for _ in range(100):
        if (generator / 'aufruf.json').exists():
            break
        await asyncio.sleep(0.02)
    status = (await klient.get(f'{BASIS}/status')).json()
    assert status['echtlauf_aktiv'] and status['lauf_aktiv']
    assert (await starten(klient, 'echtlauf')).status_code == 409
    assert (await erster).status_code == 200


async def test_abgebrochene_anfrage_beendet_echtlauf_nicht(umgebung, monkeypatch):
    klient, generator = umgebung
    monkeypatch.setattr(settings, 'steuerpaket_echtlauf_erlaubt', True)
    fake_schreiben(generator, pause=0.5)
    anfrage = asyncio.create_task(steuerpaket_generator.echtlauf(ZEITRAUM, ZEITRAUM))
    for _ in range(100):
        if (generator / 'aufruf.json').exists():
            break
        await asyncio.sleep(0.02)
    anfrage.cancel()
    ergebnis = await steuerpaket_generator._ECHTLAUF
    assert ergebnis['ergebnis'] == 'ok' and ergebnis['art'] == 'echtlauf'
    assert not steuerpaket_generator.echtlauf_aktiv()


async def test_verwaiste_dateisperre_sperrt_echtlauf(umgebung, monkeypatch):
    # Simuliert einen Generator, der eine abgestürzte API überlebt hat und die Sperre hält.
    import fcntl
    klient, generator = umgebung
    monkeypatch.setattr(settings, 'steuerpaket_echtlauf_erlaubt', True)
    pfad = steuerpaket_generator._sperrdatei()
    pfad.parent.mkdir(parents=True, exist_ok=True)
    with open(pfad, 'w') as fremd:
        fcntl.flock(fremd, fcntl.LOCK_EX)
        assert (await klient.get(f'{BASIS}/status')).json()['echtlauf_aktiv']
        assert (await starten(klient, 'echtlauf')).status_code == 409
        assert not (generator / 'aufruf.json').exists()
    assert not (await klient.get(f'{BASIS}/status')).json()['echtlauf_aktiv']
    assert (await starten(klient, 'echtlauf')).status_code == 200


async def test_generator_erbt_dateisperre(umgebung, monkeypatch):
    klient, generator = umgebung
    monkeypatch.setattr(settings, 'steuerpaket_echtlauf_erlaubt', True)
    fake_schreiben(generator, pause=0.5)
    lauf = asyncio.create_task(starten(klient, 'echtlauf'))
    for _ in range(100):
        if (generator / 'aufruf.json').exists():
            break
        await asyncio.sleep(0.02)
    assert steuerpaket_generator._sperre_belegt()
    probe = asyncio.create_task(starten(klient))
    await asyncio.sleep(0.1)
    assert not probe.done()   # Probelauf wartet, bis der echte Lauf die Sperre freigibt
    assert (await lauf).status_code == 200
    assert (await probe).status_code == 200
    assert not steuerpaket_generator._sperre_belegt()


async def test_herunterfahren_lässt_echtlauf_mit_sperre_weiterlaufen(umgebung, monkeypatch):
    # Beendet die API (die Aufgabe selbst wird abgebrochen), läuft der Generator zu Ende und
    # hält die Sperre; er schreibt in eine Datei, keine geschlossene Pipe bricht ihn ab.
    klient, generator = umgebung
    monkeypatch.setattr(settings, 'steuerpaket_echtlauf_erlaubt', True)
    fake_schreiben(generator, pause=1)
    anfrage = asyncio.create_task(steuerpaket_generator.echtlauf(ZEITRAUM, ZEITRAUM))
    for _ in range(100):
        if (generator / 'aufruf.json').exists():
            break
        await asyncio.sleep(0.02)
    pid = json.loads((generator / 'aufruf.json').read_text())['pid']
    steuerpaket_generator._ECHTLAUF.cancel()
    with pytest.raises(asyncio.CancelledError):
        await anfrage
    os.kill(pid, 0)                      # Generator lebt weiter
    assert steuerpaket_generator._sperre_belegt()
    for _ in range(150):
        if not steuerpaket_generator._sperre_belegt():
            break
        await asyncio.sleep(0.02)
    assert not steuerpaket_generator._sperre_belegt()
    protokoll = steuerpaket_generator._sperrdatei().with_name('steuerpaket-echtlauf.log')
    assert 'Prüfung abgeschlossen' in protokoll.read_text(encoding='utf-8')


async def test_verwaiste_dateisperre_sperrt_probelauf_und_abgleich(umgebung):
    import fcntl
    klient, generator = umgebung
    pfad = steuerpaket_generator._sperrdatei()
    pfad.parent.mkdir(parents=True, exist_ok=True)
    with open(pfad, 'w') as fremd:
        fcntl.flock(fremd, fcntl.LOCK_EX)
        assert (await starten(klient)).status_code == 409
        assert (await klient.get('/api/ustva-paritaet/2026-07')).status_code == 409
        assert not (generator / 'aufruf.json').exists()
    assert (await starten(klient)).status_code == 200
