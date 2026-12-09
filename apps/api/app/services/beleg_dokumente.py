"""Belegprüffälle zu lokalen PDFs auflösen.

Dublettenfälle liefern den Originaldateinamen über die GUID im DATEV-Belegexport;
fachliche Fälle liefern ihn in `dateien_json`. Das Belegmanifest der Arbeitsliste
ordnet den Namen einer lokalen Datei zu. Fehlende Dateien werden als nicht
auffindbar gemeldet. Der Client erhält nur laufende Nummern; Pfade werden
serverseitig aus Manifest und Datenbank bestimmt, niemals aus Client-Pfaden.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

import aiosqlite

from app.core.config import settings
from app.services.beleg_pruefung import normalisiere_guid
from app.services.datev_root_import import BELEGZEILE_VORRANG_SQL

# Nur diese Endungen werden ausgeliefert - das Manifest enthält ausschliesslich
# Belegdateien, aber die Route soll auch bei einem manipulierten Manifest nie
# beliebige Dateitypen streamen.
_ERLAUBTE_ENDUNGEN = {'.pdf', '.jpg', '.jpeg', '.png', '.tif', '.tiff', '.gif', '.webp'}

_MEDIENTYPEN = {
    '.pdf': 'application/pdf', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
    '.png': 'image/png', '.tif': 'image/tiff', '.tiff': 'image/tiff',
    '.gif': 'image/gif', '.webp': 'image/webp',
}


@dataclass(frozen=True)
class Dokument:
    nr: int
    datei: str
    guid: str | None
    vorhanden: bool


def medientyp(datei: str) -> str:
    return _MEDIENTYPEN.get(Path(datei).suffix.lower(), 'application/octet-stream')


def _normalisiere_dateiname(name: str) -> str:
    """Wörtlich 8766s `_norm_name`: DATEV verändert Dateinamen beim Upload
    (Komma -> Unterstrich, ' Kopie'-Suffix, Umlaute) und hängt beim Export
    einen Hash+Zeitstempel an - für den Abgleich zählt nur der
    alphanumerische Kern ohne diese Artefakte."""
    ohne_export = re.sub(r'_[0-9A-Fa-f]{32}_\d{4}-\d{2}-\d{2}T[\d_]*', '', name or '')
    kern = re.sub(r'[^a-z0-9]', '', ohne_export.lower())
    return re.sub(r'(kopie|pdf)$', '', re.sub(r'pdf$', '', kern))


# Manifest-Cache je (Pfad, mtime): NUR die Kandidaten-Mengen (Name -> Pfade),
# NICHT die aufgelöste Wahl. Die Existenzprüfung läuft bei JEDER Auflösung
# frisch - taucht nach dem ersten Abruf eine zweite gleichnamige Datei im
# Drive-Spiegel auf (mtime des Manifests unverändert), wird der Name sofort
# mehrdeutig statt weiter den früher eindeutigen Pfad auszuliefern
# (Codex-Fund P1, Paritäts-Review Runde 2).
_manifest_cache: dict[tuple[str, float], tuple[dict[str, frozenset[str]], dict[str, frozenset[str]]]] = {}


def _lade_kandidaten() -> tuple[dict[str, frozenset[str]], dict[str, frozenset[str]]]:
    """(exakter Name -> Pfade, normalisierter Name -> Pfade). Leer, wenn das
    Manifest fehlt oder strukturell kaputt ist (anderes System) - die
    Dokumentanzeige meldet dann alle Dateien als nicht auffindbar, ohne
    Fehler. Strukturprüfung VOR jedem .get: syntaktisch gültiges, aber
    nicht-objektförmiges JSON ([] / null / "x") darf die Routen nicht mit 500
    abbrechen lassen (Codex-Fund, Paritäts-Review Runde 1)."""
    pfad = settings.datev_manifest_pfad
    try:
        mtime = pfad.stat().st_mtime
    except OSError:
        return {}, {}
    cache_schlüssel = (str(pfad), mtime)
    im_cache = _manifest_cache.get(cache_schlüssel)
    if im_cache is not None:
        return im_cache
    try:
        roh = pfad.read_text(encoding='utf-8')
        daten = json.loads(roh.split('=', 1)[1].rstrip().rstrip(';'))
        eintraege = daten.get('entries') if isinstance(daten, dict) else None
        if not isinstance(eintraege, list):
            return {}, {}
        exakt: dict[str, set[str]] = {}
        normiert: dict[str, set[str]] = {}
        for eintrag in eintraege:
            if not isinstance(eintrag, dict):
                continue
            name, ziel = eintrag.get('fileName'), eintrag.get('path')
            if not isinstance(name, str) or not isinstance(ziel, str) or not name or not ziel:
                continue
            exakt.setdefault(name, set()).add(ziel)
            normiert.setdefault(_normalisiere_dateiname(name), set()).add(ziel)
    except (OSError, json.JSONDecodeError, IndexError):
        return {}, {}
    ergebnis = (
        {n: frozenset(p) for n, p in exakt.items()},
        {n: frozenset(p) for n, p in normiert.items()},
    )
    _manifest_cache.clear()
    _manifest_cache[cache_schlüssel] = ergebnis
    return ergebnis


# Hash-Cache je (Pfad, Grösse, mtime) - Kopien-Vergleiche laufen je Fallwechsel
# erneut, der Dateiinhalt ändert sich in der Belegdatenbank aber praktisch nie.
_hash_cache: dict[tuple[str, int, float], str] = {}


def _datei_hash(pfad: str) -> str | None:
    """SHA-256-Inhalts-Hash eines Kandidaten (kollisionsresistent - auf dem
    Vergleich fusst eine Löschentscheidung, MD5 wäre konstruierbar gleich;
    Codex-Fund, Paritäts-Review Runde 4) - None, wenn die Datei nicht lesbar ist
    (dann gilt der Name als nicht sicher auflösbar)."""
    try:
        stat = Path(pfad).stat()
        cache_schlüssel = (pfad, stat.st_size, stat.st_mtime)
        im_cache = _hash_cache.get(cache_schlüssel)
        if im_cache is not None:
            return im_cache
        wert = hashlib.sha256(Path(pfad).read_bytes()).hexdigest()
    except OSError:
        return None
    _hash_cache[cache_schlüssel] = wert
    return wert


def _aufloese_dateiname(datei: str) -> Path | None:
    """Dateiname -> eindeutiger, existierender Pfad - oder None.

    Zwei Stufen wie 8766: erst der exakte Manifest-Name, dann der
    normalisierte Kern (DATEV schreibt z.B. '25_00-EUR' statt '25,00-EUR' in
    die Herkunft - der exakte Abgleich würde die eindeutig vorhandene Datei
    verfehlen; Codex-Fund, Paritäts-Review Runde 2). In BEIDEN Stufen gilt
    dieselbe Regel: nur GENAU EIN existierender Kandidat wird aufgelöst -
    die GUID-Auflösung kennt nur den Namen, bei zwei existierenden
    verschiedenen Dateien ist nicht entscheidbar, welche zum Beleg gehört,
    und unter einer GUID darf nie der falsche Beleg erscheinen (darauf fusst
    eine Löschentscheidung)."""
    if not datei:
        return None
    exakt, normiert = _lade_kandidaten()
    for kandidaten in (exakt.get(datei), normiert.get(_normalisiere_dateiname(datei))):
        if not kandidaten:
            continue
        # Existenz je Kandidat FRISCH prüfen (nicht cachen): die Belegdatenbank
        # führt denselben Beleg legitim als viele KOPIEN (Backup-/Upload-
        # Ordner, real bis zu 11x derselbe Name). Mehrere existierende
        # Kandidaten lösen nur auf, wenn sie INHALTLICH identisch sind
        # (Hash-Vergleich) - die blosse Dateigrösse war kein ausreichender
        # Identitätsnachweis, zwei verschiedene PDFs können zufällig gleich
        # gross sein, und auf der Anzeige fusst eine Löschentscheidung
        # (Codex-Fund P1, Paritäts-Review Runde 3). Ungleicher Inhalt =
        # echt mehrdeutig -> nicht auflösen.
        existierende: list[str] = []
        for p in kandidaten:
            try:
                if Path(p).is_file():
                    existierende.append(p)
            except OSError:
                continue
        if not existierende:
            continue  # nächste Stufe versuchen
        if len(existierende) > 1:
            hashes = {_datei_hash(p) for p in existierende}
            if None in hashes or len(hashes) > 1:
                return None  # echt mehrdeutig - NICHT auf die unschärfere Stufe ausweichen
        ziel = Path(sorted(existierende)[0])
        if ziel.suffix.lower() in _ERLAUBTE_ENDUNGEN:
            return ziel
        return None
    return None


async def _guid_zu_dateiname(db: aiosqlite.Connection, guids: list[str]) -> dict[str, str]:
    """Normalisierte GUID -> Original-Dateiname (Herkunft) für genau die
    angefragten GUIDs - kein Volltabellen-Cache, ein Fall hat 1-3 Belege."""
    if not guids:
        return {}
    platzhalter = ','.join('?' for _ in guids)
    normalisiert = [normalisiere_guid(g) for g in guids]
    ergebnis: dict[str, str] = {}
    try:
        async with db.execute(
            f'SELECT r.beleg_id, r.raw_json FROM datev_document_export_row r '
            f'LEFT JOIN datev_import_source s ON s.id = r.source_id '
            f'WHERE UPPER(TRIM(r.beleg_id)) IN ({platzhalter}) '
            f'ORDER BY {BELEGZEILE_VORRANG_SQL}', normalisiert,
        ) as zeiger:
            async for beleg_id, raw_json in zeiger:
                # Typprüfung wie beim Manifest: nicht-objektförmiges raw_json
                # oder eine Nicht-String-Herkunft machen nur DIESE GUID
                # unauflösbar, nicht den ganzen Fall zu einem 500 (Codex-Fund,
                # Paritäts-Review Runde 1).
                try:
                    wert = json.loads(raw_json or '{}')
                except json.JSONDecodeError:
                    continue
                herkunft = wert.get('Herkunft', '') if isinstance(wert, dict) else ''
                if isinstance(herkunft, str) and herkunft:
                    ergebnis[normalisiere_guid(beleg_id)] = herkunft
    except aiosqlite.OperationalError as fehler:
        if 'no such table' not in str(fehler):
            raise
    return ergebnis


async def fall_dokumente(db: aiosqlite.Connection, fall: dict) -> list[Dokument]:
    """Die Dokumentliste eines Falls in stabiler Reihenfolge: erst die
    Beleg-GUIDs (Reihenfolge aus `beleg_ids`), dann die fachlichen Dateien.
    Die `nr` ist der interne Index für die Auslieferungsroute - sie ist nur
    innerhalb GENAU dieser Liste gültig."""
    namen = await _guid_zu_dateiname(db, fall['beleg_ids'])
    dokumente: list[Dokument] = []
    for guid in fall['beleg_ids']:
        datei = namen.get(normalisiere_guid(guid), '')
        dokumente.append(Dokument(nr=len(dokumente), datei=datei, guid=guid,
                                  vorhanden=_aufloese_dateiname(datei) is not None))
    for datei in fall['dateien']:
        dokumente.append(Dokument(nr=len(dokumente), datei=datei, guid=None,
                                  vorhanden=_aufloese_dateiname(datei) is not None))
    return dokumente


async def dokument_pfad(db: aiosqlite.Connection, fall: dict, nr: int) -> Path | None:
    """Serverseitige Auflösung von `nr` zu einem lokalen Pfad - None, wenn die
    Nummer ungültig oder die Datei nicht (mehr) eindeutig auffindbar ist."""
    dokumente = await fall_dokumente(db, fall)
    if nr < 0 or nr >= len(dokumente):
        return None
    return _aufloese_dateiname(dokumente[nr].datei)
