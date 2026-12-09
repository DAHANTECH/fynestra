"""Strenger CSV-Import für Ausgabebelege ohne Änderung vorhandener Stammdaten."""
import csv
import hashlib
import io
import json
import re
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

import aiosqlite

from app.services.fyrst_csv_import import _norm_header, _parse_bank_amount, _parse_bank_date


ALIASES = {
    'date': ('Datum', 'Belegdatum', 'Rechnungsdatum'),
    'vendor': ('Lieferant', 'Lieferantenname', 'Kreditor'),
    'invoice': ('Rechnungsnummer', 'Belegnummer', 'Rechnung Nr'),
    'gross': ('Brutto', 'Betrag brutto', 'Bruttobetrag'),
    'rate': ('USt-Satz', 'Steuersatz', 'Umsatzsteuersatz', 'MwSt-Satz'),
    'net': ('Netto', 'Betrag netto', 'Nettobetrag'),
    'description': ('Beschreibung', 'Text', 'Buchungstext'),
    'country': ('Land', 'Lieferantenland'),
    'currency': ('Währung', 'Waehrung', 'Currency'),
}
REQUIRED = {'date', 'vendor', 'invoice', 'gross', 'rate'}
CENT = Decimal('0.01')
# ISO 3166-1 Alpha-2 einschließlich abhängiger Gebiete.
ISO_COUNTRY_CODES = frozenset('''
AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ
BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ
CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ
DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR
GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY
HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP
KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY
MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ
NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY
QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ
TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ
VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW
'''.split())


def _name(value: str) -> str:
    return ' '.join(value.split()).casefold()


def _amount(value: str) -> Decimal:
    amount, error = _parse_bank_amount(value)
    if error or amount is None:
        raise ValueError(error or 'Betrag fehlt')
    raw = ''.join(ch for ch in value.replace('EUR', '') if not ch.isspace() and ch != '€')
    if re.fullmatch(r'[+-]?\d{1,3}(\.\d{3})+(,\d+)?', raw):
        raw = raw.replace('.', '').replace(',', '.')
    elif ',' in raw and '.' in raw:
        raw = raw.replace(',', '')
    else:
        raw = raw.replace(',', '.')
    number = Decimal(raw)
    if Decimal(str(amount)) != number:
        raise ValueError('Betrag ist für die Speicherung zu groß oder zu genau')
    if number != number.quantize(CENT):
        raise ValueError('Betrag hat mehr als zwei Nachkommastellen')
    return number


def _csv(data: bytes) -> tuple[dict[str, int], list[list[str]], int, int]:
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        try:
            text = data.decode('cp1252')
        except UnicodeDecodeError as exc:
            raise ValueError('Datei ist weder UTF-8 noch Windows-1252') from exc
    candidates = []
    for delimiter in (';', ',', '\t'):
        try:
            rows = list(csv.reader(io.StringIO(text), delimiter=delimiter, strict=True))
        except csv.Error:
            continue
        for index, row in enumerate(rows):
            headers = [_norm_header(cell) for cell in row]
            mapping = {}
            for key, aliases in ALIASES.items():
                matches = [i for i, header in enumerate(headers)
                           if header in {_norm_header(alias) for alias in aliases}]
                if len(matches) > 1:
                    mapping[key] = None
                elif matches:
                    mapping[key] = matches[0]
            if REQUIRED <= mapping.keys():
                if None in mapping.values():
                    raise ValueError('Spalten sind mehrfach oder mehrdeutig vorhanden')
                candidates.append((mapping, rows[index + 1:], index + 2, len(row)))
                break
    if len(candidates) != 1:
        raise ValueError('CSV-Kopf nicht eindeutig: Datum;Lieferant;Rechnungsnummer;Brutto;USt-Satz erforderlich')
    return candidates[0]


