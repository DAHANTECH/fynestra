from datetime import datetime
from types import SimpleNamespace

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from app.api.routes import documents as documents_route
from app.core.database import get_v2_db
from app.main import app
from app.repositories.booking_repo import fetch_booking_years
from app.repositories.document_source_sync_repo import (
    DocumentSourceSyncEventInput,
    PaymentSourceItemInput,
    fetch_latest_document_source_sync_status,
    record_document_source_sync_event,
    upsert_payment_source_items,
)
from app.services import payment_source_sync, woocommerce_customer_sync
from test_receipt_booking_link import _setup_db


def test_paypal_report_windows_excludes_future():
    from datetime import timedelta
    # Ganzes Jahr in der Zukunft -> keine Fenster (PayPal lehnt Zukunfts-Zeitraeume mit 4xx ab).
    assert payment_source_sync._paypal_report_windows(datetime.now().year + 5) == []
    # Vergangenes Jahr -> volle Fenster bis 31.12., jedes <= 31 Tage (PayPal-Limit).
    wins = payment_source_sync._paypal_report_windows(2024)
    assert wins, 'erwartet Fenster fuer ein vergangenes Jahr'
    assert wins[0][0].year == 2024
    assert wins[-1][1].year == 2024 and wins[-1][1].month == 12 and wins[-1][1].day == 31
    assert all((b - a) <= timedelta(days=31) for a, b in wins)


