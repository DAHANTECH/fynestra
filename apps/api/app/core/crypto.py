"""Lokale Verschluesselung fuer API-Credentials (Fernet, symmetrisch).

Der Master-Schluessel liegt lokal neben der DB
(`FYNESTRA_DATA_DIR/<env>/secret.key`), wird beim ersten Bedarf generiert
(Dateirechte 0600) und liegt ausserhalb des Repos. Zweck:
- kein API-Key im Klartext in der DB,
- nichts davon kann ins Repo gelangen.
Fuer ein lokal-first Single-User-System ist das der angemessene Schutz (es ist
kein Schutz gegen einen Angreifer mit Vollzugriff auf die Platte - das waere nur
ueber ein vom Nutzer eingegebenes Master-Passwort moeglich, bewusst nicht gefordert).
"""
from __future__ import annotations

import os
import stat
import time
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


def _key_path() -> Path:
    # Neben der aktiven DB (env-spezifisch).
    return settings.db_path.parent / 'secret.key'


def _load_or_create_key() -> bytes:
    path = _key_path()
    if path.exists():
        return path.read_bytes()
    path.parent.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key()
    # Atomar + race-sicher: exklusiv anlegen, direkt mit 0600. Verliert ein paralleler
    # Prozess das Rennen (FileExistsError), lesen wir dessen Key statt zu ueberschreiben -
    # so wird ein bereits zum Verschluesseln genutzter Key nie verworfen.
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, stat.S_IRUSR | stat.S_IWUSR)
        try:
            os.write(fd, key)
        finally:
            os.close(fd)
        return key
    except FileExistsError:
        # Paralleler First-Use: der Gewinner schreibt noch. Kurz auf eine nicht-leere
        # Datei warten (winziges Fenster zwischen O_EXCL-create und write), statt einen
        # leeren/unvollstaendigen Key zu lesen.
        for _ in range(50):
            data = path.read_bytes()
            if data:
                return data
            time.sleep(0.01)
        return path.read_bytes()


def _fernet() -> Fernet:
    return Fernet(_load_or_create_key())


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode('utf-8')).decode('ascii')


def decrypt(token: str) -> str | None:
    """Entschluesselt; gibt None, wenn der Token nicht zum aktuellen Master-Key passt
    (z.B. Key-Datei verloren/neu generiert) - dann muss der Nutzer den Key neu eingeben."""
    try:
        return _fernet().decrypt(token.encode('ascii')).decode('utf-8')
    except (InvalidToken, ValueError):
        return None
