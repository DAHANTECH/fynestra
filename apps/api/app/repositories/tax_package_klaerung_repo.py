"""Nutzerentscheidungen im Steuerpaket (Migration 102): Klärungspunkte und Belegfakten je Monat.

Ersetzt `data/prüfstand_<Monat>.json` im Datev-Repo, Blätter Klärungsbedarf und Belegfakten.
Die Schreibpfade committen nicht selbst: `get_v2_db` committet die Request-Transaktion, und
jede Änderung schreibt ihren audit_log-Eintrag in derselben Transaktion (Muster audit_repo).

Blattform: `klärung_blatt_zeilen` und `belegfakt_blatt_zeilen` geben die Zeilen genau in der
Form des Prüfstand-Blatts zurück. Der Import belegt damit den Zeilenvergleich, Teilauftrag 3
baut daraus das Blatt im Paket - eine Übersetzung in beide Richtungen, nicht zwei.
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

import aiosqlite

from app.repositories.audit_repo import append_audit

KLÄRUNG_STATUS = ('OFFEN', 'ERLEDIGT', 'HINWEIS')
KLÄRUNG_KOPF = ['Punkt', 'Status', 'Sachverhalt', 'Nächster Schritt']
BELEGFAKT_KOPF = ['Rechnungsdatum', 'Aussteller', 'Rechnungsnummer', 'Brutto', 'Währung',
                  'Steuer im Dokument', 'Steuerwährung', 'Einordnung', 'Beleg-ID',
                  'Dokumentnachweis', 'Steuerfreigabe', 'Prüfhinweis']
# Spaltenreihenfolge = Blattreihenfolge (BELEGFAKT_KOPF).
BELEGFAKT_SPALTEN = ('rechnungsdatum', 'aussteller', 'rechnungsnummer', 'brutto', 'währung',
                     'steuer_im_dokument', 'steuerwährung', 'einordnung', 'beleg_id',
                     'dokumentnachweis', 'steuerfreigabe', 'prüfhinweis')
# Nur die Owner-Aussagen sind bearbeitbar; Datum, Aussteller, Beträge sind Fakten des Dokuments.
BELEGFAKT_BEARBEITBAR = ('einordnung', 'steuerfreigabe', 'prüfhinweis')
KLÄRUNG_BEARBEITBAR = ('punkt', 'status', 'versandhindernis', 'sachverhalt',
                        'nächster_schritt', 'entschieden_am', 'status_zusatz')

_KLÄRUNG_SPALTEN = ('id', 'country', 'period_year', 'period_kind', 'period_index', 'position',
                     'punkt', 'status', 'versandhindernis', 'sachverhalt', 'nächster_schritt',
                     'entschieden_am', 'status_zusatz', 'quelle', 'deleted_at', 'created_at',
                     'updated_at')
_BELEGFAKT_ALLE = ('id', 'country', 'period_year', 'period_kind', 'period_index', 'position',
                   *BELEGFAKT_SPALTEN, 'quelle', 'deleted_at', 'created_at', 'updated_at')

_MAX_PUNKT = 300
_MAX_ZUSATZ = 300
_MAX_TEXT = 5000

# "ERLEDIGT 11.09.2026 (in DATEV, DATEV-ID erfasst)", "OFFEN, KEIN VERSANDHINDERNIS", "HINWEIS".
_STATUS_RE = re.compile(
    r'^(OFFEN|ERLEDIGT|HINWEIS)(, KEIN VERSANDHINDERNIS)?'
    r'(?: (\d{2})\.(\d{2})\.(\d{4}))?(?: \((.+)\))?$'
)


class KlärungFehler(ValueError):
    """Eingabe verletzt das Datenmodell (Route: 422)."""


class KlärungNichtGefunden(LookupError):
    """Unbekannte oder weich gelöschte Zeile (Route: 404)."""


class KlärungKonflikt(ValueError):
    """Der Punkt steht im Monat schon (Route: 409)."""


# --------------------------------------------------------------------------------------
# Status im Blatt <-> Felder
# --------------------------------------------------------------------------------------

def status_lesen(text: Any) -> dict[str, Any]:
    """Zerlegt die Statuszelle des Blatts. Was nicht exakt passt, wird nicht geraten."""
    m = _STATUS_RE.match(text) if isinstance(text, str) else None
    if m is None:
        raise KlärungFehler(f'Status nicht lesbar: {text!r}')
    status, kein_hindernis, tag, monat, jahr, zusatz = m.groups()
    if kein_hindernis and status != 'OFFEN':
        raise KlärungFehler(f'"KEIN VERSANDHINDERNIS" nur bei OFFEN: {text!r}')
    entschieden_am = None
    if tag:
        try:
            entschieden_am = date(int(jahr), int(monat), int(tag)).isoformat()
        except ValueError as exc:
            raise KlärungFehler(f'Datum im Status ungültig: {text!r}') from exc
    return {
        'status': status,
        'versandhindernis': 1 if status == 'OFFEN' and not kein_hindernis else 0,
        'entschieden_am': entschieden_am,
        'status_zusatz': zusatz or '',
    }


def status_text(status: str, versandhindernis: Any, entschieden_am: Optional[str],
                status_zusatz: str) -> str:
    """Umkehrung von `status_lesen`: die Statuszelle, wie sie im Blatt steht."""
    text = status
    if status == 'OFFEN' and not versandhindernis:
        text += ', KEIN VERSANDHINDERNIS'
    if entschieden_am:
        jahr, monat, tag = entschieden_am.split('-')
        text += f' {tag}.{monat}.{jahr}'
    if status_zusatz:
        text += f' ({status_zusatz})'
    return text


def klärung_blatt_zeilen(klärungen: list[dict]) -> list[list]:
    zeilen: list[list] = [list(KLÄRUNG_KOPF)]
    for k in klärungen:
        zeilen.append([k['punkt'],
                       status_text(k['status'], k['versandhindernis'], k['entschieden_am'],
                                   k['status_zusatz']),
                       k['sachverhalt'], k['nächster_schritt']])
    return zeilen


def belegfakt_blatt_zeilen(belegfakten: list[dict]) -> list[list]:
    return [list(BELEGFAKT_KOPF)] + [[b[s] for s in BELEGFAKT_SPALTEN] for b in belegfakten]


def _nfc(wert: Any) -> Any:
    return unicodedata.normalize('NFC', wert) if isinstance(wert, str) else wert


@dataclass
class Blattvergleich:
    """Datei gegen den zurückgelesenen Bestand eines Monats. Verlustfrei heisst: keine Dateizeile
    fehlt oder weicht ab. Zusätzliche Zeilen aus der Maske sind kein Verlust, machen das Blatt
    aber nicht mehr zeilengleich."""
    datei_zeilen: int
    fehlend: list[str]
    zusätzlich: int
    zeilengleich: bool


def blatt_vergleichen(datei: list[list], bestand: list[list]) -> Blattvergleich:
    soll = [[_nfc(w) for w in z] for z in datei]
    ist = [[_nfc(w) for w in z] for z in bestand]
    fehlend = [] if soll[:1] == ist[:1] else [f'Kopf: Datei {soll[:1]!r} / FYNESTRA {ist[:1]!r}']
    fehlend += [f'Zeile {nr}: {z!r}' for nr, z in enumerate(soll[1:], 2) if z not in ist[1:]]
    return Blattvergleich(datei_zeilen=len(soll) - 1, fehlend=fehlend,
                          zusätzlich=sum(1 for z in ist[1:] if z not in soll[1:]),
                          zeilengleich=soll == ist)


# --------------------------------------------------------------------------------------
# Prüfungen
# --------------------------------------------------------------------------------------

def _text(wert: Any, feld: str, maximal: int, *, pflicht: bool = False) -> str:
    if not isinstance(wert, str):
        raise KlärungFehler(f'{feld}: Text erwartet')
    # NFC: derselbe sichtbare Text ist dieselbe Zeichenkette. Sonst stünde ein Punkt aus einer
    # zerlegten macOS-Eingabe (NFD) als zweiter Punkt neben dem gleichnamigen aus der Maske.
    wert = unicodedata.normalize('NFC', wert)
    if pflicht and not wert.strip():
        raise KlärungFehler(f'{feld} darf nicht leer sein')
    if len(wert) > maximal:
        raise KlärungFehler(f'{feld}: höchstens {maximal} Zeichen')
    return wert


def _datum(wert: Any) -> Optional[str]:
    if wert is None:
        return None
    if isinstance(wert, date):
        return wert.isoformat()
    if isinstance(wert, str) and len(wert) == 10:
        try:
            return date.fromisoformat(wert).isoformat()
        except ValueError:
            pass
    raise KlärungFehler('entschieden_am: Datum im Format JJJJ-MM-TT erwartet')


def _klärung_prüfen(k: dict) -> dict:
    punkt = _text(k['punkt'], 'Punkt', _MAX_PUNKT, pflicht=True).strip()
    if k['status'] not in KLÄRUNG_STATUS:
        raise KlärungFehler(f'Status muss {", ".join(KLÄRUNG_STATUS)} sein')
    if k['versandhindernis'] not in (0, 1, True, False):
        raise KlärungFehler('versandhindernis: ja oder nein erwartet')
    zusatz = _text(k['status_zusatz'], 'Statuszusatz', _MAX_ZUSATZ)
    if '\n' in zusatz or '\n' in punkt:
        raise KlärungFehler('Punkt und Statuszusatz sind einzeilig')
    return {
        'punkt': punkt,
        'status': k['status'],
        'versandhindernis': int(bool(k['versandhindernis'])),
        'sachverhalt': _text(k['sachverhalt'], 'Sachverhalt', _MAX_TEXT),
        'nächster_schritt': _text(k['nächster_schritt'], 'Nächster Schritt', _MAX_TEXT),
        'entschieden_am': _datum(k['entschieden_am']),
        'status_zusatz': zusatz,
    }


# --------------------------------------------------------------------------------------
# Lesen
# --------------------------------------------------------------------------------------

async def _tabelle_da(db: aiosqlite.Connection) -> bool:
    async with db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'tax_package_klaerung'"
    ) as cur:
        return await cur.fetchone() is not None


def _zeile(row: Any, spalten: tuple[str, ...]) -> dict:
    return {s: row[i] for i, s in enumerate(spalten)}


async def _klärungen(db: aiosqlite.Connection, where: str, params: tuple) -> list[dict]:
    sql = (f'SELECT {", ".join(_KLÄRUNG_SPALTEN)} FROM tax_package_klaerung WHERE {where} '
           'ORDER BY period_year, period_index, position, created_at, id')
    async with db.execute(sql, params) as cur:
        return [_zeile(r, _KLÄRUNG_SPALTEN) for r in await cur.fetchall()]


async def _belegfakten(db: aiosqlite.Connection, where: str, params: tuple) -> list[dict]:
    sql = (f'SELECT {", ".join(_BELEGFAKT_ALLE)} FROM tax_package_belegfakt WHERE {where} '
           'ORDER BY period_year, period_index, position, created_at, id')
    async with db.execute(sql, params) as cur:
        return [_zeile(r, _BELEGFAKT_ALLE) for r in await cur.fetchall()]


async def list_klärungen(db: aiosqlite.Connection, period_year: int,
                          period_index: Optional[int] = None) -> list[dict]:
    if period_index is None:
        return await _klärungen(db, "deleted_at IS NULL AND country = 'DE' AND period_year = ?",
                                 (period_year,))
    return await _klärungen(
        db, "deleted_at IS NULL AND country = 'DE' AND period_year = ? AND period_index = ?",
        (period_year, period_index))


async def list_belegfakten(db: aiosqlite.Connection, period_year: int,
                           period_index: Optional[int] = None) -> list[dict]:
    if period_index is None:
        return await _belegfakten(db, "deleted_at IS NULL AND country = 'DE' AND period_year = ?",
                                  (period_year,))
    return await _belegfakten(
        db, "deleted_at IS NULL AND country = 'DE' AND period_year = ? AND period_index = ?",
        (period_year, period_index))


async def sperrende_klärungen(db: aiosqlite.Connection,
                               window: tuple[str, str]) -> list[dict]:
    """OFFEN mit Versandhindernis, deren Monat im halb-offenen Fenster [von, bis) liegt.

    Ein Quartals- oder Jahresfenster erfasst damit jeden Monat darin. Fehlt die Tabelle (eine
    Kopie oder ein Test-Schema ohne Migration 102), gibt es nichts zu sperren; die App selbst
    wendet die Migration beim Start an.
    """
    if not await _tabelle_da(db):
        return []
    monat = "printf('%04d-%02d-01', period_year, period_index)"
    return await _klärungen(
        db,
        "deleted_at IS NULL AND country = 'DE' AND status = 'OFFEN' AND versandhindernis = 1 "
        f'AND {monat} >= ? AND {monat} < ?',
        (window[0], window[1]),
    )


async def _klärung_holen(db: aiosqlite.Connection, klärung_id: str) -> dict:
    zeilen = await _klärungen(db, 'id = ? AND deleted_at IS NULL', (klärung_id,))
    if not zeilen:
        raise KlärungNichtGefunden(f'Klärungspunkt {klärung_id} nicht gefunden')
    return zeilen[0]


async def _belegfakt_holen(db: aiosqlite.Connection, belegfakt_id: str) -> dict:
    zeilen = await _belegfakten(db, 'id = ? AND deleted_at IS NULL', (belegfakt_id,))
    if not zeilen:
        raise KlärungNichtGefunden(f'Belegfakt {belegfakt_id} nicht gefunden')
    return zeilen[0]


# --------------------------------------------------------------------------------------
# Schreiben (ohne commit, Audit in derselben Transaktion)
# --------------------------------------------------------------------------------------

def _audit_sicht(row: dict, felder: tuple[str, ...]) -> dict:
    return {f: row[f] for f in ('period_year', 'period_index', *felder)}


async def _insert_klärung(db: aiosqlite.Connection, *, period_year: int, period_index: int,
                           position: int, werte: dict, quelle: str) -> str:
    klärung_id = 'tpk-' + uuid.uuid4().hex[:12]
    try:
        await db.execute(
            'INSERT INTO tax_package_klaerung (id, country, period_year, period_kind, '
            'period_index, position, punkt, status, versandhindernis, sachverhalt, '
            'nächster_schritt, entschieden_am, status_zusatz, quelle) VALUES '
            "(?, 'DE', ?, 'monat', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (klärung_id, period_year, period_index, position, werte['punkt'], werte['status'],
             werte['versandhindernis'], werte['sachverhalt'], werte['nächster_schritt'],
             werte['entschieden_am'], werte['status_zusatz'], quelle),
        )
    except sqlite3.IntegrityError as exc:
        if 'UNIQUE' in str(exc):
            raise KlärungKonflikt(
                f'Punkt "{werte["punkt"]}" steht für {period_index:02d}/{period_year} schon'
            ) from exc
        raise KlärungFehler(str(exc)) from exc
    return klärung_id


def _periode_prüfen(period_year: Any, period_index: Any) -> None:
    if not isinstance(period_year, int) or not 2000 <= period_year <= 2100:
        raise KlärungFehler('period_year muss zwischen 2000 und 2100 liegen')
    if not isinstance(period_index, int) or not 1 <= period_index <= 12:
        raise KlärungFehler('period_index muss ein Monat 1 bis 12 sein')


async def create_klärung(db: aiosqlite.Connection, *, period_year: int, period_index: int,
                          punkt: str, status: str = 'OFFEN', versandhindernis: bool = True,
                          sachverhalt: str = '', nächster_schritt: str = '',
                          entschieden_am: Any = None, status_zusatz: str = '') -> dict:
    """Neuer Punkt aus der Maske, ans Ende der Monatsliste. ERLEDIGT ohne Datum gilt ab heute,
    wie beim Statuswechsel."""
    _periode_prüfen(period_year, period_index)
    if status == 'ERLEDIGT' and entschieden_am is None:
        entschieden_am = date.today()
    werte = _klärung_prüfen({
        'punkt': punkt, 'status': status, 'versandhindernis': versandhindernis,
        'sachverhalt': sachverhalt, 'nächster_schritt': nächster_schritt,
        'entschieden_am': entschieden_am, 'status_zusatz': status_zusatz,
    })
    async with db.execute(
        "SELECT COALESCE(MAX(position), 0) + 1 FROM tax_package_klaerung WHERE country = 'DE' "
        'AND period_year = ? AND period_index = ?', (period_year, period_index),
    ) as cur:
        position = (await cur.fetchone())[0]
    klärung_id = await _insert_klärung(db, period_year=period_year, period_index=period_index,
                                         position=position, werte=werte, quelle='maske')
    neu = await _klärung_holen(db, klärung_id)
    await append_audit(db, entity_type='tax_package_klaerung', entity_id=klärung_id,
                       action='create', after=_audit_sicht(neu, KLÄRUNG_BEARBEITBAR),
                       reason='Steuerpaket-Maske')
    return neu


async def update_klärung(db: aiosqlite.Connection, klärung_id: str,
                          änderungen: dict[str, Any]) -> dict:
    """Übernimmt nur die übergebenen Felder. Ein Statuswechsel ohne eigenes Datum setzt
    `entschieden_am` auf heute (ERLEDIGT) bzw. leert es (OFFEN) und leert den Statuszusatz,
    weil beides zum alten Status gehört."""
    unbekannt = set(änderungen) - set(KLÄRUNG_BEARBEITBAR)
    if unbekannt:
        raise KlärungFehler(f'Nicht bearbeitbar: {", ".join(sorted(unbekannt))}')
    alt = await _klärung_holen(db, klärung_id)
    kandidat = {f: alt[f] for f in KLÄRUNG_BEARBEITBAR}
    kandidat.update(änderungen)
    if 'status' in änderungen and änderungen['status'] != alt['status']:
        if 'entschieden_am' not in änderungen:
            if änderungen['status'] == 'ERLEDIGT':
                kandidat['entschieden_am'] = date.today().isoformat()
            elif änderungen['status'] == 'OFFEN':
                kandidat['entschieden_am'] = None
        if 'status_zusatz' not in änderungen:
            kandidat['status_zusatz'] = ''
    neu_werte = _klärung_prüfen(kandidat)
    geändert = {f: v for f, v in neu_werte.items() if v != alt[f]}
    if not geändert:
        return alt
    try:
        await db.execute(
            f'UPDATE tax_package_klaerung SET {", ".join(f"{f} = ?" for f in geändert)}, '
            "updated_at = datetime('now') WHERE id = ? AND deleted_at IS NULL",
            (*geändert.values(), klärung_id),
        )
    except sqlite3.IntegrityError as exc:
        raise KlärungKonflikt(
            f'Punkt "{neu_werte["punkt"]}" steht für {alt["period_index"]:02d}/'
            f'{alt["period_year"]} schon') from exc
    neu = await _klärung_holen(db, klärung_id)
    await append_audit(db, entity_type='tax_package_klaerung', entity_id=klärung_id,
                       action='update', before=_audit_sicht(alt, KLÄRUNG_BEARBEITBAR),
                       after=_audit_sicht(neu, KLÄRUNG_BEARBEITBAR),
                       reason='Steuerpaket-Maske')
    return neu


async def delete_klärung(db: aiosqlite.Connection, klärung_id: str) -> None:
    """Weiche Löschung: die Zeile bleibt mit deleted_at stehen, der Import belebt sie nicht."""
    alt = await _klärung_holen(db, klärung_id)
    await db.execute(
        "UPDATE tax_package_klaerung SET deleted_at = datetime('now'), "
        "updated_at = datetime('now') WHERE id = ? AND deleted_at IS NULL", (klärung_id,))
    await append_audit(db, entity_type='tax_package_klaerung', entity_id=klärung_id,
                       action='tombstone', before=_audit_sicht(alt, KLÄRUNG_BEARBEITBAR),
                       reason='Steuerpaket-Maske')


async def update_belegfakt(db: aiosqlite.Connection, belegfakt_id: str,
                           änderungen: dict[str, Any]) -> dict:
    unbekannt = set(änderungen) - set(BELEGFAKT_BEARBEITBAR)
    if unbekannt:
        raise KlärungFehler(f'Nicht bearbeitbar: {", ".join(sorted(unbekannt))}')
    alt = await _belegfakt_holen(db, belegfakt_id)
    geändert = {}
    for f, v in änderungen.items():
        v = _text(v, f, _MAX_TEXT)
        if v != alt[f]:
            geändert[f] = v
    if not geändert:
        return alt
    await db.execute(
        f'UPDATE tax_package_belegfakt SET {", ".join(f"{f} = ?" for f in geändert)}, '
        "updated_at = datetime('now') WHERE id = ? AND deleted_at IS NULL",
        (*geändert.values(), belegfakt_id),
    )
    neu = await _belegfakt_holen(db, belegfakt_id)
    await append_audit(db, entity_type='tax_package_belegfakt', entity_id=belegfakt_id,
                       action='update', before=_audit_sicht(alt, BELEGFAKT_BEARBEITBAR),
                       after=_audit_sicht(neu, BELEGFAKT_BEARBEITBAR),
                       reason='Steuerpaket-Maske')
    return neu


# --------------------------------------------------------------------------------------
# Import einer Prüfstand-Datei (einmalig je Monat, mit Trockenlauf im Skript)
# --------------------------------------------------------------------------------------

@dataclass
class ImportPlan:
    period_year: int
    period_index: int
    quelle: str
    # Blattzeilen der Datei inklusive Kopf; None = Blatt fehlt in der Datei.
    datei_klärung: Optional[list[list]]
    datei_belegfakten: Optional[list[list]]
    klärungen_neu: list[dict] = field(default_factory=list)
    belegfakten_neu: list[dict] = field(default_factory=list)
    unverändert: int = 0
    abweichungen: list[str] = field(default_factory=list)


def _blatt(daten: dict, name: str) -> Optional[list[list]]:
    treffer = [b for b in daten.get('blaetter', []) if b.get('blatt') == name]
    if len(treffer) > 1:
        raise KlärungFehler(f'Blatt {name} steht {len(treffer)}-mal in der Datei')
    return [list(z) for z in treffer[0]['zeilen']] if treffer else None


def _datei_klärungen(zeilen: list[list]) -> list[dict]:
    if not zeilen or zeilen[0] != KLÄRUNG_KOPF:
        raise KlärungFehler(f'Klärungsbedarf: Kopf {zeilen[:1]!r}, erwartet {KLÄRUNG_KOPF!r}')
    ergebnis = []
    for nr, z in enumerate(zeilen[1:], 2):
        if len(z) != 4 or not all(isinstance(w, str) for w in z):
            raise KlärungFehler(f'Klärungsbedarf Zeile {nr}: vier Textzellen erwartet')
        werte = _klärung_prüfen({'punkt': z[0], 'sachverhalt': z[2], 'nächster_schritt': z[3],
                                  **status_lesen(z[1])})
        if werte['punkt'] != _nfc(z[0]):
            raise KlärungFehler(f'Klärungsbedarf Zeile {nr}: Punkt mit Rand-Leerzeichen')
        ergebnis.append({**werte, 'position': nr - 1})
    punkte = [k['punkt'] for k in ergebnis]
    doppelt = sorted({p for p in punkte if punkte.count(p) > 1})
    if doppelt:
        raise KlärungFehler(f'Klärungsbedarf: Punkt mehrfach: {", ".join(doppelt)}')
    return ergebnis


def _datei_belegfakten(zeilen: list[list]) -> list[dict]:
    if not zeilen or zeilen[0] != BELEGFAKT_KOPF:
        raise KlärungFehler(f'Belegfakten: Kopf {zeilen[:1]!r}, erwartet {BELEGFAKT_KOPF!r}')
    ergebnis = []
    for nr, z in enumerate(zeilen[1:], 2):
        # Nur Text oder leer: eine Zahl als Text abzulegen wäre beim Zurücklesen nicht mehr
        # dieselbe Zelle - dann lieber anhalten als still umwandeln.
        if len(z) != len(BELEGFAKT_KOPF) or not all(w is None or isinstance(w, str) for w in z):
            raise KlärungFehler(f'Belegfakten Zeile {nr}: {len(BELEGFAKT_KOPF)} Text- oder '
                                 'Leerzellen erwartet')
        werte = {s: _nfc(w) for s, w in zip(BELEGFAKT_SPALTEN, z)}
        for pflicht in ('beleg_id', *BELEGFAKT_BEARBEITBAR):
            if werte[pflicht] is None:
                raise KlärungFehler(f'Belegfakten Zeile {nr}: {pflicht} fehlt')
        if not werte['beleg_id'].strip():
            raise KlärungFehler(f'Belegfakten Zeile {nr}: Beleg-ID fehlt')
        ergebnis.append({**werte, 'position': nr - 1})
    ids = [b['beleg_id'] for b in ergebnis]
    doppelt = sorted({i for i in ids if ids.count(i) > 1})
    if doppelt:
        raise KlärungFehler(f'Belegfakten: Beleg-ID mehrfach: {", ".join(doppelt)}')
    return ergebnis


async def plane_import(db: aiosqlite.Connection, daten: dict, *, period_year: int,
                       period_index: int, quelle: str) -> ImportPlan:
    """Vergleicht die Datei mit dem Bestand des Monats. Neu wird nur, was fehlt; eine
    abweichende oder in FYNESTRA gelöschte Zeile ist eine Abweichung und hält den ganzen
    Import an - nach dem ersten Import ist die Datenbank die Wahrheit, nicht die Datei."""
    _periode_prüfen(period_year, period_index)
    plan = ImportPlan(period_year, period_index, quelle,
                      _blatt(daten, 'Klärungsbedarf'), _blatt(daten, 'Belegfakten'))
    if plan.datei_klärung is None and plan.datei_belegfakten is None:
        raise KlärungFehler('Die Datei enthält weder Klärungsbedarf noch Belegfakten')

    if plan.datei_klärung is not None:
        bestand = await _klärungen(
            db, "country = 'DE' AND period_year = ? AND period_index = ?",
            (period_year, period_index))
        for k in _datei_klärungen(plan.datei_klärung):
            gleich = [b for b in bestand if b['punkt'] == k['punkt']]
            lebend = [b for b in gleich if b['deleted_at'] is None]
            if lebend:
                b = lebend[0]
                # Die Position ist Blattlayout, kein Inhalt: rückt eine Zeile nach einer
                # Löschung auf, ist das keine Abweichung.
                felder = [f for f in KLÄRUNG_BEARBEITBAR if b[f] != k[f]]
                if felder:
                    plan.abweichungen.append(
                        f'Klärung "{k["punkt"]}": ' + '; '.join(
                            f'{f} FYNESTRA {b[f]!r} / Datei {k[f]!r}' for f in felder))
                else:
                    plan.unverändert += 1
            elif gleich:
                plan.abweichungen.append(
                    f'Klärung "{k["punkt"]}" ist in FYNESTRA gelöscht und wird nicht wiederbelebt')
            else:
                plan.klärungen_neu.append(k)

    if plan.datei_belegfakten is not None:
        bestand_b = await _belegfakten(
            db, "country = 'DE' AND period_year = ? AND period_index = ?",
            (period_year, period_index))
        for bf in _datei_belegfakten(plan.datei_belegfakten):
            gleich = [b for b in bestand_b if b['beleg_id'] == bf['beleg_id']]
            lebend = [b for b in gleich if b['deleted_at'] is None]
            if lebend:
                b = lebend[0]
                felder = [f for f in BELEGFAKT_SPALTEN if b[f] != bf[f]]
                if felder:
                    plan.abweichungen.append(
                        f'Belegfakt {bf["beleg_id"]}: ' + '; '.join(
                            f'{f} FYNESTRA {b[f]!r} / Datei {bf[f]!r}' for f in felder))
                else:
                    plan.unverändert += 1
            elif gleich:
                plan.abweichungen.append(
                    f'Belegfakt {bf["beleg_id"]} ist in FYNESTRA gelöscht und wird nicht '
                    'wiederbelebt')
            else:
                plan.belegfakten_neu.append(bf)
    return plan


async def führe_import_aus(db: aiosqlite.Connection, plan: ImportPlan) -> int:
    """Schreibt die neuen Zeilen samt Audit, ohne commit. Mit Abweichungen wird nichts
    geschrieben, damit kein halber Monat entsteht."""
    if plan.abweichungen:
        raise KlärungFehler('Import mit Abweichungen: ' + ' | '.join(plan.abweichungen))
    grund = f'Import {plan.quelle}'
    for k in plan.klärungen_neu:
        klärung_id = await _insert_klärung(
            db, period_year=plan.period_year, period_index=plan.period_index,
            position=k['position'], werte=k, quelle=plan.quelle)
        neu = await _klärung_holen(db, klärung_id)
        await append_audit(db, entity_type='tax_package_klaerung', entity_id=klärung_id,
                           action='create', after=_audit_sicht(neu, KLÄRUNG_BEARBEITBAR),
                           reason=grund)
    for bf in plan.belegfakten_neu:
        belegfakt_id = 'tpb-' + uuid.uuid4().hex[:12]
        await db.execute(
            f'INSERT INTO tax_package_belegfakt (id, country, period_year, period_kind, '
            f'period_index, position, {", ".join(BELEGFAKT_SPALTEN)}, quelle) VALUES '
            f"(?, 'DE', ?, 'monat', ?, ?, {', '.join('?' for _ in BELEGFAKT_SPALTEN)}, ?)",
            (belegfakt_id, plan.period_year, plan.period_index, bf['position'],
             *(bf[s] for s in BELEGFAKT_SPALTEN), plan.quelle),
        )
        neu = await _belegfakt_holen(db, belegfakt_id)
        await append_audit(db, entity_type='tax_package_belegfakt', entity_id=belegfakt_id,
                           action='create', after=_audit_sicht(neu, BELEGFAKT_SPALTEN),
                           reason=grund)
    return len(plan.klärungen_neu) + len(plan.belegfakten_neu)


async def zeilenvergleich(db: aiosqlite.Connection,
                          plan: ImportPlan) -> dict[str, Blattvergleich]:
    """Liest den Monat aus der Datenbank in Blattform zurück und vergleicht mit der Datei."""
    ergebnis: dict[str, Blattvergleich] = {}
    if plan.datei_klärung is not None:
        ist = klärung_blatt_zeilen(await list_klärungen(db, plan.period_year, plan.period_index))
        ergebnis['Klärungsbedarf'] = blatt_vergleichen(plan.datei_klärung, ist)
    if plan.datei_belegfakten is not None:
        ist = belegfakt_blatt_zeilen(
            await list_belegfakten(db, plan.period_year, plan.period_index))
        ergebnis['Belegfakten'] = blatt_vergleichen(plan.datei_belegfakten, ist)
    return ergebnis
