"""Fachlicher Zweitschluessel fuer den Live-Drive-Dedup (Architektur D / Plan dedup-plan.md).

EINE Wahrheit fuer den semantischen Dedup-Key - genutzt von BEIDEN Pfaden identisch:
  - Backfill: leitet (beleg_nr, betrag) aus den vorhandenen Belegdatenbank-Dateinamen ab,
  - Live-Import: leitet sie aus dem frisch gebauten ziel_dateiname ab.

Beide gehen ueber DENSELBEN Dateinamen-Parser -> keine Extraktions-Divergenz (das war das
Parity-Risiko: Live nutzt einen Kurz-Anbieter, der Backfill den vollständigen Firmennamen). Lösung: der ANBIETER fliesst NICHT in den Schluessel ein. Der Key ist
rein (beleg_nr, betrag) - issuer-stabil und schema-unabhaengig. Die Restkollision (gleiche Nr+Betrag
bei verschiedenen Lieferanten) ist akzeptiert, weil ein semantic-only-Treffer ein Review-Kandidat
ist, kein stiller Skip.

Rein - kein IO. format_betrag/_parse-Logik wird aus gmail_beleg_naming wiederverwendet, damit der
Betrag byte-gleich zum Dateinamen-Format normalisiert.
"""
from __future__ import annotations

import re
from typing import Optional, Tuple

from app.services.gmail_beleg_naming import format_betrag

# Betrags-Token am Dateiende: '195,51EUR', '5,00USD', '-3,00CHF'. Waehrung bleibt Teil des
# Schluessels (ein USD- und ein EUR-Beleg gleicher Nummer sind verschiedene Belege).
_WAEHRUNG = ('EUR', 'USD', 'CHF')
_BETRAG_TOKEN = re.compile(r'^-?\d[\d.,]*(' + '|'.join(_WAEHRUNG) + r')$', re.IGNORECASE)

# Eine Belegnummer muss mindestens eine Ziffer und >= 3 Zeichen haben. Kuerzere/ziffernlose Tokens
# (z.B. 'unbek', '1') sind zu generisch -> kein Schluessel (nur SHA greift), um Kollisions-Laerm
# in der Review-Kandidaten-Queue zu vermeiden.
_BELEGNR_MIN_LEN = 3
_PLATZHALTER = {'unbek', 'unbekannt', 'unklar'}


def _parse_betrag_value(token_num: str) -> Optional[float]:
    """'1.165,50' -> 1165.5 (de) ; '1,165.50' -> 1165.5 (en). Spiegelt gmail_beleg_extract._parse_betrag."""
    s = token_num.strip().lstrip('-')
    try:
        if len(s) >= 3 and s[-3] == ',':
            return float(s.replace('.', '').replace(',', '.'))
        return float(s.replace(',', ''))
    except ValueError:
        return None


def normalize_beleg_nr(beleg_nr: Optional[str]) -> Optional[str]:
    """Belegnummer auf Grossbuchstaben + alnum/Bindestrich reduzieren. None bei zu generisch."""
    if not beleg_nr:
        return None
    raw = beleg_nr.strip()
    if raw.lower() in _PLATZHALTER:
        return None
    norm = re.sub(r'[^A-Za-z0-9-]+', '', raw).upper().strip('-')
    if len(norm) < _BELEGNR_MIN_LEN or not any(c.isdigit() for c in norm):
        return None
    return norm


def normalize_betrag(betrag: object, waehrung: str = 'EUR') -> Optional[str]:
    """Kanonisches Betragsformat fuer den Schluessel: 195.51 -> '195,51EUR'."""
    if betrag is None or betrag == '':
        return None
    try:
        return f'{format_betrag(betrag)}{waehrung.upper()}'
    except Exception:  # noqa: BLE001 - unparsebarer Betrag -> kein Schluessel
        return None


def semantic_key(beleg_nr: Optional[str], betrag: Optional[str]) -> Optional[str]:
    """Zweitschluessel 'BELEGNR|BETRAG'. NUR wenn BEIDE zuverlaessig vorliegen, sonst None.

    Betrag-allein waere zu schwach (viele Belege teilen einen Betrag), Nummer-allein auch
    (gerendete Re-Belege koennen die Nummer im Text fuehren ohne Betrag) - darum beide Pflicht.
    """
    nr = normalize_beleg_nr(beleg_nr)
    if not nr or not betrag:
        return None
    return f'{nr}|{betrag}'


def parse_canonical_filename(name: str) -> Tuple[Optional[str], Optional[str]]:
    """Aus dem kanonischen Dateinamen (beleg_nr, betrag_kanonisch) ziehen.

    Schema: YYYYMMDD_{TYP}_{Anbieter}[_{BelegNr}][_{Betrag}{WAEHRUNG}][_{idx}].pdf
    Anbieter/BelegNr sind _slug'd (enthalten kein '_'), darum ist Split auf '_' zuverlaessig.
    Konservativ gegen die historisch uneinheitlichen Altnamen: ohne sicheren Betrag-Token ->
    (None, None) (dann greift nur der SHA - sicher in Richtung 'eher doppelt als verloren').
    """
    base = re.sub(r'\.(pdf|PDF|png|jpg|jpeg|PNG|JPG|JPEG)$', '', name.strip())
    parts = base.split('_')
    if len(parts) < 4:
        return (None, None)

    # Betrag-Token von rechts suchen (idx/Suffix koennen folgen).
    betrag_idx = None
    betrag_canon = None
    for i in range(len(parts) - 1, 1, -1):
        m = _BETRAG_TOKEN.match(parts[i])
        if not m:
            continue
        waehrung = m.group(1).upper()
        num = parts[i][: -len(waehrung)]
        val = _parse_betrag_value(num)
        if val is not None:
            betrag_idx = i
            betrag_canon = normalize_betrag(val, waehrung)
        break

    if betrag_idx is None or betrag_canon is None:
        return (None, None)

    # BelegNr = Token direkt vor dem Betrag, aber nur wenn es NACH dem Anbieter steht
    # (Index >= 3: [0]=Datum [1]=TYP [2]=Anbieter). i-1==2 waere der Anbieter selbst -> keine Nr.
    beleg_nr = None
    if betrag_idx - 1 >= 3:
        cand = normalize_beleg_nr(parts[betrag_idx - 1])
        if cand:
            beleg_nr = cand

    return (beleg_nr, betrag_canon)


def key_from_filename(name: str) -> Optional[str]:
    """Bequemer Einzelaufruf: Dateiname -> semantic_key (oder None)."""
    beleg_nr, betrag = parse_canonical_filename(name)
    return semantic_key(beleg_nr, betrag)
