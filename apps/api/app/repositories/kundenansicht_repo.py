"""
Kundenansicht: Land, B2B, PLZ-Umkreis, Produktfilter und Empfängerliste für Brevo.

Eine Wahrheit für die Kundenmenge: die Ansicht liest den Kundenstamm über `fetch_customers`
(dieselbe Auswahl wie die Kundenliste, ohne zusammengeführte Dubletten und reine Lieferanten).
Zusammenfassung und Liste entstehen in EINEM Durchlauf aus derselben Zeilenmenge.

Empfängerliste: FYNESTRA nimmt nie eine Einwilligung an. Exportfähig ist nur, wer
- einen Einwilligungsnachweis mit Quelle und Datum in `customer_marketing_consent` hat
  (Migration 115) und keinen Widerspruch, oder
- alle vier Voraussetzungen des § 7 Abs. 3 UWG aus den Daten belegt. Zwei davon (Werbung für
  eigene ähnliche Waren, Hinweis auf das Widerspruchsrecht bei der Erhebung) stehen in keiner
  Kundenquelle; die Bestandskundenausnahme bleibt deshalb "nicht belegbar", bis eine solche
  Quelle existiert.
Alle übrigen Kontakte zählen als "Grundlage fehlt".

Karte: Koordinaten nur aus der lokalen Datei `app/geodaten/plz_schwerpunkte.csv` (GeoNames,
CC BY 4.0). Keine Adresse verlässt das Gerät.
"""
from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Optional

import aiosqlite

from app.repositories.customer_repo import fetch_customers

_GEODATEI = Path(__file__).resolve().parent.parent / 'geodaten' / 'plz_schwerpunkte.csv'
_PLZ_FORMAT = {'DE': re.compile(r'^\d{5}$'), 'AT': re.compile(r'^\d{4}$'), 'CH': re.compile(r'^\d{4}$')}
_PLZ_PRAEFIX = re.compile(r'^(?:D|DE|A|AT|CH)\s*-\s*', re.I)
# Formale Struktur je Land (EU-Mitgliedstaaten, Nordirland XI, Schweiz CHE). Keine Online-Prüfung:
# es geht um den Aufbau, nicht um die Existenz der Nummer.
_UST_IDNR = re.compile(r'^(?:' + '|'.join((
    r'ATU\d{8}', r'BE[01]\d{9}', r'BG\d{9,10}', r'CY\d{8}[A-Z]', r'CZ\d{8,10}', r'DE\d{9}',
    r'DK\d{8}', r'EE\d{9}', r'EL\d{9}', r'ES[A-Z0-9]\d{7}[A-Z0-9]', r'FI\d{8}',
    r'FR[A-HJ-NP-Z0-9]{2}\d{9}', r'HR\d{11}', r'HU\d{8}', r'IE\d{7}[A-W][A-I]?',
    r'IE\d[A-Z+*]\d{5}[A-W]', r'IT\d{11}', r'LT(?:\d{9}|\d{12})', r'LU\d{8}', r'LV\d{11}',
    r'MT\d{8}', r'NL\d{9}B\d{2}', r'PL\d{10}', r'PT\d{9}', r'RO\d{2,10}', r'SE\d{12}',
    r'SI\d{8}', r'SK\d{10}', r'XI(?:\d{9}|\d{12}|GD\d{3}|HA\d{3})', r'CHE\d{9}(?:MWST|TVA|IVA)?',
)) + r')$')
# Ein führendes =, +, - würde der Formelschutz im CSV verändern; solche Adressen gelten als
# ungültig, statt verändert exportiert zu werden (Codex P2).
_EMAIL = re.compile(r'^[^@\s=+\-][^@\s]*@[^@\s]+\.[^@\s]+$')

