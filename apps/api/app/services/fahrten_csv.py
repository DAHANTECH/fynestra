"""CSV-Einlesen ohne Datenbank, Rohwerte in Fehlermeldungen oder Schätzungen."""
import csv
import hashlib
import io
import json
import re
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation

from app.services.fahrten_bank import tankung_aus_bank


class CsvFehler(ValueError):
    pass


def datum(wert: str) -> str:
    for muster in ('%d.%m.%Y', '%Y-%m-%d'):
        try:
            return datetime.strptime(wert.strip(), muster).date().isoformat()
        except ValueError:
            pass
    raise CsvFehler('Datum fehlt oder ist ungültig.')


def uhrzeit(wert: str) -> str | None:
    if not wert.strip():
        return None
    try:
        return datetime.strptime(wert.strip(), '%H:%M').strftime('%H:%M')
    except ValueError:
        raise CsvFehler('Uhrzeit ist ungültig.') from None


def zahl(wert: str) -> Decimal:
    wert = re.sub(r'\s*km$', '', wert.strip(), flags=re.I)
    if not re.fullmatch(r'[+-]?(?:\d+(?:[.,]\d+)?|\d{1,3}(?:\.\d{3})+,\d+)', wert):
        raise CsvFehler('Zahl fehlt oder ist ungültig.')
    if ',' in wert:
        wert = wert.replace('.', '').replace(',', '.')
    try:
        z = Decimal(wert)
        if not z.is_finite() or abs(z) >= Decimal('1000000000'):
            raise CsvFehler('Zahl liegt außerhalb des zulässigen Bereichs.')
        return z
    except InvalidOperation:
        raise CsvFehler('Zahl ist ungültig.') from None


def betrieblich(wert: str) -> int:
    if wert.casefold() in ('ja', '1', 'true', 'geschäftlich', 'betrieblich'):
        return 1
    if wert.casefold() in ('nein', '0', 'false', 'privat'):
        return 0
    raise CsvFehler('Betriebliche Zuordnung fehlt oder ist ungültig.')


def _fahrt(r: dict) -> dict:
    km = zahl(r['km'])
    if not 0 <= km < 5000:
        raise CsvFehler('Kilometer müssen zwischen 0 und weniger als 5000 liegen.')
    return dict(datum=datum(r['datum']), abfahrt=uhrzeit(r.get('abfahrt', '')),
                ankunft=uhrzeit(r.get('ankunft', '')), start=r.get('start', ''),
                ziel=r.get('ziel', ''), km=str(km), zweck=r.get('zweck', ''),
                betrieblich=betrieblich(r['betrieblich']), quelle='csv', quelldatei='')


def _tankung(r: dict) -> dict:
    waehrung = r.get('waehrung', '') or 'EUR'
    if not re.fullmatch('[A-Za-z]{3}', waehrung):
        raise CsvFehler('Währung muss aus drei Buchstaben bestehen.')
    return dict(datum=datum(r['datum']), uhrzeit=uhrzeit(r.get('uhrzeit', '')),
                ort=r.get('ort', ''), betrag=str(abs(zahl(r['betrag']))),
                anbieter=r.get('anbieter', ''), plz=r.get('plz', ''),
                buchungstag=datum(r['buchungstag']) if r.get('buchungstag') else None,
                waehrung=waehrung.upper(), quelle='csv')


def _bank(r: dict) -> dict:
    if 'betrag' in r:
        betrag = zahl(r['betrag'])
        richtung = 'outflow' if betrag < 0 else 'inflow'
    else:
        soll = zahl(r['soll']) if r.get('soll') else Decimal(0)
        haben = zahl(r['haben']) if r.get('haben') else Decimal(0)
        if soll and haben:
            raise CsvFehler('Soll und Haben sind gleichzeitig befüllt.')
        betrag, richtung = abs(soll or haben), 'outflow' if soll else 'inflow'
    t = tankung_aus_bank(dict(date=datum(r['datum']), amount=str(abs(betrag)),
                             direction=richtung, purpose=r['verwendungszweck'],
                             counterparty=r['empfänger']))
    if not t:
        raise CsvFehler('Keine ausgehende Tankbuchung erkennbar.')
    t.pop('bank_transaction_id')
    t['quelle'] = 'csv'
    return t


