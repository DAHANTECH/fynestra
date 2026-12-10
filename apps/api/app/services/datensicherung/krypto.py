"""Versionierter, blockweise authentifizierter AES-256-GCM-Container."""
from __future__ import annotations

import hashlib
import os
import struct
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b'FYNBAK1\0'
KOPF = struct.Struct('>8sBI8s8s')
BLOCKGROESSE = 1024 * 1024
MAX_BLOCKGROESSE = 64 * 1024 * 1024
MAX_BLOECKE = 2 ** 32


class EntschluesselungsFehler(ValueError):
    """Ungültiger, unvollständiger oder nicht authentischer Container."""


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


def verschluesseln(quelle: BinaryIO, ziel: BinaryIO, schluessel: bytes,
                   blockgroesse: int = BLOCKGROESSE) -> None:
    if not 1 <= blockgroesse <= MAX_BLOCKGROESSE:
        raise ValueError('Blockgröße muss zwischen 1 Byte und 64 MiB liegen.')
    prefix = os.urandom(8)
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


def entschluesseln(quelle: BinaryIO, ziel: BinaryIO, schluessel: bytes) -> None:
    kopf = _lesen(quelle, KOPF.size)
    if len(kopf) != KOPF.size:
        raise EntschluesselungsFehler('Containerkopf fehlt oder ist gekürzt.')
    magic, version, groesse, prefix, kennung = KOPF.unpack(kopf)
    if magic != MAGIC or version != 1:
        raise EntschluesselungsFehler('Ungültige Magic oder unbekannte Container-Version.')
    if kennung.hex() != fingerabdruck(schluessel):
        raise EntschluesselungsFehler('Entschlüsselung verweigert: falscher Schlüssel.')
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
