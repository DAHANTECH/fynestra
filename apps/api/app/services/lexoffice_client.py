"""LexOffice / Lexware Office Public API - Client.

Zwei Aufgaben:
- Verbindungstest (GET /v1/ping) - async, fuer die Integrationen-Route.
- Voucher-Abruf (GET /v1/vouchers/{id}) fuer den Beleg-Nachimport (F2): netto/ust der
  LexOffice-Belege über external_id (Voucher-UUID) anreichern - synchron für das Skript.

API-Fakten (Stand 2026): Basis-URL https://api.lexware.io (die alte api.lexoffice.io
laeuft nur noch bis Ende 2025), Auth 'Authorization: Bearer <key>', Rate-Limit 2 req/s
(429 bei Ueberschreitung), Verbindungstest GET /v1/ping (200 ok, 401 ungueltiger Key).

Voucher-Amount-Semantik (wichtig): der generische Voucher kennt KEIN Top-Level-Netto.
netto wird aus den Totals abgeleitet (totalGrossAmount - totalTaxAmount), nicht aus den
Positionsbetraegen (die je nach taxType brutto ODER netto sind). So ist die Ableitung
unabhaengig von taxType korrekt. Der einheitliche Satz ergibt sich nur, wenn alle
Positionen denselben taxRatePercent tragen - sonst bleibt rate None (Mischsatz-Beleg).
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import httpx

BASE_URL = 'https://api.lexware.io'
PING_PATH = '/v1/ping'
VOUCHER_PATH = '/v1/vouchers/{id}'
INVOICE_PATH = '/v1/invoices/{id}'
FILE_PATH = '/v1/files/{id}'
TIMEOUT_S = 10.0


def fetch_file_sync(api_key: str, file_id: str,
                    timeout_s: float = 30.0) -> tuple[int, bytes, str]:
    """Laedt eine Beleg-Datei GET /v1/files/{id} (PDF/Bild). Gibt (status, bytes, content_type).
    status 0 = Netzwerkfehler. Fuer den PDF-Proxy der Klaerungs-UI."""
    headers = {'Authorization': f'Bearer {api_key.strip()}', 'Accept': 'application/pdf, image/*'}
    url = f'{BASE_URL}{FILE_PATH.format(id=file_id)}'
    try:
        with httpx.Client(timeout=timeout_s, trust_env=False, follow_redirects=False) as client:
            resp = client.get(url, headers=headers)
    except httpx.HTTPError:
        return 0, b'', ''
    if resp.status_code == 200:
        return 200, resp.content, resp.headers.get('content-type', 'application/octet-stream')
    return resp.status_code, b'', ''


class VoucherParseError(ValueError):
    """Voucher-JSON enthaelt nicht die erwarteten Betragsfelder - Beleg wird
    bewusst uebersprungen (kein geratener Wert)."""


_TWO_PLACES = Decimal('0.01')


def _cents(value) -> Decimal:
    """Auf 2 Nachkommastellen kaufmaennisch runden (ROUND_HALF_UP). Ueber str(),
    damit der gemeinte Dezimalwert gerundet wird, nicht die Float-Naeherung."""
    return Decimal(str(value)).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _single_rate(percents) -> float | None:
    """Aus einer Sammlung von taxRatePercent-Werten (Prozent, z.B. 19) den einheitlichen
    Satz als Bruch (0.19) ableiten. Mehrere verschiedene Saetze ODER keiner -> None
    (Mischsatz-/positionsloser Beleg). Gemeinsame Logik fuer Voucher- und Invoice-Parsing."""
    rates: set[float] = set()
    for rp in percents:
        if rp is None:
            continue
        try:
            rates.add(round(float(rp), 4))
        except (TypeError, ValueError):
            continue
    return (next(iter(rates)) / 100.0) if len(rates) == 1 else None


def parse_voucher_amounts(voucher: dict) -> dict:
    """Reine Funktion (testbar): rechnet aus einem Voucher-JSON die Betraege.

    Gibt {'netto', 'ust', 'rate', 'gross'} zurueck.
    - gross = totalGrossAmount (Pflichtfeld; fehlt es -> VoucherParseError)
    - ust   = totalTaxAmount (Default 0.0, z.B. bei steuerfreien/0%-Belegen)
    - netto = round(gross - ust, 2)   (NICHT aus Positionsbetraegen - taxType-unabhaengig)
    - rate  = einziger taxRatePercent ueber alle Positionen (als Bruch, z.B. 0.19);
              bei mehreren verschiedenen Saetzen oder fehlenden Positionen -> None.
    """
    if not isinstance(voucher, dict):
        raise VoucherParseError('Voucher-Antwort ist kein Objekt.')
    if 'totalGrossAmount' not in voucher or voucher['totalGrossAmount'] is None:
        raise VoucherParseError('Feld totalGrossAmount fehlt.')
    # Kaufmaennische Rundung (ROUND_HALF_UP) ueber Decimal - Steuerbetraege duerfen nicht
    # ueber Float-Banker's-Rounding um einen Cent abweichen. str(...) erst, damit der
    # gemeinte Dezimalwert (z.B. 2.675) und nicht die Float-Repraesentation gerundet wird.
    try:
        gross_d = _cents(voucher['totalGrossAmount'])
        ust_d = _cents(voucher.get('totalTaxAmount') or 0)
    except (InvalidOperation, TypeError, ValueError) as e:
        raise VoucherParseError(f'Betrag nicht numerisch: {e}') from e
    netto_d = gross_d - ust_d  # beide bereits 2-stellig -> exakt
    gross, ust, netto = float(gross_d), float(ust_d), float(netto_d)

    # Distinkte Steuersaetze ueber alle Positionen (Voucher: voucherItems[].taxRatePercent).
    items = voucher.get('voucherItems') or []
    rate = _single_rate(it.get('taxRatePercent') for it in items if isinstance(it, dict))
    return {'netto': netto, 'ust': ust, 'rate': rate, 'gross': gross}


class InvoiceParseError(ValueError):
    """Invoice-JSON enthaelt nicht die erwarteten Betragsfelder (totalPrice) oder ist in
    sich inkonsistent - Beleg wird bewusst uebersprungen (kein geratener Wert)."""


def parse_invoice_amounts(invoice: dict) -> dict:
    """Reine Funktion (testbar): rechnet aus einem LexOffice-Invoice-JSON die Betraege.

    Die income-Belege (eigene Ausgangsrechnungen) liegen als Invoice-Ressource vor
    (GET /v1/invoices/{id}), NICHT als Voucher. Anders als der generische Voucher traegt
    die Invoice ein echtes Top-Level-Netto (totalPrice.totalNetAmount). netto wird dennoch
    konsistent als gross - ust abgeleitet (eine Semantik fuer beide Ressourcen) und gegen
    totalNetAmount gegengeprueft: weicht es um mehr als 1 Cent ab, ist die Invoice in sich
    inkonsistent -> InvoiceParseError (kein geratener Wert).

    Gibt {'netto', 'ust', 'rate', 'gross'} zurueck.
    - gross = totalPrice.totalGrossAmount (Pflichtfeld; fehlt es -> InvoiceParseError)
    - ust   = totalPrice.totalTaxAmount (Default 0.0, z.B. steuerfreie Ausfuhr / 0 %)
    - netto = round(gross - ust, 2), cross-gecheckt gegen totalNetAmount
    - rate  = einziger taxRatePercentage ueber alle lineItems[].unitPrice; sonst None.
    """
    if not isinstance(invoice, dict):
        raise InvoiceParseError('Invoice-Antwort ist kein Objekt.')
    tp = invoice.get('totalPrice')
    if not isinstance(tp, dict) or tp.get('totalGrossAmount') is None:
        raise InvoiceParseError('Feld totalPrice.totalGrossAmount fehlt.')
    try:
        gross_d = _cents(tp['totalGrossAmount'])
        ust_d = _cents(tp.get('totalTaxAmount') or 0)
    except (InvalidOperation, TypeError, ValueError) as e:
        raise InvoiceParseError(f'Betrag nicht numerisch: {e}') from e
    netto_d = gross_d - ust_d  # beide bereits 2-stellig -> exakt
    # Cross-Check gegen das gelieferte Netto (falls vorhanden) - bewusst eng (1 Cent),
    # damit eine in sich widerspruechliche Invoice nicht stillschweigend verbucht wird.
    net_field = tp.get('totalNetAmount')
    if net_field is not None:
        try:
            net_field_d = _cents(net_field)
        except (InvalidOperation, TypeError, ValueError) as e:
            raise InvoiceParseError(f'totalNetAmount nicht numerisch: {e}') from e
        if abs(netto_d - net_field_d) > _TWO_PLACES:
            raise InvoiceParseError(
                f'totalNetAmount {net_field_d} inkonsistent zu gross-ust {netto_d}.')
    gross, ust, netto = float(gross_d), float(ust_d), float(netto_d)

    # Distinkte Steuersaetze ueber alle Positionen (Invoice: lineItems[].unitPrice.taxRatePercentage).
    items = invoice.get('lineItems') or []
    rate = _single_rate(
        (it.get('unitPrice') or {}).get('taxRatePercentage')
        for it in items if isinstance(it, dict) and isinstance(it.get('unitPrice'), dict)
    )
    return {'netto': netto, 'ust': ust, 'rate': rate, 'gross': gross}


def _get_json_sync(api_key: str, path: str, timeout_s: float) -> tuple[int, dict | None]:
    """Synchroner GET auf einen JSON-Endpoint. Gibt (status_code, json|None).
    status_code 0 = Netzwerk-/Timeout-Fehler. Kein Retry/Throttle hier - das steuert
    das aufrufende Skript (Rate-Limit, 429-Backoff), damit der Client zustandslos bleibt.
    trust_env=False: kein versehentliches Proxy-/Env-Leak des Bearer-Tokens."""
    headers = {'Authorization': f'Bearer {api_key.strip()}', 'Accept': 'application/json'}
    url = f'{BASE_URL}{path}'
    try:
        with httpx.Client(timeout=timeout_s, trust_env=False, follow_redirects=False) as client:
            resp = client.get(url, headers=headers)
    except httpx.HTTPError:
        return 0, None
    if resp.status_code == 200:
        try:
            return 200, resp.json()
        except ValueError:
            return 200, None
    return resp.status_code, None


def fetch_voucher_sync(api_key: str, voucher_id: str,
                       timeout_s: float = TIMEOUT_S) -> tuple[int, dict | None]:
    """Synchroner Einzelabruf GET /v1/vouchers/{id} (fuer den Voucher-Backfill, F2)."""
    return _get_json_sync(api_key, VOUCHER_PATH.format(id=voucher_id), timeout_s)


def fetch_invoice_sync(api_key: str, invoice_id: str,
                       timeout_s: float = TIMEOUT_S) -> tuple[int, dict | None]:
    """Synchroner Einzelabruf GET /v1/invoices/{id} (fuer den income-Backfill).
    Die eigenen Ausgangsrechnungen liegen als Invoice-Ressource vor (nicht als Voucher)."""
    return _get_json_sync(api_key, INVOICE_PATH.format(id=invoice_id), timeout_s)


async def test_connection(creds: dict) -> tuple[bool, str]:
    """Prueft den Key gegen GET /v1/ping. Gibt (ok, lesbare Meldung).
    Erwartet das Credential-Dict des Dienstes (Feld 'api_key')."""
    api_key = (creds or {}).get('api_key') or ''
    if not api_key.strip():
        return False, 'Kein API-Schluessel hinterlegt.'
    headers = {'Authorization': f'Bearer {api_key.strip()}', 'Accept': 'application/json'}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
            resp = await client.get(f'{BASE_URL}{PING_PATH}', headers=headers)
    except httpx.TimeoutException:
        return False, 'Zeitueberschreitung - LexOffice nicht erreichbar.'
    except httpx.HTTPError as e:
        return False, f'Netzwerkfehler: {e.__class__.__name__}'

    if resp.status_code == 200:
        return True, 'Verbindung erfolgreich.'
    if resp.status_code == 401:
        return False, 'Schluessel ungueltig oder abgelaufen (401).'
    if resp.status_code == 403:
        return False, 'Schluessel ohne ausreichende Berechtigung (403).'
    if resp.status_code == 429:
        return False, 'Rate-Limit erreicht (429) - kurz warten und erneut testen.'
    return False, f'Unerwartete Antwort: HTTP {resp.status_code}.'
