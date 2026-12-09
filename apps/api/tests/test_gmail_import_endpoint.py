"""Tests fuer POST /documents/gmail-import (Gmail-Beleg-Uebernahme, Option C).

Kein echtes IMAP / Drive: gemockt werden der gezielte Re-Fetch (fetch_attachment_by_message_id),
der Drive-Upload (upload_file_to_folder), die Credentials und der Scope-Check. Geprueft wird die
Korrektheit der Uebernahme-Mechanik: claim-vor-Side-Effect, Dublette-Skip, Fehler -> Claim-Freigabe,
Pfad-Traversal-Abwehr, Idempotenz-SSOT (processed_message) wird real gefuellt.
"""
from pathlib import Path

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_v2_db
from app.main import app
from app.api.routes import documents as docs
from app.repositories import gmail_scan_repo as scan_repo
from app.repositories import dedup_index_repo
from app.services import google_drive_oauth
from app.services import google_drive_upload as drive_upload
from app.services.google_drive_upload import GoogleDriveFileResult, GoogleDriveUploadError

_MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / 'migrations'
# Gmail-Import braucht processed_message (081) UND den Live-Drive-Dedup-Index (083).
_MIGRATIONS = ['081_gmail_beleg_scan.sql', '084_dedup_index.sql']


async def _db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    for name in _MIGRATIONS:
        await db.executescript((_MIGRATIONS_DIR / name).read_text(encoding='utf-8'))
    await db.commit()
    return db


def _patch_creds(monkeypatch, *, gmail=True, drive=True, scope=True, receipt_target='TEST_ORDNER'):
    async def fake_get_credentials(_db, service):
        if service == 'gmail':
            return {'email': 'x@absender14.example.com', 'app_password': 'abcd efgh'} if gmail else None
        if service == 'google_drive':
            return {'client_id': 'c', 'client_secret': 's', 'refresh_token': 'r'} if drive else None
        if service == 'receipt_upload':
            return {'upload_target_folder_url': receipt_target} if receipt_target else None
        return None

    monkeypatch.setattr(docs, 'get_credentials', fake_get_credentials)
    monkeypatch.setattr(google_drive_oauth, 'credentials_have_drive_file_scope', lambda _c: scope)


def _ok_upload():
    async def fake_upload(credentials, *, folder_ref, filename, data, mime_type='application/pdf'):
        return GoogleDriveFileResult(file_id='fid', file_name=filename,
                                     file_url='https://drive.google.com/file/d/fid/view', created=True)
    return fake_upload


async def _post(db, payload):
    async def override():
        yield db
    app.dependency_overrides[get_v2_db] = override
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            return await client.post('/api/documents/gmail-import', json=payload)
    finally:
        app.dependency_overrides.clear()


_ITEM = {'gmail_message_id': '<mid-1@absender05.example.com>', 'attachment_idx': 0,
         'ziel_dateiname': '20260315_EK_Anbieter_12,34EUR.pdf', 'beleg_typ': 'EK',
         'rechnungsdatum': '2026-03-15'}


