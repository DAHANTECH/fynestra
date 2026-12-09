"""Tests fuer die Fixkosten-Quelle (G3): lokales Lesen ueber den geteilten safe_local_read-Helfer.

breakeven_source hatte bisher keine eigene Read-Coverage. Diese Tests pinnen das nach aussen
sichtbare Verhalten des lokalen Lesepfads fest (Traversal-/Symlink-/FIFO-Abwehr, max_bytes-Cap),
damit die P3-#3-Konsolidierung byte-gleich bleibt.
"""
import os

import pytest

from app.services import breakeven_source as bs


class _DummyDB:
    pass


def _patch_cfg(monkeypatch, *, costs=None, drive=None):
    async def fake(_db, service):
        if service == 'breakeven_costs':
            return costs
        if service == 'google_drive':
            return drive
        return None
    monkeypatch.setattr(bs, 'get_credentials', fake)


async def test_local_read_ok(monkeypatch, tmp_path):
    (tmp_path / 'fix.csv').write_bytes(b'name;betrag\nMiete;1000')
    _patch_cfg(monkeypatch, costs={'local_archive_folder_path': str(tmp_path)})
    data, name, st = await bs.read_breakeven_source(_DummyDB(), ref='fix.csv')
    assert (data, name, st) == (b'name;betrag\nMiete;1000', 'fix.csv', 'local')


async def test_local_read_blockiert_traversal(monkeypatch, tmp_path):
    _patch_cfg(monkeypatch, costs={'local_archive_folder_path': str(tmp_path)})
    for bad in ('../secret.csv', 'sub/x.csv', '/etc/passwd'):
        with pytest.raises(bs.BreakevenSourceError):
            await bs.read_breakeven_source(_DummyDB(), ref=bad)


async def test_local_read_blockiert_symlink(monkeypatch, tmp_path):
    outside = tmp_path.parent / 'outside.csv'
    outside.write_bytes(b'GEHEIM')
    os.symlink(outside, tmp_path / 'evil.csv')
    _patch_cfg(monkeypatch, costs={'local_archive_folder_path': str(tmp_path)})
    with pytest.raises(bs.BreakevenSourceError):
        await bs.read_breakeven_source(_DummyDB(), ref='evil.csv')


async def test_local_read_fifo_blockiert_nicht(monkeypatch, tmp_path):
    os.mkfifo(tmp_path / 'fifo.csv')
    _patch_cfg(monkeypatch, costs={'local_archive_folder_path': str(tmp_path)})
    with pytest.raises(bs.BreakevenSourceError):
        await bs.read_breakeven_source(_DummyDB(), ref='fifo.csv')


async def test_local_read_nicht_erlaubte_endung(monkeypatch, tmp_path):
    (tmp_path / 'data.txt').write_bytes(b'x')
    _patch_cfg(monkeypatch, costs={'local_archive_folder_path': str(tmp_path)})
    with pytest.raises(bs.BreakevenSourceError):
        await bs.read_breakeven_source(_DummyDB(), ref='data.txt')


async def test_local_read_nicht_gefunden(monkeypatch, tmp_path):
    _patch_cfg(monkeypatch, costs={'local_archive_folder_path': str(tmp_path)})
    with pytest.raises(bs.BreakevenSourceError):
        await bs.read_breakeven_source(_DummyDB(), ref='fehlt.csv')


async def test_local_read_max_bytes_cap(monkeypatch, tmp_path):
    """Die fstat-Vorpruefung faengt eine zu grosse Datei VOR dem Materialisieren ab."""
    (tmp_path / 'gross.csv').write_bytes(b'X' * 100)
    _patch_cfg(monkeypatch, costs={'local_archive_folder_path': str(tmp_path)})
    with pytest.raises(bs.BreakevenSourceTooLarge):
        await bs.read_breakeven_source(_DummyDB(), ref='gross.csv', max_bytes=10)


async def test_local_read_max_bytes_genau_passend(monkeypatch, tmp_path):
    (tmp_path / 'ok.csv').write_bytes(b'X' * 10)
    _patch_cfg(monkeypatch, costs={'local_archive_folder_path': str(tmp_path)})
    data, name, st = await bs.read_breakeven_source(_DummyDB(), ref='ok.csv', max_bytes=10)
    assert data == b'X' * 10 and name == 'ok.csv' and st == 'local'
