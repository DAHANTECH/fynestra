"""Kontrollierter Start des externen Generators, ohne eigene Steuerberechnung."""
from __future__ import annotations

import asyncio
import fcntl
import json
import os
import re
import signal
import tempfile
import time
from collections import deque
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.core.config import settings
from app.services import ustva_paritaet

ZEITRAUM_MUSTER = r'^\d{4}-(0[1-9]|1[0-2]|Q[1-4])$'
GIT_ZEITGRENZE = 5
# Ein echter Lauf legt in Drive ab; ihn nach 15 Minuten abzuschießen hinterließe ein halbes Paket.
ZEITGRENZE_ECHTLAUF = 3600
_PREFIX = '__UVA_GENERATOR__:'
GeneratorFehler = ustva_paritaet.ParitaetFehler
_ECHTLAUF: asyncio.Future | None = None


def _zeitraum_prüfen(zeitraum: str) -> None:
    if not re.fullmatch(ZEITRAUM_MUSTER, zeitraum):
        raise GeneratorFehler(422, 'Ungültiger Zeitraum')


def _einrichtung_prüfen() -> None:
    if not ustva_paritaet.generator_eingerichtet():
        raise GeneratorFehler(503, 'Steuerpaket-Generator nicht eingerichtet')


async def _git(ordner: Path, *argumente: str) -> str:
    # Geerbte Git-Overrides dürfen nicht einen anderen Checkout als sicher ausweisen.
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    try:
        prozess = await asyncio.create_subprocess_exec(
            'git', 'rev-parse', *argumente, cwd=ordner, env=env,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        raise GeneratorFehler(409, 'Git-Prüfung des Generators nicht verfügbar') from None
    try:
        try:
            ausgabe, _ = await asyncio.wait_for(prozess.communicate(), GIT_ZEITGRENZE)
        except asyncio.TimeoutError:
            raise GeneratorFehler(409, 'Zeitgrenze der Git-Prüfung überschritten') from None
        if prozess.returncode != 0:
            raise GeneratorFehler(409, 'Generator-Ordner ist kein prüfbarer Git-Checkout')
        return ausgabe.decode('utf-8', errors='replace').strip()
    finally:
        try:
            os.killpg(prozess.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await prozess.communicate()


async def _checkout() -> tuple[str | None, bool, str | None]:
    ordner = settings.steuerpaket_generator_dir
    if ordner is None:
        return None, False, 'Steuerpaket-Generator nicht eingerichtet'
    ordner = ordner.resolve()
    try:
        git_dir = await _git(ordner, '--git-dir')
        branch = await _git(ordner, '--abbrev-ref', 'HEAD')
    except GeneratorFehler as fehler:
        return None, False, fehler.detail
    hauptcheckout = git_dir in ('.git', str(ordner / '.git')) and (ordner / '.git').is_dir()
    if not hauptcheckout:
        return branch, False, 'Generator muss im Git-Hauptcheckout liegen, nicht in einem verknüpften Worktree'
    if branch != 'main':
        return branch, True, 'Generator muss auf Branch main stehen'
    return branch, True, None


async def status() -> dict:
    eingerichtet = ustva_paritaet.generator_eingerichtet()
    erlaubt = settings.steuerpaket_echtlauf_erlaubt
    branch, hauptcheckout, git_grund = await _checkout() if eingerichtet else (None, False, None)
    grund = ('Steuerpaket-Generator nicht eingerichtet' if not eingerichtet else
             'Echtlauf ist technisch nicht freigeschaltet' if not erlaubt else git_grund)
    return {'generator_eingerichtet': eingerichtet, 'echtlauf_erlaubt': erlaubt,
            'generator_branch': branch, 'hauptcheckout': hauptcheckout,
            'echtlauf_moeglich': grund is None, 'grund': grund,
            'lauf_aktiv': ustva_paritaet._LAUF_LOCK.locked(), 'echtlauf_aktiv': echtlauf_aktiv()}


async def _echtlauf_prüfen(zeitraum: str, bestaetigung: str) -> None:
    _einrichtung_prüfen()
    if not settings.steuerpaket_echtlauf_erlaubt:
        raise GeneratorFehler(403, 'Echtlauf ist technisch nicht freigeschaltet')
    if bestaetigung != zeitraum:
        raise GeneratorFehler(422, 'Bestätigung muss exakt dem Zeitraum entsprechen')
    _, _, grund = await _checkout()
    if grund:
        raise GeneratorFehler(409, grund)


def _kennzahlen(maschinenzeilen: list[str], zeitraum: str) -> dict[str, str | None] | None:
    if len(maschinenzeilen) != 1:
        return None
    try:
        daten = json.loads(maschinenzeilen[0], parse_float=Decimal, parse_int=Decimal)
        if not isinstance(daten, dict) or daten.get('monat') != zeitraum:
            return None
        werte = daten.get('kennzahlen')
        if not isinstance(werte, dict):
            return None
        result = {}
        for kz, wert in werte.items():
            if not re.fullmatch(r'[0-9]+', kz) or isinstance(wert, bool):
                return None
            if wert is None:   # Kennzahl ohne Wert gehört zum Generatorvertrag (wie im Abgleich)
                result[kz] = None
                continue
            betrag = Decimal(str(wert))
            if not betrag.is_finite():
                return None
            result[kz] = format(betrag, 'f')
        return result
    except (ValueError, InvalidOperation):
        return None


def _ergebnis(zeitraum: str, art: str, code: int, maschinenzeilen: list[str],
              ausgabe: list[str], start: float) -> dict:
    return {'zeitraum': zeitraum, 'art': art, 'exit_code': code,
            'ergebnis': 'ok' if code == 0 else
            'gate_rot' if code == ustva_paritaet.GATE_ROT else 'fehler',
            'kennzahlen': _kennzahlen(maschinenzeilen, zeitraum),
            'ausgabe': ausgabe, 'dauer_s': time.monotonic() - start}


async def _generator_echt(zeitraum: str, sperre_fd: int, protokoll: Path) -> dict:
    """Echter Lauf: Ausgabe in eine Datei statt in eine Pipe. Endet die API (Neustart,
    Herunterfahren, Abbruch), läuft der Generator mit geerbter Sperre zu Ende, statt an
    einer geschlossenen Pipe oder einem Kill mitten in der Drive-Ablage abzubrechen."""
    ordner = settings.steuerpaket_generator_dir.resolve()
    start = time.monotonic()
    try:
        with open(protokoll, 'wb') as ausgabe:
            prozess = await asyncio.create_subprocess_exec(
                str(ordner / 'venv/bin/python3'), 'scripts/steuerpaket_de.py', '--zeitraum', zeitraum,
                cwd=ordner, env={**os.environ, 'DATEV_DATA_ROOT': str(settings.datev_data_root)},
                stdout=ausgabe, stderr=asyncio.subprocess.STDOUT, stdin=asyncio.subprocess.DEVNULL,
                start_new_session=True, pass_fds=(sperre_fd,),
            )
    except OSError:
        raise GeneratorFehler(502, 'Generator konnte nicht gestartet werden') from None
    try:
        await asyncio.wait_for(prozess.wait(), timeout=ZEITGRENZE_ECHTLAUF)
    except asyncio.TimeoutError:
        try:
            os.killpg(prozess.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await prozess.wait()
        raise GeneratorFehler(504, 'Zeitgrenze des Generators überschritten') from None
    zeilen = protokoll.read_text(encoding='utf-8', errors='replace').splitlines()
    maschinenzeilen = [z[len(_PREFIX):] for z in zeilen if z.startswith(_PREFIX)][:2]
    return _ergebnis(zeitraum, 'echtlauf', prozess.returncode, maschinenzeilen,
                     [z[:500] for z in zeilen[-60:]], start)


async def _generator(zeitraum: str, ziel: Path) -> dict:
    ordner = settings.steuerpaket_generator_dir.resolve()
    argumente = ['--zeitraum', zeitraum, '--paket-ziel', str(ziel)]
    ende: deque[str] = deque(maxlen=60)
    maschinenzeilen: list[str] = []
    start = time.monotonic()
    try:
        prozess = await asyncio.create_subprocess_exec(
            str(ordner / 'venv/bin/python3'), 'scripts/steuerpaket_de.py', *argumente,
            cwd=ordner, env={**os.environ, 'DATEV_DATA_ROOT': str(settings.datev_data_root)},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            limit=4 * 1024 * 1024, start_new_session=True,
        )
    except OSError:
        raise GeneratorFehler(502, 'Generator konnte nicht gestartet werden') from None

    async def lesen() -> None:
        async for roh in prozess.stdout:
            zeile = roh.decode('utf-8', errors='replace').rstrip('\r\n')
            ende.append(zeile[:500])
            if zeile.startswith(_PREFIX) and len(maschinenzeilen) < 2:
                maschinenzeilen.append(zeile[len(_PREFIX):])
        await prozess.wait()

    try:
        try:
            await asyncio.wait_for(lesen(), timeout=ustva_paritaet.ZEITGRENZE)
        except asyncio.TimeoutError:
            raise GeneratorFehler(504, 'Zeitgrenze des Generators überschritten') from None
        except ValueError:
            raise GeneratorFehler(502, 'Generatorausgabe unlesbar') from None
        return _ergebnis(zeitraum, 'probelauf', prozess.returncode, maschinenzeilen, list(ende), start)
    finally:
        try:
            os.killpg(prozess.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await prozess.communicate()


async def _probelauf(zeitraum: str) -> dict:
    _zeitraum_prüfen(zeitraum)
    _einrichtung_prüfen()
    async with ustva_paritaet._LAUF_LOCK:
        _einrichtung_prüfen()
        with tempfile.TemporaryDirectory(prefix='steuerpaket-probelauf-') as temp:
            ziel = Path(temp) / zeitraum
            if ziel.resolve().is_relative_to(settings.datev_data_root.resolve()):
                raise GeneratorFehler(503, 'Kein unabhängiger temporärer Paketordner verfügbar')
            return await _generator(zeitraum, ziel)


def _sperrdatei() -> Path:
    return settings.data_dir / settings.app_env / 'steuerpaket-echtlauf.lock'


def _sperre_belegt() -> bool:
    """Prozessübergreifend: hält ein (auch verwaister) Generator die Echtlauf-Sperre?"""
    pfad = _sperrdatei()
    if not pfad.exists():
        return False
    try:
        with open(pfad, 'a') as datei:
            fcntl.flock(datei, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(datei, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True
    except OSError:
        return True


async def _echtlauf_ausführen(zeitraum: str, bestaetigung: str) -> dict:
    async with ustva_paritaet._LAUF_LOCK:
        await _echtlauf_prüfen(zeitraum, bestaetigung)
        pfad = _sperrdatei()
        pfad.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(pfad, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise GeneratorFehler(409, 'Ein echter Steuerpaket-Lauf läuft bereits') from None
            # Der Generator erbt die Sperre: stirbt die API (Neustart, Absturz), hält er sie
            # weiter, und kein zweiter echter Lauf startet parallel.
            return await _generator_echt(zeitraum, fd, pfad.with_name('steuerpaket-echtlauf.log'))
        finally:
            os.close(fd)


def echtlauf_aktiv() -> bool:
    return (_ECHTLAUF is not None and not _ECHTLAUF.done()) or _sperre_belegt()


async def probelauf(zeitraum: str) -> dict:
    return await _probelauf(zeitraum)


async def echtlauf(zeitraum: str, bestaetigung: str) -> dict:
    global _ECHTLAUF
    _zeitraum_prüfen(zeitraum)
    await _echtlauf_prüfen(zeitraum, bestaetigung)
    # Kein zweiter echter Lauf in der Warteschlange: er würde das Paket ein zweites Mal ablegen.
    if echtlauf_aktiv():
        raise GeneratorFehler(409, 'Ein echter Steuerpaket-Lauf läuft bereits')
    _ECHTLAUF = asyncio.ensure_future(_echtlauf_ausführen(zeitraum, bestaetigung))
    # Bricht die Anfrage ab (Seite verlassen), läuft der Generator zu Ende, statt mitten in
    # der Drive-Ablage beendet zu werden. Die Sperre hält dabei die Aufgabe selbst.
    return await asyncio.shield(_ECHTLAUF)
