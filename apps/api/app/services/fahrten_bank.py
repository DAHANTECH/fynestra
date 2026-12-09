"""Reine Tankerkennung. Bankbewegungen werden ausschließlich gelesen."""
from datetime import datetime
from decimal import Decimal, InvalidOperation
import re

_GATTUNG = re.compile(r'\b(?:tankstelle|service station|rastst\w*|sprit shop)\b', re.I)
_MARKE = re.compile(r'\b(?:aral|shell|esso|agip|avia|omv|eni|nordoel|nordöl|jet|hem|bft|star|total)\b', re.I)
_ORT = re.compile(r'([^/\n]+)//([^/\n]+)/([A-Z]{2})\b', re.I)
_ZEIT = re.compile(r'\b(\d{2}-\d{2}-\d{4})T(\d{2}:\d{2})(?::\d{2})?\b')


def tankung_aus_bank(zeile: dict) -> dict | None:
    if zeile.get('direction') not in (None, 'outflow'):
        return None
    zweck = str(zeile.get('purpose') or '').split('SVWZ+', 1)[-1]
    haendler = str(zeile.get('counterparty') or '')
    ort = _ORT.search(zweck)
    if not (_GATTUNG.search(haendler + ' ' + zweck)
            or (ort and _MARKE.search(haendler + ' ' + ort[1]))):
        return None
    try:
        betrag = Decimal(str(zeile['amount']))
        if not betrag.is_finite() or betrag <= 0:
            return None
        buchungstag = datetime.strptime(zeile['date'], '%Y-%m-%d').date().isoformat()
    except (KeyError, ValueError, InvalidOperation):
        return None
    datum, uhrzeit = buchungstag, None
    zeit = _ZEIT.search(zweck)
    if zeit:
        try:
            dt = datetime.strptime(zeit[1] + ' ' + zeit[2], '%d-%m-%Y %H:%M')
            datum, uhrzeit = dt.date().isoformat(), dt.strftime('%H:%M')
        except ValueError:
            # Ein vorhandenes, aber ungültiges Kartendatum darf nicht umgedeutet werden.
            return None
    return {
        'datum': datum, 'uhrzeit': uhrzeit, 'buchungstag': buchungstag,
        'ort': ort[2].strip() if ort else '',
        'anbieter': ort[1].strip() if ort else haendler,
        'plz': '', 'betrag': str(betrag), 'waehrung': 'EUR', 'quelle': 'bank',
        'bank_transaction_id': zeile.get('id'),
    }
