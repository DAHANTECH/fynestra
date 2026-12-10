"""MEGAcmd ohne Shell und ein ausschließlich lokales Testziel."""
from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tempfile
from typing import Protocol

from .aufbewahrung import zeitpunkt


def pruefe_pfad(pfad: str) -> str:
    if (not isinstance(pfad, str) or not pfad.startswith('/')
            or any(t in ('', '.', '..') for t in pfad[1:].split('/'))
            or any(c in pfad for c in '\\*?[]\0\n\r')):
        raise ValueError('Entfernter Pfad muss absolut sein, ohne leere Segmente, .. oder Suchmuster.')
    return pfad


def ziel_ordner(ziel: str | None) -> str:
    if not ziel:
        raise ValueError('Entferntes Ziel fehlt: FYNESTRA_BACKUP_REMOTE_DIR oder --ziel angeben.')
    return pruefe_pfad(ziel)


class EntferntesZiel(Protocol):
    def liste(self, ordner: str) -> dict[str, int]: ...
    def hochladen(self, lokal: Path, entfernter_pfad: str) -> None: ...
    def verschieben(self, von: str, nach: str) -> None: ...
    def loeschen(self, entfernter_pfad: str) -> None: ...
    def herunterladen(self, entfernter_pfad: str, lokaler_ordner: Path) -> Path: ...
    def existiert(self, pfad: str) -> bool: ...


class MegaCmd:
    @staticmethod
    def parse_liste(text: str) -> dict[str, int]:
        dateien = {}
        for zeile in text.splitlines():
            treffer = re.fullmatch(r'\s*(\S+)\s+\d+\s+(\d+)\s+\S+\s+\d{2}:\d{2}:\d{2}\s+(.+)', zeile)
            if treffer and treffer[1].startswith('-'):
                name = treffer[3]
                if '/' not in name and name not in ('.', '..'):
                    if name in dateien:
                        if zeitpunkt(name) or name.endswith('.teil') and zeitpunkt(name[:-5]):
                            raise ValueError('MEGA enthält doppelte Dateinamen; eindeutigen Zielordner verwenden.')
                        continue
                    dateien[name] = int(treffer[2])
        return dateien

    def _aufruf(self, befehl: str, *argumente: str, fehlt_erlaubt=False, erlaubt=()):
        basis = os.environ.get('FYNESTRA_MEGACMD_DIR')
        programm = str(Path(basis) / ('mega-' + befehl)) if basis else 'mega-' + befehl
        try:
            ergebnis = subprocess.run([programm, *argumente], check=False,
                                      capture_output=True, text=True, timeout=3600 if befehl in ('put', 'get') else 120)
        except subprocess.TimeoutExpired:
            raise ValueError(f'MEGAcmd mega-{befehl}: Zeitüberschreitung.') from None
        except OSError:
            raise ValueError(f'MEGAcmd-Programm mega-{befehl} ist nicht verfügbar.') from None
        if fehlt_erlaubt and ergebnis.returncode == 53:
            return None
        if ergebnis.returncode and ergebnis.returncode not in erlaubt:
            # Die Programme können private Inhalte ausgeben: keine Roh-Ausgabe weiterreichen.
            raise ValueError(f'MEGAcmd mega-{befehl} fehlgeschlagen (Exit {ergebnis.returncode}).')
        return ergebnis

    def liste(self, ordner: str) -> dict[str, int]:
        ergebnis = self._aufruf('ls', '-l', pruefe_pfad(ordner), fehlt_erlaubt=True)
        return {} if ergebnis is None else self.parse_liste(ergebnis.stdout)

    def hochladen(self, lokal: Path, entfernter_pfad: str) -> None:
        pfad = PurePosixPath(pruefe_pfad(entfernter_pfad))
        # Exit 54: Ordner existiert bereits.
        self._aufruf('mkdir', '-p', str(pfad.parent), erlaubt=(54,))
        # put -c erwartet einen Ordner, keinen neuen Dateinamen.
        lokal = Path(lokal)
        if lokal.name == pfad.name:
            self._aufruf('put', '-c', str(lokal.resolve()), str(pfad.parent))
            return
        with tempfile.TemporaryDirectory(prefix='.mega-upload-', dir=lokal.parent) as tmp:
            kopie = Path(tmp) / pfad.name
            try:
                os.link(lokal, kopie)
            except OSError:
                shutil.copyfile(lokal, kopie)
                kopie.chmod(0o600)
            self._aufruf('put', '-c', str(kopie.resolve()), str(pfad.parent))

    def verschieben(self, von: str, nach: str) -> None:
        self._aufruf('mv', pruefe_pfad(von), pruefe_pfad(nach))

    def loeschen(self, entfernter_pfad: str) -> None:
        self._aufruf('rm', pruefe_pfad(entfernter_pfad))

    def herunterladen(self, entfernter_pfad: str, lokaler_ordner: Path) -> Path:
        pfad = PurePosixPath(pruefe_pfad(entfernter_pfad))
        lokaler_ordner.mkdir(mode=0o700, parents=True, exist_ok=True)
        ziel = lokaler_ordner / pfad.name
        if ziel.exists() or ziel.is_symlink():
            raise ValueError('Downloadziel existiert bereits.')
        self._aufruf('get', str(pfad), str(lokaler_ordner.resolve()))
        if not ziel.is_file() or ziel.is_symlink():
            raise ValueError('MEGAcmd hat keine reguläre Downloaddatei erzeugt.')
        ziel.chmod(0o600)
        return ziel

    def existiert(self, pfad: str) -> bool:
        return self._aufruf('ls', '-l', pruefe_pfad(pfad), fehlt_erlaubt=True) is not None


