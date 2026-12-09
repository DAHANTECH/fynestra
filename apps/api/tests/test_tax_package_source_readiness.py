import json

import aiosqlite
import pytest

from app.core.crypto import encrypt
from app.api.routes.tax_package import list_tax_package_source_readiness
from app.services import payout_csv_source


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    await db.executescript(
        """
        CREATE TABLE service_credential (
          service TEXT PRIMARY KEY,
          encrypted_key TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'untested',
          last_tested_at TEXT,
          last_message TEXT,
          updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_tax_package_source_readiness_exposes_only_fyrst_validation_action():
    db = await _setup_db()

    result = await list_tax_package_source_readiness(db)

    by_id = {source.id: source for source in result.sources}
    assert set(by_id) == {
        'fyrst_csv', 'woocommerce', 'paypal', 'stripe', 'stripe_csv', 'paypal_csv', 'gmail', 'tank_inbox',
    }
    # Quellen-Kategorie kommt jetzt vom Backend (P3 #4): Umsatz-/Kontoquellen vs Beleg-/Nachweis-Quellen.
    assert by_id['fyrst_csv'].category == 'umsatz'
    assert by_id['woocommerce'].category == 'umsatz'
    assert by_id['paypal'].category == 'umsatz'
    assert by_id['stripe'].category == 'umsatz'
    assert by_id['stripe_csv'].category == 'umsatz'
    assert by_id['paypal_csv'].category == 'umsatz'
    assert by_id['gmail'].category == 'beleg'
    assert by_id['tank_inbox'].category == 'beleg'
    assert by_id['fyrst_csv'].action_enabled is True
    assert by_id['fyrst_csv'].action_label == 'CSV prüfen'
    # Ohne jegliche Credentials ist nur die lokale CSV-Prüfung aktiv. tank_inbox braucht ein
    # verbundenes Google Drive (Drive-Inbox-Scan) und ist hier bewusst NICHT aktiv. stripe_csv/
    # paypal_csv haben nie eine manuelle Aktion (automatischer Embed beim Paketbau, kein Picker).
    assert all(source.action_enabled is False for sid, source in by_id.items() if sid != 'fyrst_csv')
    assert by_id['fyrst_csv'].local_first == 'possible'
    assert by_id['fyrst_csv'].ui_status == 'manual_ready'
    assert by_id['woocommerce'].local_first == 'partial'
    assert by_id['tank_inbox'].local_first == 'not_possible'
    assert by_id['tank_inbox'].ui_status == 'needs_credentials'
    # Kein echter Google-Drive-Mount im Test (conftest isoliert PAYOUT_CSV_DIR auf einen nicht
    # existierenden tmp_path-Ordner) -> Mount fehlt -> 'blocked', nicht 'manual_ready'.
    assert by_id['stripe_csv'].kind == 'csv'
    assert by_id['stripe_csv'].testable is False
    assert by_id['stripe_csv'].ui_status == 'blocked'
    assert by_id['paypal_csv'].kind == 'csv'
    assert by_id['paypal_csv'].testable is False
    assert by_id['paypal_csv'].ui_status == 'blocked'
    assert result.orchestration.default_mode == 'polling_background_task'
    assert result.orchestration.job_status_storage == 'persistent_import_job_required'
    assert result.orchestration.sse_required is False

    await db.close()


@pytest.mark.asyncio
async def test_tax_package_source_readiness_maps_credential_status_without_exposing_fields():
    db = await _setup_db()
    await db.executemany(
        """
        INSERT INTO service_credential (service, encrypted_key, status, last_message)
        VALUES (?, ?, ?, ?)
        """,
        [
            ('woocommerce', encrypt(json.dumps({'base_url': 'https://shop.example', 'consumer_key': 'LEAK_WC_KEY_123', 'consumer_secret': 'LEAK_WC_SECRET_123'})), 'ok', 'Woo ok'),
            ('paypal', encrypt(json.dumps({'client_id': 'LEAK_PAYPAL_ID_123', 'client_secret': 'LEAK_PAYPAL_SECRET_123'})), 'error', 'PayPal down'),
            ('stripe', encrypt(json.dumps({'api_key': 'LEAK_STRIPE_KEY_123'})), 'untested', 'Noch nicht getestet'),
        ],
    )
    await db.commit()

    result = await list_tax_package_source_readiness(db)
    by_id = {source.id: source for source in result.sources}

    assert by_id['woocommerce'].ui_status == 'configured'
    assert by_id['woocommerce'].last_message == 'Woo ok'
    assert by_id['paypal'].ui_status == 'connection_error'
    assert by_id['paypal'].last_message == 'PayPal down'
    assert by_id['stripe'].ui_status == 'planned'
    assert by_id['fyrst_csv'].action_enabled is True
    # Konfigurierte API-Quellen sind jetzt synchronisierbar (echter POST /documents/sources/{source}/sync).
    assert by_id['woocommerce'].action_enabled is True
    assert by_id['woocommerce'].action_label == 'Jetzt synchronisieren'
    assert by_id['paypal'].action_enabled is True
    assert by_id['stripe'].action_enabled is True
    # Gmail braucht Konfiguration, tank_inbox ein verbundenes Google Drive - beide hier nicht gesetzt.
    assert by_id['gmail'].action_enabled is False
    assert by_id['tank_inbox'].action_enabled is False

    exported = result.model_dump()
    assert 'LEAK_WC_KEY_123' not in str(exported)
    assert 'LEAK_WC_SECRET_123' not in str(exported)
    assert 'LEAK_PAYPAL_ID_123' not in str(exported)
    assert 'LEAK_PAYPAL_SECRET_123' not in str(exported)
    assert 'LEAK_STRIPE_KEY_123' not in str(exported)

    await db.close()


@pytest.mark.asyncio
async def test_tax_package_source_readiness_tank_inbox_gated_on_google_drive():
    # Der Drive-Inbox-Scan (tank_inbox) laeuft nur mit verbundenem Google Drive (sonst 422 im
    # Scan-Endpunkt). Die Readiness muss das spiegeln, statt die Aktion fest als aktiv zu melden.
    db = await _setup_db()
    result = await list_tax_package_source_readiness(db)
    by_id = {s.id: s for s in result.sources}
    assert by_id['tank_inbox'].action_enabled is False
    assert by_id['tank_inbox'].ui_status == 'needs_credentials'
    assert by_id['tank_inbox'].configured is False
    assert by_id['tank_inbox'].last_message and 'Google Drive' in by_id['tank_inbox'].last_message
    await db.close()

    db = await _setup_db()
    await db.execute(
        "INSERT INTO service_credential (service, encrypted_key, status) VALUES (?, ?, 'ok')",
        ('google_drive', encrypt(json.dumps({'refresh_token': 'rt-123', 'client_id': 'c', 'client_secret': 's'}))),
    )
    await db.commit()
    # OAuth allein genügt ohne den jetzt expliziten Zielordner nicht.
    result = await list_tax_package_source_readiness(db)
    assert not {s.id: s for s in result.sources}['tank_inbox'].action_enabled
    await db.execute(
        "INSERT INTO service_credential (service, encrypted_key, status) VALUES (?, ?, 'ok')",
        ('receipt_upload', encrypt(json.dumps({'upload_target_folder_url': 'https://drive.google.com/drive/folders/TEST_ORDNER'}))),
    )
    result = await list_tax_package_source_readiness(db)
    by_id = {s.id: s for s in result.sources}
    assert by_id['tank_inbox'].action_enabled is True
    assert by_id['tank_inbox'].ui_status == 'manual_ready'
    assert by_id['tank_inbox'].configured is True
    assert by_id['tank_inbox'].last_message is None
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_source_readiness_uses_live_source_coverage():
    db = await _setup_db()
    db.row_factory = aiosqlite.Row
    await db.executescript(
        """
        CREATE TABLE bank_transaction (
          id TEXT PRIMARY KEY,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          source_file TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          source TEXT NOT NULL,
          is_cancelled INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE document_payment_source_item (
          id TEXT PRIMARY KEY,
          source TEXT NOT NULL,
          occurred_at TEXT
        );
        CREATE TABLE document_source_sync_event (
          id TEXT PRIMARY KEY,
          source TEXT NOT NULL,
          action TEXT NOT NULL,
          status TEXT NOT NULL,
          item_count INTEGER NOT NULL DEFAULT 0,
          imported_count INTEGER NOT NULL DEFAULT 0,
          occurred_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    await db.executemany(
        "INSERT INTO bank_transaction (id, date, month, year, source_file) VALUES (?, ?, ?, ?, ?)",
        [
            ('bt-fyrst-1', '2026-04-01', 4, 2026, 'FYRST.csv'),
            ('bt-fyrst-2', '2026-06-01', 6, 2026, 'FYRST.csv'),
        ],
    )
    await db.executemany(
        "INSERT INTO belegtransaktion (id, date, month, year, source, is_cancelled) VALUES (?, ?, ?, ?, ?, ?)",
        [
            ('woo-1', '2026-06-03', 6, 2026, 'woocommerce', 0),
            ('woo-storno', '2026-06-04', 6, 2026, 'woocommerce', 1),
        ],
    )
    await db.executemany(
        "INSERT INTO document_payment_source_item (id, source, occurred_at) VALUES (?, ?, ?)",
        [
            ('pp-1', 'paypal', '2026-05-01T10:00:00'),
            ('st-1', 'stripe', '2026-06-02T10:00:00'),
        ],
    )
    await db.execute(
        """
        INSERT INTO document_source_sync_event
          (id, source, action, status, item_count, imported_count, occurred_at)
        VALUES ('gmail-1', 'gmail', 'scan', 'success', 7, 6, '2026-06-20T12:00:00')
        """
    )
    await db.commit()

    result = await list_tax_package_source_readiness(db)
    by_id = {source.id: source for source in result.sources}

    assert by_id['fyrst_csv'].coverage.startswith('Live: 2 Zeilen')
    assert '2026-04 bis 2026-06 (2 Monate)' in by_id['fyrst_csv'].coverage
    assert by_id['woocommerce'].coverage.startswith('Live: 1 Zeilen')
    assert '2026-06' in by_id['woocommerce'].coverage
    assert by_id['paypal'].coverage.startswith('Live: 1 Zeilen')
    assert by_id['stripe'].coverage.startswith('Live: 1 Zeilen')
    assert by_id['gmail'].coverage == 'letzter Sync success am 2026-06-20T12:00:00 (6/7 importiert)'

    await db.close()


@pytest.mark.asyncio
async def test_tax_package_source_readiness_reflects_payout_csv_folder_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path,
):
    # Rohdaten-Ordner existiert, enthaelt aber (noch) keine CSV -> Quellen sind erreichbar
    # ('manual_ready'), Coverage meldet ehrlich 'keine Monatsabdeckung' statt eine Zahl zu erfinden.
    monkeypatch.setattr(payout_csv_source, 'PAYOUT_CSV_DIR', tmp_path)
    db = await _setup_db()
    result = await list_tax_package_source_readiness(db)
    by_id = {source.id: source for source in result.sources}
    assert by_id['stripe_csv'].ui_status == 'manual_ready'
    assert by_id['stripe_csv'].coverage.startswith('Keine Stripe-CSV')
    assert by_id['stripe_csv'].month_grid is not None and all(cell != 'has' for cell in by_id['stripe_csv'].month_grid)
    await db.close()

    # Zwei Monats-CSV eines Kanals liegen im Ordner -> Coverage zaehlt sie, Monatsraster markiert
    # genau diese Monate als 'has'.
    (tmp_path / 'stripe_2026-04.csv').write_text('a;b\n1;2\n', encoding='utf-8')
    (tmp_path / 'stripe_2026-05.csv').write_text('a;b\n3;4\n', encoding='utf-8')
    db = await _setup_db()
    result = await list_tax_package_source_readiness(db, year=2026)
    by_id = {source.id: source for source in result.sources}
    assert by_id['stripe_csv'].coverage.startswith('2 Stripe-CSV-Datei(en)')
    assert '2026-04 bis 2026-05' in by_id['stripe_csv'].coverage
    assert by_id['stripe_csv'].month_grid[3] == 'has'  # April
    assert by_id['stripe_csv'].month_grid[4] == 'has'  # Mai
    assert by_id['paypal_csv'].coverage.startswith('Keine PayPal-CSV')
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_source_readiness_reflects_payout_csv_scan_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path,
):
    # Scan-Fehler (z.B. Permission) darf NIE als 'leer=bereit' maskiert werden - die Quelle muss
    # klar als nicht prüfbar/blockiert erscheinen, nicht als sauber gecheckte Nulldeckung.
    monkeypatch.setattr(payout_csv_source, 'PAYOUT_CSV_DIR', tmp_path)

    def boom_scandir(path):
        raise PermissionError('kein Zugriff')

    monkeypatch.setattr(payout_csv_source.os, 'scandir', boom_scandir)
    db = await _setup_db()

    result = await list_tax_package_source_readiness(db)
    by_id = {source.id: source for source in result.sources}
    assert by_id['stripe_csv'].ui_status == 'blocked'
    assert by_id['stripe_csv'].coverage.startswith('Stripe-Rohdaten-Ordner nicht prüfbar')
    assert by_id['stripe_csv'].last_message and 'kein Zugriff' in by_id['stripe_csv'].last_message
    assert by_id['paypal_csv'].ui_status == 'blocked'
    await db.close()
