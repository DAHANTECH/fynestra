"""Eigene Rechnungen: Entwurf, Finalisieren mit lückenloser Nummer, Storno als Gegenbeleg.

Ein Entwurf (rechnung_entwurf) ist kein Beleg und zählt nirgends. Erst das Finalisieren legt eine
Ausgangsrechnung in belegtransaktion an (type='income', source='manual') und vergibt in derselben
Transaktion die nächste Nummer FYR-JJJJ-NNNN. Scheitert ein Schritt, bleibt die Nummer unverbraucht.
Ein Storno ist eine eigene Rechnung im selben Nummernkreis mit negativen Beträgen und Verweis auf das
Original; das Original bleibt unverändert (Trigger in Migration 116).

Beträge: Netto je Position kaufmännisch auf Cent, USt je Steuersatz aus der Summe der Nettobeträge
dieses Satzes (§ 14 Abs. 4 Nr. 8 UStG, EN 16931 BR-CO-17). FYNESTRA rechnet daraus keine
UStVA; die Kennzahlen bildet der Steuerpaket-Generator aus der Übergabedatei.
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional

import aiosqlite

from app.repositories.company_profile_repo import fetch_company_profile
from app.repositories.kundenansicht_repo import ist_b2b, normalisiere_land, normalisiere_ustidnr

PRAEFIX = 'FYR'
NUMMER_MUSTER = re.compile(r'^FYR-(\d{4})-(\d{4,})$')
STEUERFAELLE = ('inland', 'igl', 'ausfuhr', 'reverse_charge')
INLAND_SAETZE = (Decimal('0.19'), Decimal('0.07'))
NULL = Decimal('0')
CENT = Decimal('0.01')

# EU-Mitgliedstaaten (ISO 3166-1), ohne DE. Griechenland führt die USt-IdNr mit EL.
EU_OHNE_DE = frozenset({
    'AT', 'BE', 'BG', 'CY', 'CZ', 'DK', 'EE', 'ES', 'FI', 'FR', 'GR', 'HR', 'HU', 'IE', 'IT',
    'LT', 'LU', 'LV', 'MT', 'NL', 'PL', 'PT', 'RO', 'SE', 'SI', 'SK',
})
_UST_PRAEFIX = {'GR': 'EL'}

# Pflichthinweise je Steuerfall (§ 14a UStG); der Nutzer wählt den Fall, der Text ist fest.
PFLICHTHINWEIS = {
    'inland': None,
    'igl': 'Steuerfreie innergemeinschaftliche Lieferung (§ 4 Nr. 1 Buchst. b i. V. m. § 6a UStG).',
    'ausfuhr': 'Steuerfreie Ausfuhrlieferung (§ 4 Nr. 1 Buchst. a i. V. m. § 6 UStG).',
    'reverse_charge': 'Steuerschuldnerschaft des Leistungsempfängers (Reverse Charge).',
}
STEUERFALL_LABEL = {
    'inland': 'Inland (19 % oder 7 % je Position)',
    'igl': 'Innergemeinschaftliche Lieferung (steuerfrei)',
    'ausfuhr': 'Ausfuhr in ein Drittland (steuerfrei)',
    'reverse_charge': 'Reverse Charge (Steuerschuldnerschaft des Leistungsempfängers)',
}


class RechnungFehler(Exception):
    def __init__(self, status_code: int, detail: Any):
        self.status_code = status_code
        self.detail = detail
        super().__init__(str(detail))


@dataclass
class EntwurfPosition:
    description: str
    quantity: float
    unit_price_netto: float
    ust_rate: float
    einheit: str = 'Stk.'


def _d(wert: Any) -> Decimal:
    return Decimal(str(wert))


def cent(wert: Decimal) -> Decimal:
    return wert.quantize(CENT, rounding=ROUND_HALF_UP)


def _geld(wert: Decimal) -> str:
    betrag = cent(wert)
    return str(abs(betrag) if betrag == 0 else betrag)


def zeilen_ust(zeilen: list[tuple[Decimal, Decimal]]) -> list[Decimal]:
    """USt je Zeile aus (Netto, Satz), so verteilt, dass jede Satzgruppe genau die gruppenweise
    gerundete USt aus `berechne` ergibt (Kopf = Summe der Zeilen). Restcent gehen an die Zeilen, deren
    Einzelrundung am weitesten in Richtung der Differenz lag; bei Gleichstand an die frühere Zeile."""
    ergebnis = [cent(n * satz) for n, satz in zeilen]
    for satz in dict.fromkeys(satz for _, satz in zeilen):
        idx = [i for i, (_, s) in enumerate(zeilen) if s == satz]
        diff = cent(sum((zeilen[i][0] for i in idx), NULL) * satz) - sum((ergebnis[i] for i in idx), NULL)
        if not diff:
            continue
        richtung = 1 if diff > 0 else -1
        reihenfolge = sorted(idx, key=lambda i: -richtung * (zeilen[i][0] * satz - ergebnis[i]))
        for k in range(int(abs(diff) / CENT)):
            ergebnis[reihenfolge[k % len(reihenfolge)]] += richtung * CENT
    return ergebnis


def berechne(positionen: list[dict]) -> dict:
    """Positionen mit `quantity`, `unit_price_netto`, `ust_rate` -> Netto je Position, Gruppen
    je Satz, Summen. Alle Beträge als Decimal, auf Cent gerundet."""
    zeilen = []
    gruppen: dict[Decimal, Decimal] = {}
    for p in positionen:
        satz = _d(p['ust_rate'])
        netto = cent(_d(p['quantity']) * _d(p['unit_price_netto']))
        zeilen.append(netto)
        gruppen[satz] = gruppen.get(satz, NULL) + netto
    gruppen_liste = [
        {'ust_satz': satz, 'netto': netto, 'ust': cent(netto * satz)}
        for satz, netto in sorted(gruppen.items(), key=lambda kv: kv[0], reverse=True)
    ]
    netto = sum((g['netto'] for g in gruppen_liste), NULL)
    ust = sum((g['ust'] for g in gruppen_liste), NULL)
    return {'zeilen': zeilen, 'gruppen': gruppen_liste, 'netto': netto, 'ust': ust, 'brutto': netto + ust}


# ---------------------------------------------------------------------------
# Entwürfe
# ---------------------------------------------------------------------------

async def _entwurf_positionen(db: aiosqlite.Connection, entwurf_id: str) -> list[dict]:
    rows = await (await db.execute(
        'SELECT position_nr, description, quantity, einheit, unit_price_netto, ust_rate'
        ' FROM rechnung_entwurf_position WHERE entwurf_id = ? ORDER BY position_nr',
        (entwurf_id,))).fetchall()
    return [dict(r) for r in rows]


async def fetch_entwurf(db: aiosqlite.Connection, entwurf_id: str) -> Optional[dict]:
    row = await (await db.execute(
        'SELECT e.*, COALESCE(c.display_name, c.name) AS customer_name'
        ' FROM rechnung_entwurf e LEFT JOIN customer c ON c.id = e.customer_id WHERE e.id = ?',
        (entwurf_id,))).fetchone()
    if row is None:
        return None
    entwurf = dict(row)
    entwurf['positionen'] = await _entwurf_positionen(db, entwurf_id)
    summen = berechne(entwurf['positionen'])
    entwurf['netto'] = float(summen['netto'])
    entwurf['ust'] = float(summen['ust'])
    entwurf['brutto'] = float(summen['brutto'])
    return entwurf


async def fetch_entwuerfe(db: aiosqlite.Connection) -> list[dict]:
    rows = await (await db.execute(
        'SELECT e.id FROM rechnung_entwurf e ORDER BY e.updated_at DESC, e.created_at DESC')).fetchall()
    return [await fetch_entwurf(db, r['id']) for r in rows]


async def _positionen_schreiben(db: aiosqlite.Connection, entwurf_id: str,
                                positionen: list[EntwurfPosition]) -> None:
    await db.execute('DELETE FROM rechnung_entwurf_position WHERE entwurf_id = ?', (entwurf_id,))
    for nr, p in enumerate(positionen, start=1):
        await db.execute(
            'INSERT INTO rechnung_entwurf_position (id, entwurf_id, position_nr, description, quantity,'
            ' einheit, unit_price_netto, ust_rate) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (str(uuid.uuid4()), entwurf_id, nr, p.description.strip(), p.quantity,
             (p.einheit or 'Stk.').strip() or 'Stk.', p.unit_price_netto, p.ust_rate))


async def speichere_entwurf(db: aiosqlite.Connection, *, entwurf_id: Optional[str], customer_id: str,
                            steuerfall: str, leistungsdatum: Optional[str], titel: Optional[str],
                            notiz: Optional[str], zahlungsziel_tage: int,
                            positionen: list[EntwurfPosition]) -> Optional[dict]:
    """Legt einen Entwurf an (entwurf_id None) oder ersetzt ihn vollständig. None = nicht gefunden."""
    if steuerfall not in STEUERFAELLE:
        raise RechnungFehler(422, 'Unbekannter Steuerfall.')
    kunde = await (await db.execute('SELECT id FROM customer WHERE id = ?', (customer_id,))).fetchone()
    if kunde is None:
        raise RechnungFehler(422, 'Kunde nicht gefunden.')
    werte = (customer_id, steuerfall, leistungsdatum, (titel or '').strip() or None,
             (notiz or '').strip() or None, zahlungsziel_tage)
    if entwurf_id is None:
        entwurf_id = str(uuid.uuid4())
        await db.execute(
            'INSERT INTO rechnung_entwurf (id, customer_id, steuerfall, leistungsdatum, titel, notiz,'
            ' zahlungsziel_tage) VALUES (?, ?, ?, ?, ?, ?, ?)', (entwurf_id, *werte))
    else:
        cur = await db.execute(
            "UPDATE rechnung_entwurf SET customer_id = ?, steuerfall = ?, leistungsdatum = ?, titel = ?,"
            " notiz = ?, zahlungsziel_tage = ?, updated_at = datetime('now') WHERE id = ?",
            (*werte, entwurf_id))
        if cur.rowcount == 0:
            return None
    await _positionen_schreiben(db, entwurf_id, positionen)
    await db.commit()
    return await fetch_entwurf(db, entwurf_id)


async def lösche_entwurf(db: aiosqlite.Connection, entwurf_id: str) -> bool:
    await db.execute('DELETE FROM rechnung_entwurf_position WHERE entwurf_id = ?', (entwurf_id,))
    cur = await db.execute('DELETE FROM rechnung_entwurf WHERE id = ?', (entwurf_id,))
    await db.commit()
    return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Prüfung (Pflichtangaben § 14 Abs. 4 UStG, Steuerfall)
# ---------------------------------------------------------------------------

def _text(wert: Any) -> str:
    return str(wert or '').strip()


def verkaeufer_aus_profil(profil: Optional[dict]) -> dict:
    p = profil or {}
    return {
        'name': _text(p.get('company_name')),
        'inhaber': _text(p.get('inhaber')) or None,
        'rechtsform': _text(p.get('legal_form')) or None,
        'strasse': _text(p.get('strasse')),
        'plz': _text(p.get('plz')),
        'ort': _text(p.get('ort')),
        'land': normalisiere_land(p.get('land')) or 'DE',
        'email': _text(p.get('email')) or None,
        'st_nr': _text(p.get('st_nr_de')) or None,
        'ust_idnr': normalisiere_ustidnr(p.get('ust_idnr')),
        'iban': _text(p.get('iban')).replace(' ', '') or None,
        'bic': _text(p.get('bic')) or None,
        'bank': _text(p.get('bank_name')) or None,
    }


def kunde_aus_stamm(row: Optional[dict]) -> dict:
    k = row or {}
    return {
        'id': k.get('id'),
        # Gleiche Präzedenz wie fetch_customer_by_id/fetch_entwurf: korrigierter Anzeigename vor Importname.
        'name': _text(k.get('display_name')) or _text(k.get('name')),
        'zusatz': _text(k.get('contact_person')) or None,
        'strasse': _text(k.get('strasse')),
        'plz': _text(k.get('plz')),
        'ort': _text(k.get('ort')),
        'land': normalisiere_land(k.get('land')) or '',
        'ust_idnr': normalisiere_ustidnr(k.get('ust_idnr')),
        'email': _text(k.get('email')) or None,
    }


def _ustidnr_passt(ust_idnr: Optional[str], land: str) -> bool:
    if not ust_idnr or not ist_b2b(ust_idnr):
        return False
    return ust_idnr.startswith(_UST_PRAEFIX.get(land, land))


# In XML 1.0 unzulässige Steuerzeichen (Tab, Zeilenumbruch und Wagenrücklauf sind erlaubt).
_STEUERZEICHEN = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]')


def _steuerzeichen_befunde(**gruppen: Any) -> list[str]:
    """Texte, die eine E-Rechnung unerzeugbar machen, solange der Entwurf noch korrigierbar ist."""
    befunde = []
    for gruppe, werte in gruppen.items():
        if any(isinstance(w, str) and _STEUERZEICHEN.search(w) for w in werte):
            befunde.append(f'{gruppe}: enthält ein unzulässiges Steuerzeichen (für die E-Rechnung entfernen).')
    return befunde


def prüfe(*, steuerfall: str, leistungsdatum: Optional[str], positionen: list[dict], kunde: dict,
           verkaeufer: dict, reverse_charge_gesperrt: bool, freitexte: tuple = ()) -> list[str]:
    """Alle Gründe, warum der Entwurf so nicht finalisiert werden darf. Leer = finalisierbar."""
    fehler: list[str] = _steuerzeichen_befunde(
        **{'Unternehmensprofil': verkaeufer.values(), 'Kunde': kunde.values(),
           'Positionen': [w for p in positionen for w in (p.get('description'), p.get('einheit'))],
           'Titel oder Nachbemerkung': freitexte})
    for feld, label in (('name', 'Name'), ('strasse', 'Straße'), ('plz', 'PLZ'), ('ort', 'Ort')):
        if not verkaeufer.get(feld):
            fehler.append(f'Unternehmensprofil: {label} fehlt (§ 14 Abs. 4 Nr. 1 UStG).')
    if not (verkaeufer.get('st_nr') or verkaeufer.get('ust_idnr')):
        fehler.append('Unternehmensprofil: Steuernummer oder USt-IdNr fehlt (§ 14 Abs. 4 Nr. 2 UStG).')
    for feld, label in (('name', 'Name'), ('strasse', 'Straße'), ('plz', 'PLZ'), ('ort', 'Ort'),
                        ('land', 'Land')):
        if not kunde.get(feld):
            fehler.append(f'Kunde: {label} fehlt (§ 14 Abs. 4 Nr. 1 UStG).')
    try:
        if not leistungsdatum or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', leistungsdatum):
            raise ValueError
        date.fromisoformat(leistungsdatum)
    except ValueError:
        fehler.append('Leistungsdatum fehlt (§ 14 Abs. 4 Nr. 6 UStG).')
    if not positionen:
        fehler.append('Mindestens eine Position.')
    for p in positionen:
        if not _text(p.get('description')):
            fehler.append(f'Position {p.get("position_nr")}: Beschreibung fehlt.')
    if positionen and berechne(positionen)['netto'] <= 0:
        fehler.append('Rechnungsbetrag muss größer als 0 sein.')

    land = kunde.get('land') or ''
    saetze = {_d(p['ust_rate']) for p in positionen}
    if steuerfall == 'inland':
        if land in EU_OHNE_DE and not kunde.get('ust_idnr'):
            fehler.append('EU-Privatkunde (OSS, Steuersatz des Ziellands) ist kein Steuerfall eigener '
                          'Rechnungen; der Steuerpaket-Generator führt ihn nur über den Shop.')
        elif land != 'DE':
            fehler.append('Inland nur für Kunden in Deutschland; sonst igL, Ausfuhr oder Reverse Charge wählen.')
        if not saetze <= set(INLAND_SAETZE):
            fehler.append('Inland: jede Position mit 19 % oder 7 %.')
    elif steuerfall in ('igl', 'reverse_charge'):
        if land not in EU_OHNE_DE:
            fehler.append('Kunde muss in einem anderen EU-Staat sitzen.')
        if not _ustidnr_passt(kunde.get('ust_idnr'), land):
            fehler.append('Gültige USt-IdNr des Kunden im Format seines Landes fehlt (§ 14a UStG).')
        if not verkaeufer.get('ust_idnr'):
            fehler.append('Unternehmensprofil: eigene USt-IdNr fehlt (§ 14a UStG).')
        if saetze != {NULL}:
            fehler.append('Steuerfreie Rechnung: jede Position mit 0 %.')
        if steuerfall == 'reverse_charge' and reverse_charge_gesperrt:
            fehler.append('Reverse Charge ist im Steuerpaket-Generator noch nicht abgebildet (Kz 21/60); '
                          'Finalisieren im Echtbetrieb gesperrt.')
    elif steuerfall == 'ausfuhr':
        if not land or land == 'DE' or land in EU_OHNE_DE:
            fehler.append('Ausfuhr nur für Kunden außerhalb der EU.')
        if saetze != {NULL}:
            fehler.append('Steuerfreie Rechnung: jede Position mit 0 %.')
    else:
        fehler.append('Unbekannter Steuerfall.')
    return fehler


async def _kunde_row(db: aiosqlite.Connection, customer_id: str) -> Optional[dict]:
    row = await (await db.execute(
        'SELECT id, name, display_name, contact_person, strasse, plz, ort, land, ust_idnr, email,'
        ' merged_into_customer_id FROM customer WHERE id = ?', (customer_id,))).fetchone()
    return dict(row) if row else None


async def entwurf_prüfen(db: aiosqlite.Connection, entwurf_id: str, *,
                          reverse_charge_gesperrt: bool) -> Optional[list[str]]:
    entwurf = await fetch_entwurf(db, entwurf_id)
    if entwurf is None:
        return None
    kunde_row = await _kunde_row(db, entwurf['customer_id'])
    fehler = prüfe(steuerfall=entwurf['steuerfall'], leistungsdatum=entwurf['leistungsdatum'],
                    positionen=entwurf['positionen'], kunde=kunde_aus_stamm(kunde_row),
                    verkaeufer=verkaeufer_aus_profil(await fetch_company_profile(db)),
                    reverse_charge_gesperrt=reverse_charge_gesperrt,
                    freitexte=(entwurf['titel'], entwurf['notiz']))
    if kunde_row and kunde_row.get('merged_into_customer_id'):
        fehler.insert(0, 'Kunde wurde zusammengeführt; bitte den Zielkunden wählen.')
    return fehler


# ---------------------------------------------------------------------------
# Finalisieren und Storno
# ---------------------------------------------------------------------------

async def _schreibtransaktion(db: aiosqlite.Connection) -> None:
    if db.in_transaction:
        await db.commit()
    await db.execute('BEGIN IMMEDIATE')


async def _naechste_nummer(db: aiosqlite.Connection, jahr: int) -> tuple[str, int]:
    """Nächste laufende Nummer des Jahres; nur innerhalb der Schreibtransaktion aufrufen."""
    row = await (await db.execute(
        'SELECT letzte_nr FROM rechnung_nummernkreis WHERE jahr = ?', (jahr,))).fetchone()
    letzte = int(row['letzte_nr']) if row else 0
    maximum = (await (await db.execute(
        'SELECT COALESCE(MAX(laufnummer), 0) AS m, COUNT(*) AS n FROM eigene_rechnung WHERE jahr = ?',
        (jahr,))).fetchone())
    if int(maximum['m']) != letzte or int(maximum['n']) != letzte:
        raise RechnungFehler(409, f'Nummernkreis {jahr} ist nicht lückenlos (Zähler {letzte}, '
                                  f'Rechnungen {maximum["n"]}, höchste Nummer {maximum["m"]}).')
    neu = letzte + 1
    await db.execute(
        'INSERT INTO rechnung_nummernkreis (jahr, letzte_nr) VALUES (?, ?)'
        ' ON CONFLICT(jahr) DO UPDATE SET letzte_nr = excluded.letzte_nr', (jahr, neu))
    return f'{PRAEFIX}-{jahr}-{neu:04d}', neu


def _datum_de(iso: str) -> str:
    j, m, t = iso.split('-')
    return f'{t}.{m}.{j}'


def _dokument(*, nummer: str, art: str, rechnungsdatum: str, leistungsdatum: str,
              zahlungsziel_tage: int, steuerfall: str, titel: Optional[str], notiz: Optional[str],
              verkaeufer: dict, kunde: dict, positionen: list[dict], vorzeichen: int,
              storno_zu: Optional[dict]) -> dict:
    s = berechne(positionen)
    v = Decimal(vorzeichen)
    faellig = (date.fromisoformat(rechnungsdatum) + timedelta(days=zahlungsziel_tage)).isoformat()
    return {
        'version': 1,
        'nummer': nummer,
        'art': art,
        'rechnungsdatum': rechnungsdatum,
        'leistungsdatum': leistungsdatum,
        'zahlungsziel_tage': zahlungsziel_tage,
        'faellig_am': faellig,
        'steuerfall': steuerfall,
        'hinweis': PFLICHTHINWEIS[steuerfall],
        'titel': titel,
        'notiz': notiz,
        'storno_zu': storno_zu,
        'waehrung': 'EUR',
        'verkaeufer': verkaeufer,
        'kunde': kunde,
        'positionen': [
            {'nr': i, 'beschreibung': _text(p['description']), 'menge': str(_d(p['quantity'])),
             'einheit': _text(p.get('einheit')) or 'Stk.',
             'einzelpreis_netto': str(_d(p['unit_price_netto']) * v),
             'ust_satz': str(_d(p['ust_rate'])), 'netto': _geld(netto * v)}
            for i, (p, netto) in enumerate(zip(positionen, s['zeilen']), start=1)
        ],
        'gruppen': [{'ust_satz': str(g['ust_satz']), 'netto': _geld(g['netto'] * v),
                     'ust': _geld(g['ust'] * v)} for g in s['gruppen']],
        'summen': {'netto': _geld(s['netto'] * v), 'ust': _geld(s['ust'] * v),
                   'brutto': _geld(s['brutto'] * v)},
    }


async def _beleg_anlegen(db: aiosqlite.Connection, *, dok: dict, customer_id: str,
                         positionen: list[dict], art: str, storno_von: Optional[str],
                         entwurf_id: Optional[str], jahr: int, laufnummer: int) -> str:
    bt_id = str(uuid.uuid4())
    rd = dok['rechnungsdatum']
    summen = dok['summen']
    notes = '\n\n'.join(t for t in (dok['hinweis'], dok.get('notiz')) if t) or None
    if art == 'storno':
        verweis = f'Storno zu Rechnung {dok["storno_zu"]["nummer"]} vom {_datum_de(dok["storno_zu"]["rechnungsdatum"])}.'
        notes = '\n\n'.join(t for t in (verweis, notes) if t)
    await db.execute(
        'INSERT INTO belegtransaktion (id, type, customer_id, date, month, year, invoice_number, brutto,'
        ' netto, ust_amount, ust_rate, beleg_classification, payment_status, source, description,'
        " notes, is_cancelled, billing_land) VALUES (?, 'income', ?, ?, ?, ?, ?, ?, ?, ?, ?,"
        " 'rechnungsausgang', 'open', 'manual', ?, ?, 0, ?)",
        (bt_id, customer_id, rd, int(rd[5:7]), int(rd[:4]), dok['nummer'], float(summen['brutto']),
         float(summen['netto']), float(summen['ust']), float(positionen[0]['ust_rate']),
         dok.get('titel'), notes, dok['kunde'].get('land') or None))
    ust_je_zeile = zeilen_ust([(_d(p['netto']), _d(p['ust_satz'])) for p in dok['positionen']])
    for pos, ust in zip(dok['positionen'], ust_je_zeile):
        netto = _d(pos['netto'])
        await db.execute(
            'INSERT INTO belegtransaktion_position (id, belegtransaktion_id, position_nr, description,'
            ' quantity, unit_price_netto, ust_rate, total_netto, total_brutto)'
            ' VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (str(uuid.uuid4()), bt_id, pos['nr'], pos['beschreibung'], float(_d(pos['menge'])),
             float(_d(pos['einzelpreis_netto'])), float(_d(pos['ust_satz'])), float(netto),
             float(netto + ust)))
    await db.execute(
        'INSERT INTO eigene_rechnung (belegtransaktion_id, nummer, jahr, laufnummer, art, storno_von,'
        ' steuerfall, rechnungsdatum, leistungsdatum, zahlungsziel_tage, dokument_json, entwurf_id)'
        ' VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (bt_id, dok['nummer'], jahr, laufnummer, art, storno_von, dok['steuerfall'], rd,
         dok['leistungsdatum'], dok['zahlungsziel_tage'], json.dumps(dok, ensure_ascii=False, sort_keys=True),
         entwurf_id))
    return bt_id


def _ausgebbar(dok: dict) -> None:
    """Letzte Sperre vor dem unveränderlichen Anlegen: die E-Rechnung muss sich erzeugen lassen, sonst
    bliebe eine Rechnung ohne PDF/XML zurück. Der Entwurf bleibt bei 422 erhalten (Rollback)."""
    from app.services.eigene_rechnung_dokument import baue_xml
    try:
        baue_xml(dok)
    except Exception as exc:  # Schema-, Zeichen- oder Wertefehler der E-Rechnung
        raise RechnungFehler(422, [f'E-Rechnung nicht erzeugbar: {str(exc)[:200]}']) from None


async def finalisiere(db: aiosqlite.Connection, entwurf_id: str, *, heute: date,
                      reverse_charge_gesperrt: bool) -> str:
    """Prüft den Entwurf, vergibt die Nummer und legt die Rechnung an. Gibt die Beleg-ID zurück."""
    await _schreibtransaktion(db)
    try:
        entwurf = await fetch_entwurf(db, entwurf_id)
        if entwurf is None:
            raise RechnungFehler(404, 'Entwurf nicht gefunden.')
        kunde_row = await _kunde_row(db, entwurf['customer_id'])
        if kunde_row is None or kunde_row.get('merged_into_customer_id'):
            raise RechnungFehler(422, ['Kunde nicht gefunden oder zusammengeführt.'])
        kunde = kunde_aus_stamm(kunde_row)
        verkaeufer = verkaeufer_aus_profil(await fetch_company_profile(db))
        fehler = prüfe(steuerfall=entwurf['steuerfall'], leistungsdatum=entwurf['leistungsdatum'],
                        positionen=entwurf['positionen'], kunde=kunde, verkaeufer=verkaeufer,
                        reverse_charge_gesperrt=reverse_charge_gesperrt,
                        freitexte=(entwurf['titel'], entwurf['notiz']))
        if fehler:
            raise RechnungFehler(422, fehler)
        nummer, laufnummer = await _naechste_nummer(db, heute.year)
        dok = _dokument(nummer=nummer, art='rechnung', rechnungsdatum=heute.isoformat(),
                        leistungsdatum=entwurf['leistungsdatum'],
                        zahlungsziel_tage=int(entwurf['zahlungsziel_tage']),
                        steuerfall=entwurf['steuerfall'], titel=entwurf['titel'], notiz=entwurf['notiz'],
                        verkaeufer=verkaeufer, kunde=kunde, positionen=entwurf['positionen'],
                        vorzeichen=1, storno_zu=None)
        _ausgebbar(dok)
        bt_id = await _beleg_anlegen(db, dok=dok, customer_id=entwurf['customer_id'],
                                     positionen=entwurf['positionen'], art='rechnung', storno_von=None,
                                     entwurf_id=entwurf_id, jahr=heute.year, laufnummer=laufnummer)
        await db.execute('DELETE FROM rechnung_entwurf_position WHERE entwurf_id = ?', (entwurf_id,))
        await db.execute('DELETE FROM rechnung_entwurf WHERE id = ?', (entwurf_id,))
        await db.commit()
        return bt_id
    except BaseException:
        await db.rollback()
        raise


async def storniere(db: aiosqlite.Connection, bt_id: str, *, heute: date) -> str:
    """Legt die Stornorechnung (Gegenbeleg) zu einer eigenen Rechnung an; das Original bleibt."""
    await _schreibtransaktion(db)
    try:
        original = await (await db.execute(
            'SELECT er.*, bt.customer_id FROM eigene_rechnung er JOIN belegtransaktion bt'
            ' ON bt.id = er.belegtransaktion_id WHERE er.belegtransaktion_id = ?', (bt_id,))).fetchone()
        if original is None:
            raise RechnungFehler(404, 'Eigene Rechnung nicht gefunden.')
        if original['art'] != 'rechnung':
            raise RechnungFehler(409, 'Eine Stornorechnung kann nicht storniert werden.')
        schon = await (await db.execute(
            'SELECT nummer FROM eigene_rechnung WHERE storno_von = ?', (bt_id,))).fetchone()
        if schon is not None:
            raise RechnungFehler(409, f'Bereits storniert durch {schon["nummer"]}.')
        alt = json.loads(original['dokument_json'])
        verkaeufer = verkaeufer_aus_profil(await fetch_company_profile(db))
        # Verkäuferpflichtangaben nach dem Steuerfall des Originals (igL/RC verlangen die eigene USt-IdNr).
        fehler = [f for f in prüfe(steuerfall=alt['steuerfall'], leistungsdatum=alt['leistungsdatum'],
                                    positionen=[], kunde=alt['kunde'], verkaeufer=verkaeufer,
                                    reverse_charge_gesperrt=False)
                  if f.startswith('Unternehmensprofil')]
        if fehler:
            raise RechnungFehler(422, fehler)
        positionen = [{'description': p['beschreibung'], 'quantity': p['menge'], 'einheit': p['einheit'],
                       'unit_price_netto': str(abs(_d(p['einzelpreis_netto']))),
                       'ust_rate': p['ust_satz']} for p in alt['positionen']]
        nummer, laufnummer = await _naechste_nummer(db, heute.year)
        dok = _dokument(nummer=nummer, art='storno', rechnungsdatum=heute.isoformat(),
                        leistungsdatum=alt['leistungsdatum'], zahlungsziel_tage=0,
                        steuerfall=alt['steuerfall'], titel=alt.get('titel'), notiz=None,
                        verkaeufer=verkaeufer, kunde=alt['kunde'], positionen=positionen,
                        vorzeichen=-1,
                        storno_zu={'nummer': alt['nummer'], 'rechnungsdatum': alt['rechnungsdatum']})
        _ausgebbar(dok)
        neu_id = await _beleg_anlegen(db, dok=dok, customer_id=original['customer_id'],
                                      positionen=positionen, art='storno', storno_von=bt_id,
                                      entwurf_id=None, jahr=heute.year, laufnummer=laufnummer)
        await db.commit()
        return neu_id
    except BaseException:
        await db.rollback()
        raise


# ---------------------------------------------------------------------------
# Lesen
# ---------------------------------------------------------------------------

_LISTE_SQL = """
    SELECT er.belegtransaktion_id AS id, er.nummer, er.art, er.steuerfall, er.rechnungsdatum,
           er.leistungsdatum, er.dokument_json, er.storno_von,
           (SELECT o.nummer FROM eigene_rechnung o WHERE o.belegtransaktion_id = er.storno_von) AS storno_zu_nummer,
           (SELECT s.nummer FROM eigene_rechnung s WHERE s.storno_von = er.belegtransaktion_id) AS storniert_durch,
           bt.customer_id, bt.netto, bt.ust_amount, bt.brutto, bt.payment_status, bt.bezahlt_am,
           d.pdf_sha256
      FROM eigene_rechnung er
      JOIN belegtransaktion bt ON bt.id = er.belegtransaktion_id
      LEFT JOIN eigene_rechnung_dokument d ON d.belegtransaktion_id = er.belegtransaktion_id