GRUNDLAGEN = ('einwilligung', 'bestandskunde_7_3', 'widerspruch', 'grundlage_fehlt', 'ohne_email')
EXPORTBEREIT = ('einwilligung', 'bestandskunde_7_3')
RADIUS_MAX_KM = 1000.0
UWG_LABEL = {
    'verkauf': 'E-Mail aus Verkauf',
    'gleichartige_waren': 'eigene ähnliche Waren',
    'kein_widerspruch': 'kein Widerspruch',
    'hinweis_bei_erhebung': 'Hinweis bei Erhebung',
}


# ---------------------------------------------------------------------------
# Normalisierung
# ---------------------------------------------------------------------------

def normalisiere_land(wert: Optional[str]) -> Optional[str]:
    text = str(wert or '').strip().upper()
    return text or None


def normalisiere_ustidnr(wert: Optional[str]) -> Optional[str]:
    text = re.sub(r'[\s.\-/]', '', str(wert or '')).upper()
    return text or None


def ist_b2b(ust_idnr: Optional[str]) -> bool:
    """B2B heißt hier: eine USt-IdNr im Format ihres Landes liegt vor. Keine Annahme aus dem Namen."""
    text = normalisiere_ustidnr(ust_idnr)
    return bool(text and _UST_IDNR.match(text))


def normalisiere_email(wert: Optional[str]) -> Optional[str]:
    text = str(wert or '').strip().lower()
    return text if _EMAIL.match(text) else None


def normalisiere_plz(land: Optional[str], plz: Optional[str]) -> Optional[str]:
    land_n = normalisiere_land(land)
    muster = _PLZ_FORMAT.get(land_n or '')
    if muster is None:
        return None
    text = _PLZ_PRAEFIX.sub('', str(plz or '').strip()).replace(' ', '')
    return text if muster.match(text) else None


# ---------------------------------------------------------------------------
# Geodaten
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def plz_schwerpunkte() -> dict[tuple[str, str], tuple[float, float]]:
    out: dict[tuple[str, str], tuple[float, float]] = {}
    with _GEODATEI.open(encoding='utf-8', newline='') as fh:
        for row in csv.DictReader(fh, delimiter=';'):
            out[(row['land'], row['plz'])] = (float(row['lat']), float(row['lon']))
    return out


def koordinate(land: Optional[str], plz: Optional[str]) -> Optional[tuple[float, float]]:
    land_n = normalisiere_land(land)
    plz_n = normalisiere_plz(land_n, plz)
    if not land_n or not plz_n:
        return None
    return plz_schwerpunkte().get((land_n, plz_n))


def entfernung_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6371.0088 * math.asin(min(1.0, math.sqrt(h)))


# ---------------------------------------------------------------------------
# Ergebnis-Typen
# ---------------------------------------------------------------------------

@dataclass
class UwgKriterium:
    belegt: Optional[bool]
    text: str


@dataclass
class KundenansichtKunde:
    id: str
    name: str
    email: Optional[str]
    kontaktperson: Optional[str]
    plz: Optional[str]
    ort: Optional[str]
    land: Optional[str]
    ust_idnr: Optional[str]
    b2b: bool
    produkte: list[str]
    lat: Optional[float]
    lon: Optional[float]
    karten_plz: Optional[str]
    entfernung_km: Optional[float]
    grundlage: str
    grundlage_text: str
    nachweis_quelle: Optional[str] = None
    nachweis_datum: Optional[str] = None
    uwg_7_3: dict[str, UwgKriterium] = field(default_factory=dict)


@dataclass
class Kundenansicht:
    gesamt: int
    je_land: list[tuple[str, int]]
    b2b_mit_ustidnr: int
    mit_koordinate: int
    ohne_koordinate: int
    grundlagen: dict[str, int]
    exportbereit: int
    produkte: list[str]
    laender: list[str]
    einwilligungsnachweise: int
    widersprüche: int
    kunden: list[KundenansichtKunde]
    zentrum: Optional[tuple[float, float]] = None


# ---------------------------------------------------------------------------
# Einwilligungsnachweise
# ---------------------------------------------------------------------------

async def lade_nachweise(db: aiosqlite.Connection) -> dict[str, aiosqlite.Row]:
    async with db.execute(
        'SELECT email, status, quelle, nachweis_datum FROM customer_marketing_consent'
    ) as cur:
        rows = await cur.fetchall()
    return {str(r['email']): r for r in rows}