@pytest.mark.asyncio
async def test_happy_path_importiert_und_record(monkeypatch):
    db = await _db()
    _patch_creds(monkeypatch)
    monkeypatch.setattr(docs.gscan, 'fetch_attachment_by_message_id',
                        lambda *a, **k: ('beleg.pdf', b'%PDF-1.4 inhalt'))
    monkeypatch.setattr(docs, 'upload_file_to_folder', _ok_upload())
    try:
        res = await _post(db, {'items': [_ITEM]})
        assert res.status_code == 200
        body = res.json()
        assert body['counts'] == {'gesamt': 1, 'importiert': 1, 'dublette': 0,
                                  'duplicate_candidate': 0, 'nicht_referenzierbar': 0, 'fehler': 0}
        assert body['results'][0]['file_url'].endswith('/view')
        # Idempotenz-SSOT real gefuellt: verarbeitet + period_label aus Rechnungsdatum.
        assert await scan_repo.is_processed(db, '<mid-1@absender05.example.com>', 0) is True
        db.row_factory = aiosqlite.Row
        row = await (await db.execute(
            'SELECT status, period_label, beleg_typ, source_sha256 FROM processed_message')).fetchone()
        assert row['status'] == 'verarbeitet'
        assert row['period_label'] == '2026-03'
        assert row['beleg_typ'] == 'EK'
        assert row['source_sha256']  # SHA-256 der Anhang-Bytes gesetzt
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_zweiter_import_ist_dublette(monkeypatch):
    db = await _db()
    _patch_creds(monkeypatch)
    monkeypatch.setattr(docs.gscan, 'fetch_attachment_by_message_id',
                        lambda *a, **k: ('beleg.pdf', b'%PDF data'))
    upload_aufrufe = {'n': 0}

    async def counting_upload(credentials, *, folder_ref, filename, data, mime_type='application/pdf'):
        upload_aufrufe['n'] += 1
        return GoogleDriveFileResult(file_id='fid', file_name=filename, file_url='u', created=True)

    monkeypatch.setattr(docs, 'upload_file_to_folder', counting_upload)
    try:
        assert (await _post(db, {'items': [_ITEM]})).json()['counts']['importiert'] == 1
        # Zweiter Lauf: Claim verliert -> Dublette, KEIN zweiter Upload.
        body2 = (await _post(db, {'items': [_ITEM]})).json()
        assert body2['counts'] == {'gesamt': 1, 'importiert': 0, 'dublette': 1,
                                   'duplicate_candidate': 0, 'nicht_referenzierbar': 0, 'fehler': 0}
        assert upload_aufrufe['n'] == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_fetch_none_ist_nicht_referenzierbar_und_gibt_claim_frei(monkeypatch):
    db = await _db()
    _patch_creds(monkeypatch)
    monkeypatch.setattr(docs.gscan, 'fetch_attachment_by_message_id', lambda *a, **k: None)
    monkeypatch.setattr(docs, 'upload_file_to_folder', _ok_upload())
    try:
        body = (await _post(db, {'items': [_ITEM]})).json()
        assert body['counts']['nicht_referenzierbar'] == 1
        # Claim freigegeben -> nicht als verarbeitet markiert (spaeterer Versuch nicht blockiert).
        assert await scan_repo.is_processed(db, '<mid-1@absender05.example.com>', 0) is False
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_upload_fehler_gibt_claim_frei(monkeypatch):
    db = await _db()
    _patch_creds(monkeypatch)
    monkeypatch.setattr(docs.gscan, 'fetch_attachment_by_message_id',
                        lambda *a, **k: ('beleg.pdf', b'%PDF data'))

    async def failing_upload(credentials, *, folder_ref, filename, data, mime_type='application/pdf'):
        raise GoogleDriveUploadError('Drive verweigert.')

    monkeypatch.setattr(docs, 'upload_file_to_folder', failing_upload)
    try:
        body = (await _post(db, {'items': [_ITEM]})).json()
        assert body['counts']['fehler'] == 1
        assert 'Drive verweigert.' in body['results'][0]['detail']
        assert await scan_repo.is_processed(db, '<mid-1@absender05.example.com>', 0) is False
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_pfad_traversal_dateiname_422(monkeypatch):
    db = await _db()
    _patch_creds(monkeypatch)
    monkeypatch.setattr(docs.gscan, 'fetch_attachment_by_message_id',
                        lambda *a, **k: ('beleg.pdf', b'%PDF data'))
    monkeypatch.setattr(docs, 'upload_file_to_folder', _ok_upload())
    try:
        bad = {**_ITEM, 'ziel_dateiname': '../../etc/passwd.pdf'}
        assert (await _post(db, {'items': [bad]})).status_code == 422
        bad2 = {**_ITEM, 'ziel_dateiname': 'kein_pdf.txt'}
        assert (await _post(db, {'items': [bad2]})).status_code == 422
        # Kein Claim bei abgewiesenem Namen.
        assert await scan_repo.is_processed(db, '<mid-1@absender05.example.com>', 0) is False
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_invalider_beleg_typ_wird_zu_none(monkeypatch):
    db = await _db()
    _patch_creds(monkeypatch)
    monkeypatch.setattr(docs.gscan, 'fetch_attachment_by_message_id',
                        lambda *a, **k: ('beleg.pdf', b'%PDF data'))
    monkeypatch.setattr(docs, 'upload_file_to_folder', _ok_upload())
    try:
        item = {**_ITEM, 'beleg_typ': 'UNSINN'}
        assert (await _post(db, {'items': [item]})).status_code == 200
        db.row_factory = aiosqlite.Row
        row = await (await db.execute('SELECT beleg_typ FROM processed_message')).fetchone()
        assert row['beleg_typ'] is None  # invalider Typ -> None (kein DB-CHECK-Bruch)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_422_ohne_drive(monkeypatch):
    db = await _db()
    _patch_creds(monkeypatch, drive=False)
    try:
        res = await _post(db, {'items': [_ITEM]})
        assert res.status_code == 422
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_422_leere_auswahl(monkeypatch):
    db = await _db()
    _patch_creds(monkeypatch)
    try:
        assert (await _post(db, {'items': []})).status_code == 422
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_ungueltiges_rechnungsdatum_422_kein_claim(monkeypatch):
    """R2-P2: nicht-leeres, unparsbares Rechnungsdatum -> 422 vor jedem Side-Effect (kein still
    verworfenes period_label)."""
    db = await _db()
    _patch_creds(monkeypatch)
    monkeypatch.setattr(docs.gscan, 'fetch_attachment_by_message_id',
                        lambda *a, **k: ('beleg.pdf', b'%PDF data'))
    monkeypatch.setattr(docs, 'upload_file_to_folder', _ok_upload())
    try:
        bad = {**_ITEM, 'rechnungsdatum': '2026-13-01'}
        assert (await _post(db, {'items': [bad]})).status_code == 422
        assert await scan_repo.is_processed(db, '<mid-1@absender05.example.com>', 0) is False
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_finalisierung_fehlschlag_haelt_claim(monkeypatch):
    """R2-P2: scheitert record_processed NACH erfolgreichem Upload, bleibt der Claim erhalten
    (Datei existiert -> Retry darf nicht erneut hochladen)."""
    db = await _db()
    _patch_creds(monkeypatch)
    monkeypatch.setattr(docs.gscan, 'fetch_attachment_by_message_id',
                        lambda *a, **k: ('beleg.pdf', b'%PDF data'))
    monkeypatch.setattr(docs, 'upload_file_to_folder', _ok_upload())

    async def boom(*a, **k):
        raise RuntimeError('db busy')

    monkeypatch.setattr(docs.scan_repo, 'record_processed', boom)
    try:
        body = (await _post(db, {'items': [_ITEM]})).json()
        assert body['counts']['fehler'] == 1
        assert 'Finalisierung' in body['results'][0]['detail']
        # Claim NICHT freigegeben: is_processed bleibt True -> kein Doppel-Upload bei Retry.
        assert await scan_repo.is_processed(db, '<mid-1@absender05.example.com>', 0) is True
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_konfiguriertes_upload_ziel_wird_genutzt(monkeypatch):
    """P2: ein konfiguriertes receipt_upload-Ziel ueberschreibt den Default."""
    db = await _db()
    _patch_creds(monkeypatch, receipt_target='https://drive.google.com/drive/folders/CUSTOMID123')
    monkeypatch.setattr(docs.gscan, 'fetch_attachment_by_message_id',
                        lambda *a, **k: ('beleg.pdf', b'%PDF data'))
    erfasst = {}

    async def capture_upload(credentials, *, folder_ref, filename, data, mime_type='application/pdf'):
        erfasst['folder_ref'] = folder_ref
        return GoogleDriveFileResult(file_id='fid', file_name=filename, file_url='u', created=True)

    monkeypatch.setattr(docs, 'upload_file_to_folder', capture_upload)
    try:
        assert (await _post(db, {'items': [_ITEM]})).json()['counts']['importiert'] == 1
        assert erfasst['folder_ref'] == 'https://drive.google.com/drive/folders/CUSTOMID123'
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_upload_file_to_folder_ueberschreibt_nie_bei_namenskollision(monkeypatch):
    """P1-Regression: kollidiert der Name mit einer fremden Datei, wird suffixiert + NEU angelegt
    (POST), niemals die bestehende ueberschrieben (kein PATCH) -> kein Beleg-Datenverlust."""
    async def fake_token(_creds):
        return 'tok'

    # safe_name existiert, _2 ist frei.
    vorhanden = {'20260315_EK_Anbieter_12,34EUR.pdf'}

    async def fake_find_file(client, token, *, name, parent_id, mime_type):
        return {'id': 'old', 'name': name} if name in vorhanden else None

    methoden: list[str] = []

    async def fake_request_json(client, method, url, token, *, expected=(200,), **kwargs):
        methoden.append(method)
        import re as _re
        body = kwargs.get('data') or b''
        m = _re.search(rb'"name":\s*"([^"]+)"', body if isinstance(body, (bytes, bytearray)) else b'')
        name = m.group(1).decode('utf-8') if m else 'unbekannt'
        return {'id': 'new-fid', 'name': name}

    monkeypatch.setattr(drive_upload, '_resolve_access_token', fake_token)
    monkeypatch.setattr(drive_upload, '_find_file', fake_find_file)
    monkeypatch.setattr(drive_upload, '_request_json', fake_request_json)

    res = await drive_upload.upload_file_to_folder(
        {'client_id': 'c', 'client_secret': 's', 'refresh_token': 'r'},
        folder_ref='https://drive.google.com/drive/folders/FOLDER1',
        filename='20260315_EK_Anbieter_12,34EUR.pdf',
        data=b'%PDF zweiter beleg',
    )
    assert res.file_name == '20260315_EK_Anbieter_12,34EUR_2.pdf'  # suffixiert
    assert methoden == ['POST']  # genau ein Create, KEIN PATCH (kein Overwrite)
    assert res.created is True


