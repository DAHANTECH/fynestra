"""Echte Zahlungsquellen-Importer fuer die Belege-Zentrale.

Diese Services schreiben bewusst keine bank_transaction und erzeugen keine Matches.
Sie liefern nur externen Zahlungs-/Fee-Kontext, damit der Abgleich Netto-Auszahlungen
gegen Bruttobelege fachlich nachvollziehbar bleibt.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx

from app.repositories.document_source_sync_repo import PaymentSourceItemInput

TIMEOUT_S = 30.0


@dataclass(frozen=True)
class PaymentSourceFetchResult:
    source: str
    period_start: str
    period_end: str
    items: list[PaymentSourceItemInput]


def _year_bounds(year: int) -> tuple[str, str]:
    return f'{year}-01-01', f'{year}-12-31'


def _paypal_report_windows(year: int) -> list[tuple[datetime, datetime]]:
    start = datetime(year, 1, 1, tzinfo=timezone.utc)
    # PayPal /reporting/transactions lehnt Zeitraeume in der ZUKUNFT mit HTTP 4xx ab.
    # Beim laufenden Jahr endet das Abfragefenster daher bei "jetzt", nicht am 31.12.;
    # liegt das ganze Jahr in der Zukunft, gibt es keine gueltigen Fenster.
    final = min(datetime(year, 12, 31, 23, 59, 59, tzinfo=timezone.utc), datetime.now(timezone.utc))
    if start > final:
        return []
    windows: list[tuple[datetime, datetime]] = []
    current = start
    while current <= final:
        window_end = min(
            current.replace(hour=23, minute=59, second=59) + timedelta(days=30),
            final,
        )
        windows.append((current, window_end))
        # Sobald ein Fenster bis 'final' reicht, ist es das letzte -> abbrechen. Das terminiert
        # sicher (auch bei einem 'jetzt'-Cap mitten am Tag) und vermeidet ein ueberlappendes
        # Schluss-Fenster (sonst doppelter API-Call/aufgeblaehte Zaehler fuer denselben Tag).
        if window_end >= final:
            break
        current = (window_end + timedelta(seconds=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return windows


def _iso_from_unix(value: object) -> Optional[str]:
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc).date().isoformat()
    except (TypeError, ValueError, OSError):
        return None


def _minor_units(value: object) -> Optional[float]:
    try:
        return round(float(value) / 100.0, 2)
    except (TypeError, ValueError):
        return None


def _amount_dict_value(data: dict | None) -> Optional[float]:
    if not data:
        return None
    try:
        return float(data.get('value'))
    except (TypeError, ValueError):
        return None


async def fetch_stripe_balance_transactions(creds: dict, year: int) -> PaymentSourceFetchResult:
    api_key = (creds.get('api_key') or '').strip()
    if not api_key:
        raise ValueError('Stripe Secret Key fehlt.')
    period_start, period_end = _year_bounds(year)
    created_gte = int(datetime(year, 1, 1, tzinfo=timezone.utc).timestamp())
    created_lte = int(datetime(year, 12, 31, 23, 59, 59, tzinfo=timezone.utc).timestamp())
    items: list[PaymentSourceItemInput] = []
    starting_after: Optional[str] = None

    async with httpx.AsyncClient(timeout=TIMEOUT_S, trust_env=False) as client:
        while True:
            params: dict[str, object] = {
                'limit': 100,
                'created[gte]': created_gte,
                'created[lte]': created_lte,
            }
            if starting_after:
                params['starting_after'] = starting_after
            response = await client.get(
                'https://api.stripe.com/v1/balance_transactions',
                params=params,
                headers={'Authorization': f'Bearer {api_key}'},
            )
            response.raise_for_status()
            payload = response.json()
            data = payload.get('data') if isinstance(payload, dict) else None
            if not isinstance(data, list):
                break
            for row in data:
                if not isinstance(row, dict):
                    continue
                external_id = str(row.get('id') or '').strip()
                if not external_id:
                    continue
                amount = _minor_units(row.get('amount'))
                fee = _minor_units(row.get('fee')) or 0.0
                net = _minor_units(row.get('net'))
                items.append(PaymentSourceItemInput(
                    source='stripe',
                    external_id=external_id,
                    occurred_at=_iso_from_unix(row.get('created')),
                    gross_amount=amount,
                    fee_amount=abs(fee),
                    net_amount=net,
                    currency=str(row.get('currency') or '').upper() or None,
                    status=str(row.get('status') or '') or None,
                    raw_kind=str(row.get('type') or '') or None,
                    counterparty=str(row.get('source') or '') or None,
                    description=str(row.get('description') or '') or None,
                    raw=row,
                ))
            if not payload.get('has_more') or not data:
                break
            starting_after = str(data[-1].get('id') or '')
            if not starting_after:
                break
    return PaymentSourceFetchResult(source='stripe', period_start=period_start, period_end=period_end, items=items)


async def fetch_paypal_transactions(creds: dict, year: int) -> PaymentSourceFetchResult:
    client_id = (creds.get('client_id') or '').strip()
    client_secret = (creds.get('client_secret') or '').strip()
    if not client_id or not client_secret:
        raise ValueError('PayPal Client-ID und Client-Secret fehlen.')
    period_start, period_end = _year_bounds(year)
    items: list[PaymentSourceItemInput] = []

    async with httpx.AsyncClient(timeout=TIMEOUT_S, trust_env=False) as client:
        token_response = await client.post(
            'https://api-m.paypal.com/v1/oauth2/token',
            auth=(client_id, client_secret),
            headers={'Accept': 'application/json'},
            data={'grant_type': 'client_credentials'},
        )
        token_response.raise_for_status()
        access_token = str(token_response.json().get('access_token') or '')
        if not access_token:
            raise ValueError('PayPal hat kein Access Token geliefert.')

        for window_start, window_end in _paypal_report_windows(year):
            page = 1
            while True:
                response = await client.get(
                    'https://api-m.paypal.com/v1/reporting/transactions',
                    headers={'Authorization': f'Bearer {access_token}', 'Accept': 'application/json'},
                    params={
                        'start_date': window_start.strftime('%Y-%m-%dT%H:%M:%SZ'),
                        'end_date': window_end.strftime('%Y-%m-%dT%H:%M:%SZ'),
                        'fields': 'all',
                        'page_size': 500,
                        'page': page,
                    },
                )
                response.raise_for_status()
                payload = response.json()
                details = payload.get('transaction_details') if isinstance(payload, dict) else None
                if not isinstance(details, list) or not details:
                    break
                for detail in details:
                    if not isinstance(detail, dict):
                        continue
                    info = detail.get('transaction_info') or {}
                    external_id = str(info.get('transaction_id') or '').strip()
                    if not external_id:
                        continue
                    gross = _amount_dict_value(info.get('transaction_amount'))
                    fee_raw = _amount_dict_value(info.get('fee_amount'))
                    fee = abs(fee_raw or 0.0)
                    net = gross - fee if gross is not None else None
                    items.append(PaymentSourceItemInput(
                        source='paypal',
                        external_id=external_id,
                        occurred_at=str(info.get('transaction_initiation_date') or '')[:10] or None,
                        gross_amount=gross,
                        fee_amount=fee,
                        net_amount=round(net, 2) if net is not None else None,
                        currency=str((info.get('transaction_amount') or {}).get('currency_code') or '').upper() or None,
                        status=str(info.get('transaction_status') or '') or None,
                        raw_kind=str(info.get('transaction_event_code') or '') or None,
                        counterparty=str((detail.get('payer_info') or {}).get('payer_name') or '') or None,
                        description=str(info.get('transaction_subject') or info.get('invoice_id') or '') or None,
                        raw=detail,
                    ))
                total_pages = int(payload.get('total_pages') or page)
                if page >= total_pages:
                    break
                page += 1
    return PaymentSourceFetchResult(source='paypal', period_start=period_start, period_end=period_end, items=items)