def _uwg_kriterien(hat_shopkauf: bool, widerspruch: bool) -> dict[str, UwgKriterium]:
    return {
        'verkauf': UwgKriterium(
            hat_shopkauf,
            'Bezahlte Shop-Bestellung vorhanden.' if hat_shopkauf
            else 'Keine bezahlte Shop-Bestellung: E-Mail nicht im Zusammenhang mit einem Verkauf belegt.'),
        'gleichartige_waren': UwgKriterium(
            None, 'Hängt vom Inhalt der Werbung ab; aus den Kundendaten nicht belegbar.'),
        'kein_widerspruch': UwgKriterium(
            False if widerspruch else None,
            'Widerspruch liegt vor.' if widerspruch
            else 'Keine vollständige Widerspruchsliste in FYNESTRA; Widerspruchsfreiheit nicht belegt.'),
        'hinweis_bei_erhebung': UwgKriterium(
            None, 'Ob beim Kauf auf das Widerspruchsrecht hingewiesen wurde, steht nicht in den Daten.'),
    }


def bestimme_grundlage(email: Optional[str], nachweis, hat_shopkauf: bool
                       ) -> tuple[str, str, dict[str, UwgKriterium]]:
    widerspruch = bool(nachweis is not None and nachweis['status'] == 'widerspruch')
    kriterien = _uwg_kriterien(hat_shopkauf, widerspruch)
    if email is None:
        return 'ohne_email', 'Keine gültige E-Mail-Adresse.', kriterien
    if widerspruch:
        return ('widerspruch',
                f"Widerspruch vom {nachweis['nachweis_datum']} (Quelle: {nachweis['quelle']}).",
                kriterien)
    if nachweis is not None and nachweis['status'] == 'einwilligung':
        return ('einwilligung',
                f"Einwilligung vom {nachweis['nachweis_datum']} (Quelle: {nachweis['quelle']}).",
                kriterien)
    if all(k.belegt is True for k in kriterien.values()):
        return 'bestandskunde_7_3', 'Alle vier Voraussetzungen des § 7 Abs. 3 UWG belegt.', kriterien
    fehlend = [UWG_LABEL[name] for name, k in kriterien.items() if k.belegt is not True]
    return ('grundlage_fehlt',
            'Keine Einwilligung nachgewiesen; § 7 Abs. 3 UWG nicht belegbar (offen: '
            + ', '.join(fehlend) + ').',
            kriterien)


# ---------------------------------------------------------------------------
# Ansicht
# ---------------------------------------------------------------------------