# --- Live-Drive-Dedup vor Upload (Migration 083) ----------------------------------------------

import hashlib  # noqa: E402

_ITEM_MIT_NR = {'gmail_message_id': '<mid-2@absender05.example.com>', 'attachment_idx': 0,
                'ziel_dateiname': '20260315_EK_Anbieter_RE-2026-7_12,34EUR.pdf', 'beleg_typ': 'EK',
                'rechnungsdatum': '2026-03-15'}


def _no_upload(*_a, **_k):
    raise AssertionError('Upload darf bei einem Dedup-Treffer NICHT passieren')


@pytest.mark.asyncio
async def test_import_fuellt_dedup_index(monkeypatch):
    db = await _db()
    _patch_creds(monkeypatch)
    pdf = b'%PDF-1.4 inhalt'
    monkeypatch.setattr(docs.gscan, 'fetch_attachment_by_message_id', lambda *a, **k: ('b.pdf', pdf))
    monkeypatch.setattr(docs, 'upload_file_to_folder', _ok_upload())
    try:
        res = await _post(db, {'items': [_ITEM]})
        assert res.json()['counts']['importiert'] == 1
        kind, row = await dedup_index_repo.find_duplicate(db, source_sha256=hashlib.sha256(pdf).hexdigest())
        assert kind == 'sha'
        assert row['dedup_source'] == 'gmail_import'
        assert row['source_ref'] == '<mid-1@absender05.example.com>:0'
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_sha_treffer_im_index_blockt_upload(monkeypatch):
    db = await _db()
    _patch_creds(monkeypatch)
    pdf = b'%PDF-1.4 inhalt'
    sha = hashlib.sha256(pdf).hexdigest()
    # Beleg liegt schon in der Ablage (Backfill-Zeile).
    await dedup_index_repo.record(db, source_sha256=sha, dedup_source='backfill',
                                  source_ref='alt.pdf', ziel_dateiname='alt.pdf')
    monkeypatch.setattr(docs.gscan, 'fetch_attachment_by_message_id', lambda *a, **k: ('beleg.pdf', pdf))
    monkeypatch.setattr(docs, 'upload_file_to_folder', _no_upload)
    try:
        body = (await _post(db, {'items': [_ITEM]})).json()
        assert body['counts']['dublette'] == 1
        assert body['counts']['importiert'] == 0
        assert body['counts']['fehler'] == 0
        assert body['results'][0]['status'] == 'dublette'
        # processed_message dauerhaft als 'dublette' markiert (kein Re-Fetch beim naechsten Scan).
        db.row_factory = aiosqlite.Row
        row = await (await db.execute('SELECT status FROM processed_message')).fetchone()
        assert row['status'] == 'dublette'
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_release_gmail_claim_entfernt_dedup_zeile(monkeypatch):
    # Force-Reprocess-Baustein (Codex-P2): nach Claim-Ruecknahme darf die alte dedup_index-Zeile
    # den Re-Upload NICHT mehr als Dublette blockieren.
    db = await _db()
    _patch_creds(monkeypatch)
    pdf = b'%PDF-1.4 inhalt'
    monkeypatch.setattr(docs.gscan, 'fetch_attachment_by_message_id', lambda *a, **k: ('b.pdf', pdf))
    monkeypatch.setattr(docs, 'upload_file_to_folder', _ok_upload())
    try:
        assert (await _post(db, {'items': [_ITEM]})).json()['counts']['importiert'] == 1
        sha = hashlib.sha256(pdf).hexdigest()
        assert (await dedup_index_repo.find_duplicate(db, source_sha256=sha))[0] == 'sha'
        await docs._release_gmail_claim(db, gmail_message_id='<mid-1@absender05.example.com>', attachment_idx=0)
        assert (await dedup_index_repo.find_duplicate(db, source_sha256=sha))[0] is None
        assert await scan_repo.is_processed(db, '<mid-1@absender05.example.com>', 0) is False
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_semantic_treffer_wird_review_kandidat_kein_upload(monkeypatch):
    db = await _db()
    _patch_creds(monkeypatch)
    # Vorhandener Beleg, GLEICHER Zweitschluessel, ANDERE Bytes (re-gerendert).
    await dedup_index_repo.record(db, source_sha256='anderer-sha', semantic_key='RE-2026-7|12,34EUR',
                                  dedup_source='backfill', source_ref='vorhandener.pdf',
                                  ziel_dateiname='vorhandener.pdf')
    monkeypatch.setattr(docs.gscan, 'fetch_attachment_by_message_id',
                        lambda *a, **k: ('beleg.pdf', b'%PDF voellig andere bytes'))
    monkeypatch.setattr(docs, 'upload_file_to_folder', _no_upload)
    try:
        body = (await _post(db, {'items': [_ITEM_MIT_NR]})).json()
        assert body['counts']['duplicate_candidate'] == 1
        assert body['counts']['importiert'] == 0
        assert body['counts']['fehler'] == 0
        r0 = body['results'][0]
        assert r0['status'] == 'duplicate_candidate'
        assert 'vorhandener.pdf' in (r0['detail'] or '')
        # Als 'manuell' finalisiert -> haelt die Periode offen (period_offene_manuell-Kopplung).
        assert await scan_repo.period_offene_manuell(db, '2026-03') == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_ohne_drive_ziel_keine_externen_aufrufe(monkeypatch):
    db = await _db()
    _patch_creds(monkeypatch, receipt_target=None)

    def verboten(*args, **kwargs):
        raise AssertionError('Ohne Ziel darf kein externer Zugriff erfolgen')

    monkeypatch.setattr(docs.gscan, 'fetch_attachment_by_message_id', verboten)
    monkeypatch.setattr(docs, 'upload_file_to_folder', verboten)
    try:
        response = await _post(db, {'items': [_ITEM]})
        assert response.status_code == 422
        assert 'Zielordner' in response.json()['detail']
    finally:
        await db.close()