@pytest.mark.asyncio
async def test_booking_years_are_derived_from_real_bank_transactions():
    db = await _setup_db()
    await db.executemany(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file)
        VALUES (?, ?, ?, ?, 'Bank', 'Test', 10.0, 'unmatched', ?)
        """,
        [
            ('bt-2025', '2025-12-01', 12, 2025, 'FYRST_2025.csv'),
            ('bt-2026', '2026-01-01', 1, 2026, 'FYRST_2026.csv'),
            ('bt-2024', '2024-05-01', 5, 2024, 'FYRST_2024.csv'),
        ],
    )
    await db.commit()

    assert await fetch_booking_years(db) == [2026, 2025, 2024]
    await db.close()


@pytest.mark.asyncio
async def test_source_sync_without_credentials_records_error_status():
    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/documents/sources/stripe/sync', params={'year': 2026})
            assert response.status_code == 200
            payload = response.json()
            assert payload['source'] == 'stripe'
            assert payload['status'] == 'error'
            assert payload['error_count'] == 1

            status_response = await client.get('/api/documents/source-sync-status')
            assert status_response.status_code == 200
            by_source = {item['source']: item for item in status_response.json()['sources']}
            assert by_source['stripe']['status'] == 'error'
            assert by_source['stripe']['message'].startswith('Keine Zugangsdaten')
    finally:
        app.dependency_overrides.clear()
        await db.close()


@pytest.mark.asyncio
async def test_payment_source_upsert_is_idempotent_and_preserves_fee_context():
    db: aiosqlite.Connection = await _setup_db()
    item = PaymentSourceItemInput(
        source='paypal',
        external_id='txn-1',
        occurred_at='2026-03-01',
        gross_amount=100.0,
        fee_amount=3.1,
        net_amount=96.9,
        currency='EUR',
        status='S',
        raw_kind='T0006',
        counterparty='Kunde',
        description='WooCommerce Bestellung 123',
        raw={'transaction_id': 'txn-1'},
    )

    first = await upsert_payment_source_items(db, 'paypal', [item])
    second = await upsert_payment_source_items(db, 'paypal', [item])

    assert first.inserted == 1
    assert first.updated == 0
    assert first.fee_count == 1
    assert second.inserted == 0
    assert second.updated == 1
    assert second.fee_count == 1

    rows = await (await db.execute('SELECT source, external_id, fee_amount, net_amount FROM document_payment_source_item')).fetchall()
    assert len(rows) == 1
    assert rows[0]['source'] == 'paypal'
    assert rows[0]['external_id'] == 'txn-1'
    assert rows[0]['fee_amount'] == 3.1
    assert rows[0]['net_amount'] == 96.9
    await db.close()


@pytest.mark.asyncio
async def test_paypal_fetch_uses_supported_31_day_report_windows(monkeypatch: pytest.MonkeyPatch):
    calls: list[dict] = []

    class FakeResponse:
        def __init__(self, payload: dict):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

        async def post(self, *args, **kwargs):
            return FakeResponse({'access_token': 'token'})

        async def get(self, *args, **kwargs):
            calls.append(dict(kwargs['params']))
            return FakeResponse({'transaction_details': [], 'total_pages': 1})

    monkeypatch.setattr(payment_source_sync.httpx, 'AsyncClient', FakeAsyncClient)

    # Vergangenes Jahr: kein 'jetzt'-Cap -> deterministisch volle 12 Fenster ueber das ganze Jahr.
    result = await payment_source_sync.fetch_paypal_transactions({
        'client_id': 'client',
        'client_secret': 'secret',
    }, 2024)

    assert result.period_start == '2024-01-01'
    assert result.period_end == '2024-12-31'
    assert result.items == []
    assert len(calls) == 12
    assert calls[0]['start_date'] == '2024-01-01T00:00:00Z'
    assert calls[-1]['end_date'] == '2024-12-31T23:59:59Z'
    for params in calls:
        start = datetime.strptime(params['start_date'], '%Y-%m-%dT%H:%M:%SZ')
        end = datetime.strptime(params['end_date'], '%Y-%m-%dT%H:%M:%SZ')
        assert (end - start).total_seconds() < 31 * 24 * 60 * 60
        assert params['page'] == 1


@pytest.mark.asyncio
async def test_source_sync_status_is_scoped_to_selected_year_but_keeps_timeless_scans():
    db = await _setup_db()
    await record_document_source_sync_event(db, DocumentSourceSyncEventInput(
        source='paypal',
        action='sync',
        status='success',
        period_start='2026-01-01',
        period_end='2026-12-31',
        item_count=26,
        message='paypal 2026',
    ))
    await record_document_source_sync_event(db, DocumentSourceSyncEventInput(
        source='paypal',
        action='sync',
        status='success',
        period_start='2025-01-01',
        period_end='2025-12-31',
        item_count=25,
        message='paypal 2025',
    ))
    await record_document_source_sync_event(db, DocumentSourceSyncEventInput(
        source='google_drive',
        action='scan_drive_inbox',
        status='noop',
        item_count=3,
        message='zeitloser Drive-Scan',
    ))

    latest_2026 = {item.source: item for item in await fetch_latest_document_source_sync_status(db, year=2026)}
    latest_2025 = {item.source: item for item in await fetch_latest_document_source_sync_status(db, year=2025)}

    assert latest_2026['paypal'].message == 'paypal 2026'
    assert latest_2026['paypal'].item_count == 26
    assert latest_2025['paypal'].message == 'paypal 2025'
    assert latest_2025['paypal'].item_count == 25
    assert latest_2026['google_drive'].message == 'zeitloser Drive-Scan'
    await db.close()


@pytest.mark.asyncio
async def test_woocommerce_fetch_orders_uses_selected_year_window(monkeypatch: pytest.MonkeyPatch):
    calls: list[dict] = []

    class FakeResponse:
        headers = {'X-WP-TotalPages': '1'}

        def raise_for_status(self):
            return None

        def json(self):
            return []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

        async def get(self, *args, **kwargs):
            calls.append(dict(kwargs['params']))
            return FakeResponse()

    monkeypatch.setattr(woocommerce_customer_sync.httpx, 'AsyncClient', FakeAsyncClient)

    result = await woocommerce_customer_sync._fetch_orders({
        'base_url': 'https://shop.example',
        'consumer_key': 'ck_test',
        'consumer_secret': 'cs_test',
    }, year=2026)

    assert result == []
    assert calls == [{
        'per_page': 100,
        'page': 1,
        'orderby': 'id',
        'order': 'asc',
        'after': '2026-01-01T00:00:00',
        'before': '2026-12-31T23:59:59',
    }]


@pytest.mark.asyncio
async def test_woocommerce_source_sync_accepts_legacy_customer_sync_summary(monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()

    async def override_v2_db():
        yield db

    async def fake_get_credentials(_db, service: str):
        assert service == 'woocommerce'
        return {'base_url': 'https://shop.example', 'consumer_key': 'ck_test', 'consumer_secret': 'cs_test'}

    async def fake_sync_woocommerce_customers(_db, _creds, year: int):
        assert year == 2026
        return SimpleNamespace(
            orders_seen=2,
            paid_orders=1,
            snapshots=1,
            errors=[],
        )

    async def fake_count_woocommerce_order_context(_db, year: int):
        assert year == 2026
        return 1, 1

    monkeypatch.setattr(documents_route, 'get_credentials', fake_get_credentials)
    monkeypatch.setattr(documents_route, 'sync_woocommerce_customers', fake_sync_woocommerce_customers)
    monkeypatch.setattr(documents_route, 'count_woocommerce_order_context', fake_count_woocommerce_order_context)
    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/documents/sources/woocommerce/sync', params={'year': 2026})
            assert response.status_code == 200
            payload = response.json()
            assert payload['source'] == 'woocommerce'
            assert payload['status'] == 'success'
            assert payload['item_count'] == 2
            assert payload['imported_count'] == 0
            assert payload['updated_count'] == 0
            assert payload['duplicate_count'] == 0
            assert '0 Umsatzbelege neu' in payload['message']
    finally:
        app.dependency_overrides.clear()
        await db.close()


@pytest.mark.asyncio
async def test_woocommerce_source_sync_does_not_run_global_unscoped_service(monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()
    called = False

    async def override_v2_db():
        yield db

    async def fake_get_credentials(_db, service: str):
        assert service == 'woocommerce'
        return {'base_url': 'https://shop.example', 'consumer_key': 'ck_test', 'consumer_secret': 'cs_test'}

    async def fake_unscoped_sync_woocommerce_customers(_db, _creds):
        nonlocal called
        called = True
        return SimpleNamespace(orders_seen=99, paid_orders=99, snapshots=99, errors=[])

    monkeypatch.setattr(documents_route, 'get_credentials', fake_get_credentials)
    monkeypatch.setattr(documents_route, 'sync_woocommerce_customers', fake_unscoped_sync_woocommerce_customers)
    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/documents/sources/woocommerce/sync', params={'year': 2026})
            assert response.status_code == 200
            payload = response.json()
            assert payload['source'] == 'woocommerce'
            assert payload['status'] == 'error'
            assert payload['error_count'] == 1
            assert 'globaler Shop-Sync' in payload['message']
            assert called is False
    finally:
        app.dependency_overrides.clear()
        await db.close()


@pytest.mark.asyncio
async def test_woocommerce_source_sync_meldet_belege_ohne_versandherkunft_nicht_als_erfolg(
    monkeypatch: pytest.MonkeyPatch,
):
    # ⛔ Der Pfad, den die Dokumenten-Oberfläche nutzt. Ein Lauf, der Belege ohne
    # Versandherkunft anlegt, darf nicht als glatter Erfolg durchgehen: der Resync setzt
    # die Herkunft nicht nach, der Zustand friert dauerhaft ein.
    db = await _setup_db()

    async def override_v2_db():
        yield db

    async def fake_get_credentials(_db, service: str):
        return {'base_url': 'https://shop.example', 'consumer_key': 'ck_test',
                'consumer_secret': 'cs_test'}

    async def fake_sync(_db, _creds, year: int):
        return SimpleNamespace(
            orders_seen=5,
            paid_orders=5,
            snapshots=5,
            revenue_inserted=5,
            revenue_updated=0,
            revenue_cancelled=0,
            revenue_ohne_herkunft=2,
            errors=[],
        )

    async def fake_context(_db, year: int):
        return 5, 5

    monkeypatch.setattr(documents_route, 'get_credentials', fake_get_credentials)
    monkeypatch.setattr(documents_route, 'sync_woocommerce_customers', fake_sync)
    monkeypatch.setattr(documents_route, 'count_woocommerce_order_context', fake_context)
    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/documents/sources/woocommerce/sync',
                                         params={'year': 2026})
            assert response.status_code == 200
            payload = response.json()
            assert payload['status'] == 'partial', (
                'Ein Lauf mit unaufgelöster Herkunft ist kein sauberer Erfolg.')
            assert '2 davon ohne Versandherkunft' in payload['message']
            # error_count zaehlt Sync-Fehler. Eine unaufgeloeste Herkunft ist keiner,
            # sondern ein fachlicher Befund - beide in ein Feld zu legen wuerde zwei
            # Bedeutungen vermischen. Das Signal traegt der Status plus die Meldung.
            assert payload['error_count'] == 0
    finally:
        app.dependency_overrides.pop(get_v2_db, None)
        await db.close()