async def lade_kundenansicht(
    db: aiosqlite.Connection,
    *,
    land: Optional[str] = None,
    produkt: Optional[str] = None,
    zentrum_land: Optional[str] = None,
    zentrum_plz: Optional[str] = None,
    radius_km: Optional[float] = None,
) -> Kundenansicht:
    """Kunden mit Filtern. Wirft ValueError bei ungültigem Umkreis."""
    zentrum: Optional[tuple[float, float]] = None
    if radius_km is not None or zentrum_plz:
        if radius_km is None or not zentrum_plz:
            raise ValueError('Für den Umkreis PLZ und Radius angeben.')
        if not (0 < radius_km <= RADIUS_MAX_KM):
            raise ValueError(f'Radius muss zwischen 0 und {RADIUS_MAX_KM:.0f} km liegen.')
        zentrum = koordinate(zentrum_land or 'DE', zentrum_plz)
        if zentrum is None:
            raise ValueError('PLZ für den Umkreis ist in den lokalen Geodaten nicht bekannt.')

    land_filter = normalisiere_land(land)
    produkt_filter = str(produkt or '').strip().casefold() or None

    kunden_alle = await fetch_customers(db, limit=1_000_000, sort='name', direction='asc')
    nachweise = await lade_nachweise(db)

    produkte: dict[str, str] = {}
    laender: set[str] = set()
    for k in kunden_alle:
        laender.add(normalisiere_land(k.land) or 'UNBEKANNT')
        for name in k.products:
            produkte.setdefault(name.casefold(), name)

    zeilen: list[KundenansichtKunde] = []
    for k in kunden_alle:
        land_n = normalisiere_land(k.land)
        if land_filter is not None and (land_n or 'UNBEKANNT') != land_filter:
            continue
        if produkt_filter is not None and produkt_filter not in {p.casefold() for p in k.products}:
            continue
        koord = koordinate(land_n, k.plz)
        abstand = None
        if zentrum is not None:
            if koord is None:
                continue
            abstand = entfernung_km(zentrum, koord)
            if abstand > radius_km:  # type: ignore[operator]
                continue
        email = normalisiere_email(k.email)
        nachweis = nachweise.get(email) if email else None
        hat_shopkauf = any(o.paid for o in k.order_history)
        grundlage, text, kriterien = bestimme_grundlage(email, nachweis, hat_shopkauf)
        zeilen.append(KundenansichtKunde(
            id=k.id,
            name=k.name,
            email=email,
            kontaktperson=k.contact_person,
            plz=k.plz,
            ort=k.ort,
            land=land_n,
            ust_idnr=k.ust_idnr,
            b2b=ist_b2b(k.ust_idnr),
            produkte=list(k.products),
            lat=koord[0] if koord else None,
            lon=koord[1] if koord else None,
            karten_plz=normalisiere_plz(land_n, k.plz) if koord else None,
            entfernung_km=round(abstand, 1) if abstand is not None else None,
            grundlage=grundlage,
            grundlage_text=text,
            nachweis_quelle=nachweis['quelle'] if nachweis is not None and grundlage in ('einwilligung', 'widerspruch') else None,
            nachweis_datum=nachweis['nachweis_datum'] if nachweis is not None and grundlage in ('einwilligung', 'widerspruch') else None,
            uwg_7_3=kriterien,
        ))

    ansicht = fasse_zusammen(zeilen, sorted(produkte.values(), key=str.casefold), sorted(laender),
                             nachweise)
    ansicht.zentrum = zentrum
    return ansicht


def fasse_zusammen(zeilen: list[KundenansichtKunde], produkte: list[str], laender: list[str],
                   nachweise: dict) -> Kundenansicht:
    """Alle Zähler aus genau der Zeilenmenge, die auch als Liste ausgeliefert wird."""
    je_land: dict[str, int] = {}
    grundlagen = {g: 0 for g in GRUNDLAGEN}
    for z in zeilen:
        je_land[z.land or 'UNBEKANNT'] = je_land.get(z.land or 'UNBEKANNT', 0) + 1
        grundlagen[z.grundlage] += 1
    mit_koordinate = sum(1 for z in zeilen if z.lat is not None)
    return Kundenansicht(
        gesamt=len(zeilen),
        je_land=sorted(je_land.items(), key=lambda kv: (-kv[1], kv[0])),
        b2b_mit_ustidnr=sum(1 for z in zeilen if z.b2b),
        mit_koordinate=mit_koordinate,
        ohne_koordinate=len(zeilen) - mit_koordinate,
        grundlagen=grundlagen,
        exportbereit=sum(grundlagen[g] for g in EXPORTBEREIT),
        produkte=produkte,
        laender=laender,
        einwilligungsnachweise=sum(1 for r in nachweise.values() if r['status'] == 'einwilligung'),
        widersprüche=sum(1 for r in nachweise.values() if r['status'] == 'widerspruch'),
        kunden=zeilen,
    )


# ---------------------------------------------------------------------------
# Nachweis-Import
# ---------------------------------------------------------------------------

_STATUS_ALIAS = {
    'einwilligung': 'einwilligung',
    'widerspruch': 'widerspruch',
}


