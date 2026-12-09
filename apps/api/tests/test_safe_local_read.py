"""Tests fuer den geteilten TOCTOU-/Symlink-/FIFO-sicheren Lese-Open (P3 #3 Konsolidierung).

Drei Aufrufer (tax_package_bundle_repo, fyrst_source, breakeven_source) teilen jetzt denselben
sicherheitskritischen Open. Der Open ist in zwei Schritte getrennt (open_nofollow_fd +
regular_reader), damit jeder Aufrufer die Open-Phase (gemappt) von der Post-Open-Phase (roh)
trennen kann - das pinnt die Byte-Gleichheit fest.
"""
import os
import stat

import pytest

from app.services.safe_local_read import (
    SafeLocalReadError,
    SafeLocalReadNotRegular,
    open_nofollow_fd,
    regular_reader,
)


def test_open_und_reader_liefern_inhalt_und_fstat(tmp_path):
    f = tmp_path / 'a.bin'
    f.write_bytes(b'inhalt-1234')
    fd = open_nofollow_fd(str(f))
    fh, st = regular_reader(fd)
    with fh:
        assert fh.read() == b'inhalt-1234'
    assert st.st_size == len(b'inhalt-1234')
    assert stat.S_ISREG(st.st_mode)


def test_open_nicht_vorhanden_propagiert_filenotfound(tmp_path):
    with pytest.raises(FileNotFoundError):
        open_nofollow_fd(str(tmp_path / 'gibt-es-nicht.bin'))


def test_open_symlink_wird_nicht_gefolgt(tmp_path):
    """O_NOFOLLOW: ein Symlink-Ziel darf nicht geoeffnet werden -> roher OSError (ELOOP),
    KEIN gewrappter Typ (Aufrufer mappt den Open-Fehler selbst und behaelt den Klassennamen)."""
    target = tmp_path / 'ziel.bin'
    target.write_bytes(b'GEHEIM')
    link = tmp_path / 'link.bin'
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip('Symlinks auf dieser Plattform nicht verfuegbar')
    with pytest.raises(OSError) as ei:
        open_nofollow_fd(str(link))
    assert not isinstance(ei.value, SafeLocalReadError)  # roh, nicht gewrappt


def test_reader_fifo_ist_keine_regulaere_datei(tmp_path):
    """Ein FIFO oeffnet dank O_NONBLOCK sofort (kein Block), ist aber nicht regulaer ->
    regular_reader schliesst den fd und wirft SafeLocalReadNotRegular."""
    fifo = tmp_path / 'pipe'
    os.mkfifo(fifo)
    fd = open_nofollow_fd(str(fifo))   # blockiert NICHT
    with pytest.raises(SafeLocalReadNotRegular):
        regular_reader(fd)             # schliesst fd selbst


def test_reader_verzeichnis_ist_keine_regulaere_datei(tmp_path):
    d = tmp_path / 'ordner'
    d.mkdir()
    fd = open_nofollow_fd(str(d))
    with pytest.raises(SafeLocalReadNotRegular):
        regular_reader(fd)


def test_not_regular_ist_kein_oserror():
    # Aufrufer fangen NotRegular getrennt; es darf KEIN OSError sein, sonst sammelt ein
    # generisches except OSError (Open-Mapping) es faelschlich ein -> Byte-Gleichheit brechen.
    assert issubclass(SafeLocalReadNotRegular, SafeLocalReadError)
    assert not issubclass(SafeLocalReadNotRegular, OSError)