class OrdnerZiel:
    def __init__(self, wurzel: Path):
        self.wurzel = Path(wurzel).resolve()

    def _pfad(self, text: str) -> Path:
        pfad = self.wurzel / pruefe_pfad(text)[1:]
        if not pfad.resolve().is_relative_to(self.wurzel):
            raise ValueError('Entfernter Pfad verlässt den Testordner.')
        for teil in [pfad, *pfad.parents]:
            if teil == self.wurzel:
                break
            if teil.is_symlink():
                raise ValueError('Symlink im Testziel ist nicht zulässig.')
        return pfad

    def liste(self, ordner: str) -> dict[str, int]:
        pfad = self._pfad(ordner)
        if not pfad.exists():
            return {}
        return {p.name: p.stat().st_size for p in pfad.iterdir() if p.is_file() and not p.is_symlink()}

    def hochladen(self, lokal: Path, entfernter_pfad: str) -> None:
        ziel = self._pfad(entfernter_pfad)
        ziel.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with Path(lokal).open('rb') as quelle, ziel.open('xb') as ausgang:
            shutil.copyfileobj(quelle, ausgang)
        ziel.chmod(0o600)

    def verschieben(self, von: str, nach: str) -> None:
        ziel = self._pfad(nach)
        if ziel.exists():
            raise ValueError('Entfernte Zieldatei existiert bereits.')
        self._pfad(von).rename(ziel)

    def loeschen(self, entfernter_pfad: str) -> None:
        self._pfad(entfernter_pfad).unlink()

    def herunterladen(self, entfernter_pfad: str, lokaler_ordner: Path) -> Path:
        quelle = self._pfad(entfernter_pfad)
        lokaler_ordner.mkdir(parents=True, mode=0o700, exist_ok=True)
        ziel = lokaler_ordner / quelle.name
        with quelle.open('rb') as eingang, ziel.open('xb') as ausgang:
            shutil.copyfileobj(eingang, ausgang)
        ziel.chmod(0o600)
        return ziel

    def existiert(self, pfad: str) -> bool:
        return self._pfad(pfad).exists()