async def import_beleg_csv(db: aiosqlite.Connection, data: bytes, commit: bool = False) -> dict:
    mapping, raw_rows, start, width = _csv(data)
    # Schreibsperre vor Bestandsprüfung verhindert parallele Doppelimporte.
    if commit:
        await db.execute('BEGIN IMMEDIATE')
    try:
        vendors = {}
        async with db.execute('SELECT id, name, land FROM vendor') as cur:
            for vendor in await cur.fetchall():
                vendors.setdefault(_name(vendor[1]), []).append({'id': vendor[0], 'land': vendor[2]})
        async with db.execute("SELECT external_id FROM belegtransaktion WHERE external_id LIKE 'imp-%'") as cur:
            seen = {r[0] for r in await cur.fetchall()}
        rows = []
        totals = {'netto': Decimal(0), 'brutto': Decimal(0), 'ust_amount': Decimal(0)}
        for row_no, raw in enumerate(raw_rows, start):
            if not any(cell.strip() for cell in raw):
                continue
            result = {'row_no': row_no, 'status': 'fehlerhaft', 'reason': None}
            rows.append(result)
            def cell(key):
                return raw[mapping[key]].strip() if key in mapping and mapping[key] < len(raw) else ''
            try:
                if len(raw) != width:
                    raise ValueError('Spaltenzahl weicht vom CSV-Kopf ab')
                datum, error = _parse_bank_date(cell('date'))
                if error or datum is None or not 2000 <= datum.year <= 2100:
                    raise ValueError(error or 'Datum muss zwischen 2000 und 2100 liegen')
                name = ' '.join(cell('vendor').split())
                invoice = cell('invoice')
                if not name:
                    raise ValueError('Lieferant fehlt')
                if not invoice:
                    raise ValueError('Rechnungsnummer fehlt')
                if cell('currency').upper() not in ('', 'EUR', '€'):
                    raise ValueError('Nur Euro-Beträge werden übernommen')
                gross = _amount(cell('gross'))
                if gross <= 0:
                    raise ValueError('Brutto muss positiv sein')
                rate_text = cell('rate').removesuffix('%').strip().replace(',', '.')
                if not re.fullmatch(r'(0|7|19)(\.0+)?', rate_text):
                    raise ValueError('USt-Satz muss 0, 7 oder 19 sein')
                rate = Decimal(rate_text) / 100
                net = (gross / (1 + rate)).quantize(CENT, rounding=ROUND_HALF_UP)
                tax = gross - net
                if cell('net') and abs(_amount(cell('net')) - net) > CENT:
                    raise ValueError('Netto weicht um mehr als 1 Cent vom berechneten Betrag ab')
                matches = vendors.get(_name(name), [])
                if len(matches) > 1:
                    raise ValueError('Lieferantenname ist im Bestand nicht eindeutig')
                vendor = matches[0] if matches else None
                vendor_country = ((vendor['land'] or '').strip().upper() or 'DE') if vendor else 'DE'
                country = (cell('country').upper() or 'DE') if 'country' in mapping else vendor_country
                if not re.fullmatch('[A-Z]{2}', country):
                    raise ValueError('Land muss ein zweistelliger Ländercode sein')
                if country not in ISO_COUNTRY_CODES:
                    raise ValueError(f'Land unbekannt: {country}')
                if vendor and country != vendor_country:
                    raise ValueError(f'Land weicht vom Lieferanten ab (CSV {country}, Lieferant {vendor_country})')
                key = 'imp-' + hashlib.sha256(json.dumps(
                    [_name(name), invoice, datum.isoformat(), str(gross.quantize(CENT))],
                    ensure_ascii=False, separators=(',', ':'),
                ).encode()).hexdigest()
                result.update(date=datum.isoformat(), vendor=name, invoice_number=invoice,
                              netto=float(net), brutto=float(gross), ust_amount=float(tax),
                              land=country,
                              external_id=key, status='schon vorhanden' if key in seen else 'neu')
                if key in seen:
                    continue
                seen.add(key)
                if vendor is None:
                    vendor = {'id': str(uuid4()), 'land': country}
                    vendors[_name(name)] = [vendor]
                    if commit:
                        await db.execute("""INSERT INTO vendor (id, name, land, is_manual, rhythm, price_netto, ausgaben_typ)
                            VALUES (?, ?, ?, 1, 'onetime', 0, 'einmalig')""", (vendor['id'], name, country))
                if commit:
                    await db.execute("""INSERT INTO belegtransaktion
                        (id, type, source, is_cancelled, vendor_id, date, month, year,
                         netto, brutto, ust_amount, ust_rate, invoice_number, billing_land,
                         description, external_id, beleg_classification)
                        VALUES (?, 'expense', 'beleg_import', 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'rechnungseingang')""",
                        (str(uuid4()), vendor['id'], datum.isoformat(), datum.month, datum.year,
                         float(net), float(gross), float(tax), float(rate), invoice, country,
                         cell('description'), key))
                totals['netto'] += net
                totals['brutto'] += gross
                totals['ust_amount'] += tax
            except (ValueError, ArithmeticError) as exc:
                result.update(status='fehlerhaft', reason=str(exc))
        if commit:
            await db.commit()
    except Exception:
        if commit:
            await db.rollback()
        raise
    counts = {status: sum(r['status'] == status for r in rows)
              for status in ('neu', 'schon vorhanden', 'fehlerhaft')}
    return {'rows': rows, 'row_count': len(rows), 'new_count': counts['neu'],
            'duplicate_count': counts['schon vorhanden'], 'error_count': counts['fehlerhaft'],
            'inserted_count': counts['neu'] if commit else 0,
            'totals': {key: float(value) for key, value in totals.items()}}
