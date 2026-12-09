"""Schnittstellen-Tests der Fristenquelle gegen eine Temp-YAML (nie die echte fristen.yaml)."""
import os

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.routes import fristen_quelle
from app.core.config import settings
from app.main import app

YAML_GUELTIG = """\
# Kommentar wie in der echten Datei
fristen:
  - id: ustva-2026-12
    titel: "USt-Voranmeldung Dezember 2026"
    faellig: 2027-01-11
    status: offen
    notiz: "wird nicht ausgeliefert"
  - id: oss-2026-q3
    titel: "OSS-Meldung Q3/2026"
    faellig: "2026-10-23"
    status: erledigt
  - id: ohne-status
    titel: "Frist ohne Status"
    faellig: 2026-11-15
  - id: kaputt-datum
    titel: "Datum unlesbar"
    faellig: "23.10.2026"
  - titel: "ohne id"
    faellig: 2026-12-01
  - id: ustva-2026-12
    titel: "Doppelt"
    faellig: 2027-01-11
"""


@pytest.fixture
async def klient(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, 'datev_data_root', tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as c:
        yield c, tmp_path


async def test_liest_temp_yaml_und_sortiert_nach_faelligkeit(klient):
    c, ordner = klient
    (ordner / 'fristen.yaml').write_text(YAML_GUELTIG, encoding='utf-8')
    r = await c.get('/api/fristen-quelle')
    assert r.status_code == 200
    body = r.json()
    assert body['datei'] == 'fristen.yaml'
    assert body['stand']
    assert body['fristen'] == [
        {'id': 'oss-2026-q3', 'titel': 'OSS-Meldung Q3/2026', 'faellig': '2026-10-23', 'status': 'erledigt'},
        {'id': 'ohne-status', 'titel': 'Frist ohne Status', 'faellig': '2026-11-15', 'status': 'offen'},
        {'id': 'ustva-2026-12', 'titel': 'USt-Voranmeldung Dezember 2026', 'faellig': '2027-01-11', 'status': 'offen'},
    ]


async def test_ungueltige_eintraege_werden_gemeldet_nicht_verschluckt(klient):
    c, ordner = klient
    (ordner / 'fristen.yaml').write_text(YAML_GUELTIG, encoding='utf-8')
    fehler = (await c.get('/api/fristen-quelle')).json()['fehler']
    assert len(fehler) == 3
    assert any('kaputt-datum' in f for f in fehler)
    assert any('id fehlt' in f for f in fehler)
    assert any('doppelt' in f for f in fehler)


async def test_liest_nur_und_schreibt_nie(klient):
    c, ordner = klient
    pfad = ordner / 'fristen.yaml'
    pfad.write_text(YAML_GUELTIG, encoding='utf-8')
    os.utime(pfad, (1_700_000_000, 1_700_000_000))
    vorher = (pfad.read_bytes(), pfad.stat().st_mtime)
    await c.get('/api/fristen-quelle')
    assert (pfad.read_bytes(), pfad.stat().st_mtime) == vorher
    assert sorted(p.name for p in ordner.iterdir()) == ['fristen.yaml']


async def test_fehlende_datei_ergibt_404(klient):
    c, _ = klient
    r = await c.get('/api/fristen-quelle')
    assert r.status_code == 404
    assert 'fristen.yaml' in r.json()['detail']


async def test_kaputtes_yaml_ergibt_422(klient):
    c, ordner = klient
    (ordner / 'fristen.yaml').write_text('fristen: [unvollständig\n', encoding='utf-8')
    r = await c.get('/api/fristen-quelle')
    assert r.status_code == 422


async def test_falsche_wurzel_ergibt_422(klient):
    c, ordner = klient
    (ordner / 'fristen.yaml').write_text('- nur eine Liste\n', encoding='utf-8')
    assert (await c.get('/api/fristen-quelle')).status_code == 422


@pytest.mark.parametrize('inhalt', ['[]\n', 'fristen: false\n', 'fristen: {}\n', 'fristen: 0\n'])
async def test_falsche_typen_ergeben_422_statt_leerer_liste(klient, inhalt):
    c, ordner = klient
    (ordner / 'fristen.yaml').write_text(inhalt, encoding='utf-8')
    assert (await c.get('/api/fristen-quelle')).status_code == 422


async def test_falsche_kodierung_ergibt_422(klient):
    c, ordner = klient
    (ordner / 'fristen.yaml').write_bytes('fristen:\n  - id: a\n    titel: "Gebühr"\n'.encode('cp1252'))
    r = await c.get('/api/fristen-quelle')
    assert r.status_code == 422
    assert 'UTF-8' in r.json()['detail']


async def test_fehlender_schluessel_ergibt_leere_liste(klient):
    c, ordner = klient
    (ordner / 'fristen.yaml').write_text('sonstwas: 1\n', encoding='utf-8')
    body = (await c.get('/api/fristen-quelle')).json()
    assert body['fristen'] == [] and body['fehler'] == []


async def test_leere_datei_ergibt_leere_liste(klient):
    c, ordner = klient
    (ordner / 'fristen.yaml').write_text('', encoding='utf-8')
    body = (await c.get('/api/fristen-quelle')).json()
    assert body['fristen'] == [] and body['fehler'] == []


def test_id_mit_steuerzeichen_wird_abgewiesen():
    fristen, fehler = fristen_quelle.parse_fristen(
        'fristen:\n  - id: "frist\\nX-TEST:zusatz"\n    titel: T\n    faellig: 2026-10-23\n'
    )
    assert fristen == [] and len(fehler) == 1 and 'unzulässige' in fehler[0]


def test_zeitpunkt_statt_datum_wird_abgewiesen():
    fristen, fehler = fristen_quelle.parse_fristen(
        'fristen:\n  - id: a\n    titel: T\n    faellig: 2026-10-23 10:00:00\n'
    )
    assert fristen == [] and len(fehler) == 1