def parse_csv(inhalt: bytes, art: str) -> dict:
    if art not in ('fahrten', 'tankbuchungen'):
        raise CsvFehler('Unbekannte Importart.')
    try:
        text = inhalt.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise CsvFehler('Datei muss UTF-8 verwenden.') from None
    if '\x00' in text or not text.strip():
        raise CsvFehler('CSV-Datei ist leer oder ungültig.')
    kopf = text.splitlines()[0]
    trenner = ';' if kopf.count(';') > kopf.count(',') else ','
    reader = csv.reader(io.StringIO(text), delimiter=trenner, strict=True)
    try:
        original = [s.strip().casefold() for s in next(reader)]
        alias = {'von': 'start', 'nach': 'ziel', 'strecke': 'km', 'strecke (km)': 'km',
                 'typ': 'betrieblich', 'stopp': 'ankunft', 'stop': 'ankunft', 'ende': 'ankunft',
                 'buchungsdatum': 'datum', 'buchungstag': 'datum',
                 'empfängername/auftraggeber': 'empfänger', 'empfaenger_auftraggeber': 'empfänger',
                 'betrag in eur': 'betrag', 'währung': 'waehrung'}
        bank = art == 'tankbuchungen' and 'verwendungszweck' in original
        # Im Modulformat ist start ein Ort; mit Von oder Stopp ist Start eine Zeit.
        spalten = [('abfahrt' if s == 'start' and
                    ('von' in original or 'stopp' in original or 'stop' in original)
                    else alias.get(s, s)) for s in original]
        if not bank:
            spalten = ['buchungstag' if s == 'buchungstag' else mapped
                       for s, mapped in zip(original, spalten)]
        pflicht = {'datum', 'km', 'betrieblich'} if art == 'fahrten' else {'datum', 'betrag'}
        if bank:
            pflicht = {'datum', 'empfänger', 'verwendungszweck'}
            if not ('betrag' in spalten or {'soll', 'haben'} <= set(spalten)):
                raise CsvFehler('Pflichtspalte für den Bankbetrag fehlt.')
        if not pflicht <= set(spalten) or len(set(spalten)) != len(spalten):
            raise CsvFehler('Pflichtspalte fehlt oder Kopfzeile ist mehrdeutig.')
        zeilen, warnungen, summen, laufnummern = [], [], [], Counter()
        for nr, werte in enumerate(reader, 2):
            if not any(w.strip() for w in werte):
                continue
            try:
                if len(werte) != len(spalten) or any(len(w) > 2000 for w in werte):
                    raise CsvFehler('Spaltenzahl oder Feldlänge ist ungültig.')
                r = dict(zip(spalten, (w.strip() for w in werte)))
                if art == 'fahrten' and r['datum'].casefold() == 'gesamt':
                    summen.append(zahl(r['km']))
                    continue
                daten = _fahrt(r) if art == 'fahrten' else _bank(r) if bank else _tankung(r)
                norm = {k: (str(Decimal(v).normalize()) if k in ('km', 'betrag') else v)
                        for k, v in daten.items()}
                basis = hashlib.sha1(json.dumps(norm, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                laufnummern[basis] += 1
                daten['import_key'] = f'{basis}-{laufnummern[basis]}'
                zeilen.append(dict(zeile=nr, status='neu', grund='', daten=daten))
            except CsvFehler as e:
                zeilen.append(dict(zeile=nr, status='fehler', grund=str(e), daten=None))
        km = sum((Decimal(z['daten']['km']) for z in zeilen if z['daten'] and art == 'fahrten'), Decimal(0))
        if any(abs(s - km) > Decimal('0.05') for s in summen):
            warnungen.append('Gesamtzeile weicht um mehr als 0,05 km von den gültigen Fahrten ab.')
        if not zeilen:
            raise CsvFehler('Keine Datenzeilen vorhanden.')
        return dict(zeilen=zeilen, warnungen=warnungen)
    except (csv.Error, StopIteration):
        raise CsvFehler('CSV-Struktur ist ungültig.') from None