def _datum(wert: str) -> Optional[str]:
    text = wert.strip()
    # Ganzer Wert: Datum, optional mit Uhrzeit (Exporte führen oft einen Zeitstempel).
    m = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})'
                     r'(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?', text)
    if m:
        j, mo, t = m.groups()
    else:
        m = re.fullmatch(r'(\d{1,2})\.(\d{1,2})\.(\d{4})', text)
        if not m:
            return None
        t, mo, j = m.groups()
    try:
        return date(int(j), int(mo), int(t)).isoformat()
    except ValueError:
        return None


@dataclass
class NachweisImport:
    neu: int = 0
    aktualisiert: int = 0
    gleich_geblieben: int = 0
    fehler: list[str] = field(default_factory=list)


def _gewinnt(neu: tuple[str, str], alt: tuple[str, str]) -> bool:
    """Neuerer Nachweis gewinnt; am selben Tag gewinnt der Widerspruch."""
    (status_n, datum_n), (status_a, datum_a) = neu, alt
    if datum_n != datum_a:
        return datum_n > datum_a
    return status_n == 'widerspruch' and status_a != 'widerspruch'


async def importiere_nachweise(db: aiosqlite.Connection, zeilen: list[dict[str, str]],
                               datei: Optional[str]) -> NachweisImport:
    """Zeilen mit email, status (einwilligung|widerspruch), quelle, datum. Ohne Quelle oder
    Datum wird nichts übernommen: ein Nachweis ohne Herkunft ist keiner."""
    out = NachweisImport()
    gültige_zeilen: dict[str, tuple[str, str, str]] = {}
    for nr, zeile in enumerate(zeilen, start=2):
        email = normalisiere_email(zeile.get('email'))
        status = _STATUS_ALIAS.get(str(zeile.get('status') or '').strip().lower())
        quelle = str(zeile.get('quelle') or '').strip()
        datum = _datum(str(zeile.get('datum') or ''))
        if email is None:
            out.fehler.append(f'Zeile {nr}: E-Mail fehlt oder ist ungültig.')
            continue
        if status is None:
            out.fehler.append(f'Zeile {nr}: Status muss "einwilligung" oder "widerspruch" sein.')
            continue
        if not quelle:
            out.fehler.append(f'Zeile {nr}: Quelle fehlt.')
            continue
        if len(quelle) > 300:
            out.fehler.append(f'Zeile {nr}: Quelle ist länger als 300 Zeichen.')
            continue
        if datum is None:
            out.fehler.append(f'Zeile {nr}: Datum fehlt oder ist ungültig (JJJJ-MM-TT oder TT.MM.JJJJ).')
            continue
        if datum > date.today().isoformat():
            out.fehler.append(f'Zeile {nr}: Datum liegt in der Zukunft.')
            continue
        bisher = gültige_zeilen.get(email)
        if bisher is None or _gewinnt((status, datum), (bisher[0], bisher[2])):
            gültige_zeilen[email] = (status, quelle, datum)

    # Jede Entscheidung fällt in EINER Anweisung in der Datenbank: zwei überlappende Importe
    # können so keinen neueren Nachweis mit einem älteren überschreiben (Codex P1).
    for email, (status, quelle, datum) in gültige_zeilen.items():
        cur = await db.execute(
            'INSERT INTO customer_marketing_consent (email, status, quelle, nachweis_datum, import_datei)'
            ' VALUES (?, ?, ?, ?, ?) ON CONFLICT(email) DO NOTHING',
            (email, status, quelle, datum, datei),
        )
        if cur.rowcount == 1:
            out.neu += 1
            continue
        cur = await db.execute(
            "UPDATE customer_marketing_consent SET status = ?, quelle = ?, nachweis_datum = ?,"
            " import_datei = ?, importiert_am = datetime('now')"
            " WHERE email = ? AND (nachweis_datum < ?"
            "   OR (nachweis_datum = ? AND ? = 'widerspruch' AND status != 'widerspruch'))",
            (status, quelle, datum, datei, email, datum, datum, status),
        )
        if cur.rowcount == 1:
            out.aktualisiert += 1
        else:
            out.gleich_geblieben += 1
    return out
