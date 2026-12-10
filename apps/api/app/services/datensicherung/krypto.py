"""Versionierter, blockweise authentifizierter AES-256-GCM-Container."""
from __future__ import annotations

import hashlib
import os
import struct
import unicodedata
from typing import BinaryIO

from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b'FYNBAK1\0'
KOPF = struct.Struct('>8sBI8s8s')
KOPF_V2 = struct.Struct('>8sBI8sBBBB16s8s')
KDF_PARAMETER = {'log2N': 17, 'r': 8, 'p': 1}
BLOCKGROESSE = 1024 * 1024
MAX_BLOCKGROESSE = 64 * 1024 * 1024
MAX_BLOECKE = 2 ** 32


class EntschluesselungsFehler(ValueError):
    """Ungültiger, unvollständiger oder nicht authentischer Container."""


class PasswortFehler(ValueError):
    """Passwort erfüllt die Anforderungen nicht."""


def _ableiten(passwort: str, salt: bytes, log2N: int, r: int, p: int) -> bytes:
    if not (14 <= log2N <= 18 and 1 <= r <= 8 and 1 <= p <= 2):
        raise EntschluesselungsFehler('Ungültige scrypt-Parameter.')
    passwort = unicodedata.normalize('NFC', passwort)
    if not passwort.strip():
        raise PasswortFehler('Das Passwort darf nicht nur aus Leerraum bestehen.')
    return Scrypt(salt=salt, length=32, n=2 ** log2N, r=r, p=p).derive(passwort.encode('utf-8'))


def container_art(kopfbytes_oder_datei) -> str:
    if isinstance(kopfbytes_oder_datei, (bytes, bytearray)):
        kopf = kopfbytes_oder_datei[:9]
    elif hasattr(kopfbytes_oder_datei, 'read'):
        quelle = kopfbytes_oder_datei
        position = quelle.tell()
        try:
            kopf = _lesen(quelle, 9)
        finally:
            quelle.seek(position)
    else:
        with open(kopfbytes_oder_datei, 'rb') as quelle:
            kopf = _lesen(quelle, 9)
    if len(kopf) != 9 or kopf[:8] != MAGIC or kopf[8] not in (1, 2):
        raise EntschluesselungsFehler('Ungültige Magic oder unbekannte Container-Version.')
    return 'schluessel' if kopf[8] == 1 else 'passwort'


def neuer_schluessel() -> bytes:
    return os.urandom(32)


def fingerabdruck(schluessel: bytes) -> str:
    if len(schluessel) != 32:
        raise ValueError('Ein Schlüssel muss genau 32 Byte lang sein.')
    return hashlib.sha256(schluessel).digest()[:8].hex()


def _lesen(quelle: BinaryIO, menge: int) -> bytes:
    teile = bytearray()
    while len(teile) < menge:
        teil = quelle.read(menge - len(teile))
        if not teil:
            break
        teile.extend(teil)
    return bytes(teile)


def verschluesseln(quelle: BinaryIO, ziel: BinaryIO, schluessel: bytes | None = None, *,
                   passwort: str | None = None, blockgroesse: int = BLOCKGROESSE,
                   kdf_parameter: dict | None = None) -> None:
    if not 1 <= blockgroesse <= MAX_BLOCKGROESSE:
        raise ValueError('Blockgröße muss zwischen 1 Byte und 64 MiB liegen.')
    if (schluessel is None) == (passwort is None):
        raise ValueError('Genau eines von Schlüssel und Passwort angeben.')
    prefix = os.urandom(8)
    if passwort is not None:
        passwort = unicodedata.normalize('NFC', passwort)
        if len(passwort) < 12:
            raise PasswortFehler('Das Passwort muss mindestens 12 Zeichen lang sein.')
        parameter = KDF_PARAMETER if kdf_parameter is None else kdf_parameter
        salt = os.urandom(16)
        schluessel = _ableiten(passwort, salt, **parameter)
        kopf = KOPF_V2.pack(MAGIC, 2, blockgroesse, prefix, 1,
                            parameter['log2N'], parameter['r'], parameter['p'], salt,
                            bytes.fromhex(fingerabdruck(schluessel)))
    else:
        kopf = KOPF.pack(MAGIC, 1, blockgroesse, prefix, bytes.fromhex(fingerabdruck(schluessel)))
    aes = AESGCM(schluessel)
    ziel.write(kopf)
    block = _lesen(quelle, blockgroesse)
    i = 0
    while True:
        if i >= MAX_BLOECKE:
            raise ValueError('Mehr als 2^32 Blöcke sind nicht zulässig.')
        folge = _lesen(quelle, blockgroesse)
        ende = bytes([not folge])
        nummer = i.to_bytes(4, 'big')
        chiff = aes.encrypt(prefix + nummer, block, kopf + nummer + ende)
        ziel.write(ende + struct.pack('>I', len(chiff)) + chiff)
        if not folge:
            return
        block = folge
        i += 1


