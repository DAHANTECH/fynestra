import os
from pathlib import Path

import pytest

from app.services import payout_csv_source


def test_resolve_csv_findet_vorhandene_datei_byte_identisch(tmp_path: Path):
    (tmp_path / 'stripe_2026-04.csv').write_bytes(b'Datum;Betrag\r\n2026-04-01;100,00\r\n')

    result = payout_csv_source.resolve_csv('stripe', 2026, 4, base=tmp_path)

    assert result.status == 'gefunden'
    assert result.filename == 'stripe_2026-04.csv'
    assert result.data == b'Datum;Betrag\r\n2026-04-01;100,00\r\n'


def test_resolve_csv_meldet_fehlende_datei_in_intaktem_ordner(tmp_path: Path):
    result = payout_csv_source.resolve_csv('paypal', 2026, 6, base=tmp_path)

    assert result.status == 'fehlt'
    assert result.data is None
    assert 'paypal_2026-06.csv' in result.reason


def test_resolve_csv_meldet_fehlenden_mount_als_nicht_pruefbar_statt_crash(tmp_path: Path):
    nicht_gemounteter_ordner = tmp_path / 'nicht-vorhanden'

    result = payout_csv_source.resolve_csv('stripe', 2026, 1, base=nicht_gemounteter_ordner)

    assert result.status == 'nicht_pruefbar'
    assert result.data is None
    assert str(nicht_gemounteter_ordner) in result.reason


def test_resolve_csv_lehnt_datei_symlink_als_nicht_pruefbar_ab(tmp_path: Path):
    real_target = tmp_path / 'geheim.csv'
    real_target.write_text('sollte nicht eingebettet werden', encoding='utf-8')
    symlink_path = tmp_path / 'stripe_2026-02.csv'
    os.symlink(real_target, symlink_path)

    result = payout_csv_source.resolve_csv('stripe', 2026, 2, base=tmp_path)

    assert result.status == 'nicht_pruefbar'
    assert result.data is None


def test_resolve_csv_lehnt_eltern_symlink_als_nicht_pruefbar_ab(tmp_path: Path):
    # Das Wurzelverzeichnis selbst ist ein Symlink auf einen echten Ordner mit der Datei drin -
    # die Datei existiert real, wird aber über den gepinnten Verzeichnis-Deskriptor (O_NOFOLLOW
    # auf den Ordner) bewusst NICHT gefunden, statt dem Symlink stillschweigend zu folgen.
    real_dir = tmp_path / 'echter_ordner'
    real_dir.mkdir()
    (real_dir / 'stripe_2026-03.csv').write_text('a;b\r\n1;2\r\n', encoding='utf-8')
    symlinked_root = tmp_path / 'verlinkter_ordner'
    os.symlink(real_dir, symlinked_root, target_is_directory=True)

    result = payout_csv_source.resolve_csv('stripe', 2026, 3, base=symlinked_root)

    assert result.status == 'nicht_pruefbar'
    assert result.data is None


def test_resolve_csv_faengt_lesefehler_nach_erfolgreichem_open_ab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Simuliert einen Cloud-Sync-I/O-Fehler NACH erfolgreichem Open (Datei laut Verzeichnis da,
    # Inhalt aber nicht lesbar) - darf nie als Crash/500 nach oben durchschlagen.
    (tmp_path / 'stripe_2026-01.csv').write_text('a;b\r\n1;2\r\n', encoding='utf-8')
    original_regular_reader = payout_csv_source.regular_reader

    class _BoomFile:
        def __init__(self, real_fh):
            self._real = real_fh

        def read(self):
            raise OSError('Simulierter Cloud-I/O-Fehler')

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            self._real.close()
            return False

    def boom_regular_reader(fd):
        fh, st = original_regular_reader(fd)
        return _BoomFile(fh), st

    monkeypatch.setattr(payout_csv_source, 'regular_reader', boom_regular_reader)

    result = payout_csv_source.resolve_csv('stripe', 2026, 1, base=tmp_path)

    assert result.status == 'nicht_pruefbar'
    assert result.data is None
    assert 'I/O-Fehler' in result.reason


def test_scan_periods_findet_nur_passenden_kanal_und_jahr(tmp_path: Path):
    (tmp_path / 'stripe_2026-01.csv').write_text('x', encoding='utf-8')
    (tmp_path / 'stripe_2026-03.csv').write_text('x', encoding='utf-8')
    (tmp_path / 'paypal_2026-01.csv').write_text('x', encoding='utf-8')
    (tmp_path / 'stripe_2025-12.csv').write_text('x', encoding='utf-8')

    scan = payout_csv_source.scan_periods('stripe', base=tmp_path)

    assert scan.ok is True
    assert scan.periods == ('2025-12', '2026-01', '2026-03')


def test_scan_periods_ok_false_wenn_mount_fehlt_statt_leer_bereit(tmp_path: Path):
    scan = payout_csv_source.scan_periods('stripe', base=tmp_path / 'kein-mount')

    assert scan.ok is False
    assert scan.periods == ()
    assert scan.reason


def test_scan_periods_meldet_scan_fehler_statt_leer_bereit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def boom_scandir(path):
        raise PermissionError('Simulierter Scan-Fehler')

    monkeypatch.setattr(payout_csv_source.os, 'scandir', boom_scandir)

    scan = payout_csv_source.scan_periods('stripe', base=tmp_path)

    assert scan.ok is False
    assert scan.periods == ()
    assert 'Scan-Fehler' in scan.reason or 'PermissionError' in scan.reason


def test_scan_periods_ignoriert_ungueltigen_monat_im_dateinamen(tmp_path: Path):
    (tmp_path / 'stripe_2026-13.csv').write_text('x', encoding='utf-8')  # Tippfehler-Monat
    (tmp_path / 'stripe_2026-00.csv').write_text('x', encoding='utf-8')  # Tippfehler-Monat
    (tmp_path / 'stripe_2026-05.csv').write_text('x', encoding='utf-8')  # gültig

    scan = payout_csv_source.scan_periods('stripe', base=tmp_path)

    assert scan.ok is True
    assert scan.periods == ('2026-05',)
