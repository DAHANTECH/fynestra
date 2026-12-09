"""ELSTER-Übertragungsprotokoll: Auslesen und Abgleich gegen die Sollfassung.

Teilauftrag 1 der Spezifikation `docs/steuerpaket/spec-übertragungsprotokoll-upload.md`. Reine
Logik ohne Datenbank und ohne Drive: `protokoll_lesen` macht aus dem PDF ein `Protokoll`,
`abgleichen` vergleicht es mit der Fassung, die FYNESTRA für den Zeitraum erwartet.

Das Protokoll von Mein ELSTER führt je Kennzahl eine Zeile, die auf `<Kz> <Betrag> €` endet.
Lange Kennzahl-Texte brechen um, die Zeile mit dem Betrag endet trotzdem auf `€`.
Bemessungsgrundlagen stehen in vollen Euro, Steuerbeträge mit Cent.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

MONATE = ('Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August',
          'September', 'Oktober', 'November', 'Dezember')

KEIN_PROTOKOLL = 'Kein ELSTER-Übertragungsprotokoll'

# Bemessungsgrundlagen, die FYNESTRA kennt (ELSTER-XML und ustva_authority). Für sie gilt der
# Abgleich Euro-genau; zusätzlich jede Kennzahl, die das Protokoll ohne Cent druckt.
BEMESSUNG_KZ = frozenset({'41', '43', '45', '46', '60', '81', '84', '86', '89'})

# Eingereichte Kennzahl -> Spalte in ustva_authority. kz81_tax, kz89_tax und kz37_summe_ust
# fehlen bewusst: ELSTER errechnet sie, sie stehen nicht als eigene Kennzahl im Protokoll.
MELDUNG_KZ_SPALTEN = {
    '81': 'kz81_base',
    '43': 'kz43_base',
    '89': 'kz89_base',
    '84': 'kz84_base',
    '85': 'kz84_tax',
    '45': 'kz45_base',
    '60': 'kz60_base',
    '66': 'kz66_vorsteuer',
    '61': 'kz61',
    '62': 'kz62_vorsteuer',
    '67': 'kz67',
    '83': 'kz83_zahllast',
}
# Abziehbare Vorsteuer, wie sie build_authority_output_overlay summiert.
VORSTEUER_KZ = ('66', '61', '62', '67')
# Kennzahlen ohne eigene Spalte hält provenance_json als `kz<Kz>_base_ohne_spalte` bzw.
# `kz<Kz>_tax_ohne_spalte` (Konvention aus Importer und Owner-Nachträgen).
_OHNE_SPALTE = re.compile(r'^kz(\d{2})_(?:base|tax)_ohne_spalte$')

_CENT = Decimal('0.01')
_KZ_ZEILE = re.compile(r'(?:^|\s)(\d{2}) (-?\d{1,3}(?:\.\d{3})*(?:,\d{2})?) €$')
_TICKET = re.compile(r'Transferticket:\s*([A-Za-z0-9]+)')
_EINGANG = re.compile(r'Eingang auf Server:\s*(\d{2})\.(\d{2})\.(\d{4}),\s*(\d{2}):(\d{2}):(\d{2})')
_STEUERNUMMER = re.compile(r'Steuernummer:?\s+(\d[\d/ ]*\d)')
_JAHR = re.compile(r'^Jahr (\d{4})$', re.MULTILINE)
_ZEITRAUM = re.compile(r'^Zeitraum (.+)$', re.MULTILINE)
_QUARTAL = re.compile(r'^(?:(\d)|(IV|I{1,3}))\.?\s*(?:Kalendervierteljahr|Vierteljahr|Quartal)$')
_BERICHTIGT = re.compile(r'^Berichtigte Anmeldung 10 (Ja|Nein)$', re.MULTILINE)
_ROEMISCH = {'I': 1, 'II': 2, 'III': 3, 'IV': 4}


class ProtokollFehler(ValueError):
    """Die Datei ist kein (vollständiges) ELSTER-Übertragungsprotokoll."""


@dataclass(frozen=True)
class Protokoll:
    transferticket: str
    eingang_server_at: str          # Zeitpunkt im ISO-Format
    steuernummer: str
    jahr: int
    period_kind: str                # 'monat' | 'quartal'
    period_index: int
    berichtigt: bool
    kennzahlen: dict[str, Decimal]
    ganze_euro: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class Sollfassung:
    quelle: str                     # 'momentaufnahme' | 'meldung'
    ref_id: str
    zeitpunkt: str
    berichtigt: Optional[bool]      # None: die Fassung sagt nichts über Kz 10
    kennzahlen: dict[str, Decimal]


def betrag_lesen(text: str) -> Decimal:
    """Deutsches Zahlenformat lesen: Tausenderpunkte entfernen, Dezimalkomma umwandeln."""
    return Decimal(text.replace('.', '').replace(',', '.'))


def _zeitraum(text: str) -> tuple[str, int]:
    wert = text.strip()
    if wert in MONATE:
        return 'monat', MONATE.index(wert) + 1
    quartal = _QUARTAL.match(wert)
    if quartal:
        index = int(quartal.group(1)) if quartal.group(1) else _ROEMISCH[quartal.group(2)]
        if 1 <= index <= 4:
            return 'quartal', index
    raise ProtokollFehler(f'Übertragungsprotokoll unvollständig: Zeitraum "{wert}" nicht lesbar')


def protokoll_aus_text(text: str) -> Protokoll:
    ticket = _TICKET.search(text)
    if not ticket:
        raise ProtokollFehler(KEIN_PROTOKOLL)
    if len(set(_TICKET.findall(text))) > 1:
        raise ProtokollFehler('Übertragungsprotokoll widersprüchlich: mehrere Transfertickets')

    eingang = _EINGANG.search(text)
    steuernummer = _STEUERNUMMER.search(text)
    jahr = _JAHR.search(text)
    zeitraum = _ZEITRAUM.search(text)
    fehlend = [name for name, treffer in (('Eingang auf Server', eingang), ('Steuernummer', steuernummer),
                                          ('Jahr', jahr), ('Zeitraum', zeitraum)) if not treffer]
    if fehlend:
        raise ProtokollFehler(f'Übertragungsprotokoll unvollständig: {", ".join(fehlend)} fehlt')
    assert eingang and steuernummer and jahr and zeitraum

    kennzahlen: dict[str, Decimal] = {}
    ganze_euro: set[str] = set()
    for zeile in text.splitlines():
        treffer = _KZ_ZEILE.search(zeile.strip())
        if not treffer:
            continue
        kz, roh = treffer.group(1), treffer.group(2)
        wert = betrag_lesen(roh)
        if kz in kennzahlen and kennzahlen[kz] != wert:
            raise ProtokollFehler(f'Übertragungsprotokoll widersprüchlich: Kz {kz} mit zwei Beträgen')
        kennzahlen[kz] = wert
        if ',' not in roh:
            ganze_euro.add(kz)
    if not kennzahlen:
        raise ProtokollFehler('Übertragungsprotokoll unvollständig: keine Kennzahl gefunden')

    tag, monat, jahr_e, stunde, minute, sekunde = eingang.groups()
    period_kind, period_index = _zeitraum(zeitraum.group(1))
    berichtigt = _BERICHTIGT.search(text)
    return Protokoll(
        transferticket=ticket.group(1),
        eingang_server_at=f'{jahr_e}-{monat}-{tag}T{stunde}:{minute}:{sekunde}',
        steuernummer=steuernummer.group(1).strip(),
        jahr=int(jahr.group(1)),
        period_kind=period_kind,
        period_index=period_index,
        berichtigt=bool(berichtigt and berichtigt.group(1) == 'Ja'),
        kennzahlen=kennzahlen,
        ganze_euro=frozenset(ganze_euro),
    )


def protokoll_lesen(pdf: bytes) -> Protokoll:
    """Liest Transferticket, Eingang, Steuernummer, Zeitraum, Kz 10 und alle Kennzahlen."""
    import pdfplumber

    try:
        with pdfplumber.open(io.BytesIO(pdf)) as dokument:
            text = '\n'.join((seite.extract_text() or '') for seite in dokument.pages)
    except Exception as exc:  # beschädigtes oder fremdes PDF
        raise ProtokollFehler(KEIN_PROTOKOLL) from exc
    return protokoll_aus_text(text)


def euro_text(wert: Optional[Decimal], ganze: bool) -> Optional[str]:
    if wert is None:
        return None
    if ganze:
        text = f'{int(wert):,}'.replace(',', '.')
    else:
        text = f'{wert.quantize(_CENT):,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')
    return f'{text} €'


def _ziffern(steuernummer: Optional[str]) -> str:
    return re.sub(r'\D', '', steuernummer or '')


def zeitraum_text(period_kind: str, period_index: int) -> str:
    return MONATE[period_index - 1] if period_kind == 'monat' else f'{period_index}. Quartal'


def abgleichen(
    protokoll: Protokoll,
    soll: Sollfassung,
    *,
    steuernummer_soll: Optional[str],
    period_year: int,
    period_kind: str,
    period_index: int,
) -> list[dict[str, Any]]:
    """Liste der Abweichungen je Feld (Soll, Ist); leer heißt übereinstimmend.

    Gleich sein müssen Steuernummer, Jahr, Zeitraum, Kz 10 und jede Kennzahl, die in einer der
    beiden Fassungen vorkommt: Euro-genau bei Bemessungsgrundlagen, centgenau bei Steuerbeträgen.
    Eine fehlende Kennzahl zählt als 0 (ELSTER lässt leere Felder weg).
    """
    abweichungen: list[dict[str, Any]] = []
    if not _ziffern(steuernummer_soll) or _ziffern(steuernummer_soll) != _ziffern(protokoll.steuernummer):
        abweichungen.append({'feld': 'Steuernummer', 'soll': steuernummer_soll or 'nicht hinterlegt',
                             'ist': protokoll.steuernummer})
    if protokoll.jahr != period_year:
        abweichungen.append({'feld': 'Jahr', 'soll': str(period_year), 'ist': str(protokoll.jahr)})
    if (protokoll.period_kind, protokoll.period_index) != (period_kind, period_index):
        abweichungen.append({'feld': 'Zeitraum', 'soll': zeitraum_text(period_kind, period_index),
                             'ist': zeitraum_text(protokoll.period_kind, protokoll.period_index)})
    if soll.berichtigt is not None and soll.berichtigt != protokoll.berichtigt:
        abweichungen.append({'feld': 'Kz 10 (berichtigte Anmeldung)',
                             'soll': 'Ja' if soll.berichtigt else 'Nein',
                             'ist': 'Ja' if protokoll.berichtigt else 'Nein'})

    for kz in sorted(set(soll.kennzahlen) | set(protokoll.kennzahlen), key=int):
        soll_wert = soll.kennzahlen.get(kz)
        ist_wert = protokoll.kennzahlen.get(kz)
        ganze = kz in BEMESSUNG_KZ or kz in protokoll.ganze_euro
        a = soll_wert if soll_wert is not None else Decimal(0)
        b = ist_wert if ist_wert is not None else Decimal(0)
        gleich = int(a) == int(b) if ganze else a.quantize(_CENT) == b.quantize(_CENT)
        if not gleich:
            abweichungen.append({'feld': f'Kz {kz}', 'soll': euro_text(soll_wert, ganze),
                                 'ist': euro_text(ist_wert, ganze)})
    return abweichungen


def _dezimal(wert: Any) -> Optional[Decimal]:
    if wert is None or isinstance(wert, bool):
        return None
    try:
        return Decimal(str(wert))
    except InvalidOperation:
        return None


def kennzahlen_aus_meldung(zeile: dict[str, Any], provenance: dict[str, Any]) -> dict[str, Decimal]:
    """Eingereichte Kennzahlen einer ustva_authority-Zeile (Spalten plus `*_ohne_spalte`)."""
    kennzahlen: dict[str, Decimal] = {}
    for kz, spalte in MELDUNG_KZ_SPALTEN.items():
        wert = _dezimal(zeile.get(spalte))
        if wert is not None:
            kennzahlen[kz] = wert
    for schlüssel, roh in provenance.items():
        treffer = _OHNE_SPALTE.match(schlüssel)
        wert = _dezimal(roh)
        if treffer and wert is not None:
            kennzahlen.setdefault(treffer.group(1), wert)
    return kennzahlen


def berichtigt_aus_meldung(provenance: dict[str, Any]) -> Optional[bool]:
    """Kz 10 einer Meldungszeile, soweit provenance_json es festhält (`berichtigt`/`berichtigung`).

    Der DATEV-Importer schreibt keinen der beiden Schlüssel; nur von Hand nachgetragene Zeilen (etwa
    die zweite Juli-Berichtigung 2026) und aus Protokollen angelegte tragen ihn. Ohne Angabe wird
    Kz 10 bewusst nicht verglichen statt geraten; die Kennzahlen bleiben die Prüfung."""
    for schlüssel in ('berichtigt', 'berichtigung'):
        if provenance.get(schlüssel) is not None:
            return bool(provenance[schlüssel])
    return None


def meldung_aus_kennzahlen(kennzahlen: dict[str, Decimal]) -> tuple[dict[str, float], dict[str, Any]]:
    """Spaltenwerte und provenance-Zusätze einer neuen ustva_authority-Zeile aus den Kennzahlen
    einer bestätigten Momentaufnahme.

    kz81_tax/kz89_tax: ELSTER errechnet 19 Prozent der (ganzen) Bemessung, das ist centgenau.
    kz37_summe_ust: Kz 83 plus abziehbare Vorsteuer - dieselbe Identität, auf der
    build_authority_output_overlay Zahllast und Vorsteuer aufbaut.
    """
    spalten: dict[str, float] = {}
    zusatz: dict[str, Any] = {}
    for kz, wert in kennzahlen.items():
        if kz in MELDUNG_KZ_SPALTEN:
            spalten[MELDUNG_KZ_SPALTEN[kz]] = float(wert)
        else:
            art = 'base' if kz in BEMESSUNG_KZ else 'tax'
            zusatz[f'kz{kz}_{art}_ohne_spalte'] = float(wert)
    for kz, spalte in (('81', 'kz81_tax'), ('89', 'kz89_tax')):
        if kz in kennzahlen:
            spalten[spalte] = float((kennzahlen[kz] * Decimal(19) / Decimal(100)).quantize(_CENT))
            zusatz[f'{spalte}_herkunft'] = f'ELSTER errechnet Kz {kz} x 19 Prozent'
    if '83' in kennzahlen:
        summe = kennzahlen['83'] + sum((kennzahlen.get(kz, Decimal(0)) for kz in VORSTEUER_KZ), Decimal(0))
        spalten['kz37_summe_ust'] = float(summe.quantize(_CENT))
        zusatz['kz37_summe_ust_herkunft'] = 'Kz 83 plus abziehbare Vorsteuer (Kz 66, 61, 62, 67)'
    return spalten, zusatz