"""


def _zeile(r) -> dict:
    dok = json.loads(r['dokument_json'])
    return {
        'id': r['id'], 'nummer': r['nummer'], 'art': r['art'], 'steuerfall': r['steuerfall'],
        'rechnungsdatum': r['rechnungsdatum'], 'leistungsdatum': r['leistungsdatum'],
        'storno_zu_nummer': r['storno_zu_nummer'], 'storniert_durch': r['storniert_durch'],
        'customer_id': r['customer_id'], 'kunde_name': dok['kunde']['name'],
        'netto': float(r['netto']), 'ust': float(r['ust_amount']), 'brutto': float(r['brutto']),
        'payment_status': r['payment_status'], 'bezahlt_am': r['bezahlt_am'],
        'pdf_sha256': r['pdf_sha256'], 'dokument': dok,
    }


async def fetch_eigene_rechnungen(db: aiosqlite.Connection, jahr: Optional[int] = None) -> list[dict]:
    sql = _LISTE_SQL + (' WHERE er.jahr = ?' if jahr else '') + ' ORDER BY er.jahr DESC, er.laufnummer DESC'
    rows = await (await db.execute(sql, (jahr,) if jahr else ())).fetchall()
    return [_zeile(r) for r in rows]


async def fetch_eigene_rechnung(db: aiosqlite.Connection, bt_id: str) -> Optional[dict]:
    row = await (await db.execute(_LISTE_SQL + ' WHERE er.belegtransaktion_id = ?', (bt_id,))).fetchone()
    return _zeile(row) if row else None


async def ist_eigene_rechnung(db: aiosqlite.Connection, bt_id: str) -> bool:
    row = await (await db.execute(
        'SELECT 1 FROM eigene_rechnung WHERE belegtransaktion_id = ?', (bt_id,))).fetchone()
    return row is not None


def ist_eigene_nummer(nummer: Optional[str]) -> bool:
    return bool(nummer) and str(nummer).strip().upper().startswith(f'{PRAEFIX}-')