def entschluesseln(quelle: BinaryIO, ziel: BinaryIO, schluessel: bytes | None = None, *,
                   passwort: str | None = None) -> None:
    anfang = _lesen(quelle, 9)
    art = container_art(anfang)
    struktur = KOPF if art == 'schluessel' else KOPF_V2
    kopf = anfang + _lesen(quelle, struktur.size - 9)
    if len(kopf) != struktur.size:
        raise EntschluesselungsFehler('Containerkopf fehlt oder ist gekürzt.')
    if art == 'passwort':
        magic, version, groesse, prefix, kdf, log2N, r, p, salt, kennung = struktur.unpack(kopf)
        if kdf != 1:
            raise EntschluesselungsFehler('Unbekannte KDF-Kennung.')
        if passwort is None or schluessel is not None:
            raise EntschluesselungsFehler('Dieser Container benötigt ein Passwort und keinen Schlüssel.')
        schluessel = _ableiten(passwort, salt, log2N, r, p)
        falsch = 'falsches Passwort'
    else:
        magic, version, groesse, prefix, kennung = struktur.unpack(kopf)
        if schluessel is None or passwort is not None:
            raise EntschluesselungsFehler('Dieser Container benötigt einen Schlüssel und kein Passwort.')
        falsch = 'falscher Schlüssel'
    if kennung.hex() != fingerabdruck(schluessel):
        raise EntschluesselungsFehler('Entschlüsselung verweigert: ' + falsch + '.')
    if not 1 <= groesse <= MAX_BLOCKGROESSE:
        raise EntschluesselungsFehler('Ungültige Blockgröße (höchstens 64 MiB).')
    aes = AESGCM(schluessel)
    i = 0
    while True:
        if i >= MAX_BLOECKE:
            raise EntschluesselungsFehler('Mehr als 2^32 Blöcke oder fehlender Endblock.')
        satz = _lesen(quelle, 5)
        if len(satz) != 5:
            raise EntschluesselungsFehler('Fehlender Endblock: Container ist gekürzt.')
        ende, laenge = satz[:1], int.from_bytes(satz[1:], 'big')
        if ende not in (b'\0', b'\1') or not 16 <= laenge <= groesse + 16:
            raise EntschluesselungsFehler('Ungültiger Blockdatensatz.')
        chiff = _lesen(quelle, laenge)
        if len(chiff) != laenge:
            raise EntschluesselungsFehler('Block oder Endblock ist gekürzt.')
        nummer = i.to_bytes(4, 'big')
        try:
            klar = aes.decrypt(prefix + nummer, chiff, kopf + nummer + ende)
        except InvalidTag:
            raise EntschluesselungsFehler('Authentifizierungsfehler: Container wurde verändert.') from None
        if ende == b'\0' and len(klar) != groesse:
            raise EntschluesselungsFehler('Unvollständiger Zwischenblock.')
        ziel.write(klar)
        if ende == b'\1':
            if quelle.read(1):
                raise EntschluesselungsFehler('Unerlaubte Daten nach dem Endblock.')
            return
        i += 1
