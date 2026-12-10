"""Schlüsseldatei oder macOS-Schlüsselbund; Geheimnisse bleiben aus argv und Ausgaben."""
from __future__ import annotations

import base64
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from typing import Protocol

from .krypto import neuer_schluessel


class SchluesselAblage(Protocol):
    def laden(self) -> bytes | None: ...
    def anlegen(self) -> bytes: ...
    def beschreibung(self) -> str: ...


def _dekodieren(text: str) -> bytes:
    try:
        # Die Kopie aus schluessel-nach-ziel beginnt mit einer Kopfzeile; sie wird übersprungen.
        zeilen = [z.strip() for z in text.splitlines()
                  if z.strip() and z.strip() != 'FYNESTRA-Datensicherungsschluessel v1']
        if len(zeilen) != 1:
            raise ValueError()
        wert = base64.b64decode(zeilen[0], altchars=b'-_', validate=True)
        if len(wert) == 32:
            return wert
    except (ValueError, UnicodeError):
        pass
    raise ValueError('Schlüsselablage enthält keinen gültigen 32-Byte-Schlüssel.')


class DateiAblage:
    def __init__(self, pfad: Path | str):
        self.pfad = Path(pfad).expanduser()
        if not self.pfad.is_absolute():
            raise ValueError('Schlüsseldatei benötigt einen absoluten Pfad.')

    def beschreibung(self) -> str:
        return 'Schlüsseldatei'

    def laden(self) -> bytes | None:
        try:
            fd = os.open(self.pfad, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, 'r', encoding='ascii') as datei:
            info = os.fstat(datei.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                raise ValueError('Schlüsseldatei muss eine reguläre Datei mit Rechten 0600 sein.')
            return _dekodieren(datei.read(1024))

    def anlegen(self) -> bytes:
        schluessel = neuer_schluessel()
        try:
            fd = os.open(self.pfad, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            raise ValueError('Schlüssel existiert bereits; Überschreiben verweigert.') from None
        try:
            with os.fdopen(fd, 'wb') as datei:
                datei.write(base64.urlsafe_b64encode(schluessel) + b'\n')
                datei.flush()
                os.fsync(datei.fileno())
        except BaseException:
            self.pfad.unlink(missing_ok=True)
            raise
        return schluessel


class SchluesselbundAblage:
    def __init__(self, dienst: str, konto: str = 'fynestra'):
        if not all(re.fullmatch(r'[A-Za-z0-9._-]+', v) for v in (dienst, konto)):
            raise ValueError('Dienst und Konto dürfen nur Buchstaben, Ziffern, Punkt, _ und - enthalten.')
        self.dienst, self.konto = dienst, konto

    def beschreibung(self) -> str:
        return 'macOS-Schlüsselbund'

    def _aufruf(self, argumente, **kwargs):
        try:
            return subprocess.run(['/usr/bin/security', *argumente], check=False,
                                  capture_output=True, text=True, timeout=120, **kwargs)
        except subprocess.TimeoutExpired:
            raise ValueError('macOS-Schlüsselbund: Zeitüberschreitung.') from None
        except OSError:
            raise ValueError('macOS-Schlüsselbund ist nicht verfügbar; file:<pfad> verwenden.') from None

    def laden(self) -> bytes | None:
        ergebnis = self._aufruf(['find-generic-password', '-s', self.dienst, '-a', self.konto, '-w'])
        if ergebnis.returncode == 44:
            return None
        if ergebnis.returncode:
            raise ValueError('Schlüsselbund konnte nicht gelesen werden.')
        return _dekodieren(ergebnis.stdout)

    def anlegen(self) -> bytes:
        if self.laden() is not None:
            raise ValueError('Schlüssel existiert bereits; Überschreiben verweigert.')
        schluessel = neuer_schluessel()
        geheim = base64.urlsafe_b64encode(schluessel).decode('ascii')
        ergebnis = self._aufruf(['-i'], input=(
            f'add-generic-password -s {self.dienst} -a {self.konto} -w "{geheim}"\n'))
        if ergebnis.returncode or self.laden() != schluessel:
            raise ValueError('Anlegen im Schlüsselbund konnte nicht bestätigt werden.')
        return schluessel


def ablage_aus_einstellung(text: str) -> SchluesselAblage:
    if not text:
        if sys.platform != 'darwin':
            raise ValueError('FYNESTRA_BACKUP_KEY fehlt; file:<pfad> konfigurieren.')
        text = 'keychain:fynestra-datensicherung'
    art, trennung, wert = text.partition(':')
    if not trennung or not wert:
        raise ValueError('Schlüsselablage muss keychain:<dienst> oder file:<pfad> sein.')
    if art == 'file':
        return DateiAblage(wert)
    if art == 'keychain':
        return SchluesselbundAblage(wert)
    raise ValueError('Unbekannte Schlüsselablage; keychain:<dienst> oder file:<pfad> verwenden.')
