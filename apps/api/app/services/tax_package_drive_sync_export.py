"""Lokaler Drive-Sync-Export fuer FYNESTRA-Steuerpakete.

Schreibt entpackte Paketordner in den Google-Drive-Desktop-Mount. Das ist bewusst
kein OAuth-Upload: Drive Desktop synchronisiert den lokalen Ordner nach Google Drive.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import io
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import threading
import uuid
import zipfile


from app.core.config import settings

BUCHHALTUNG_DRIVE_ROOT = settings.buchhaltung_drive_root


def steuerpaket_drive_base(period_year: int, country: str = 'DE', root: Path | None = None) -> Path:
    """Monatsordner unter `<konfigurierter Ordner>/<Jahr>/Steuerpaket/<Land>`."""
    root = root or settings.steuerpaket_drive_root or BUCHHALTUNG_DRIVE_ROOT
    if root is None:
        raise ValueError('Drive-Ablage ist nicht konfiguriert')
    return root / str(period_year) / 'Steuerpaket' / country


def fynestra_final_drive_base(period_year: int, country: str = 'DE') -> Path:
    return steuerpaket_drive_base(period_year, country) / 'Fynestra final'


FYNESTRA_FINAL_DRIVE_BASE = None


@dataclass(frozen=True)
class TaxPackageDriveSyncExportResult:
    folder_name: str
    local_path: Path
    folder_url: str
    archived_path: Path | None
    written_files: list[str]


def _extract_zip_root(zip_bytes: bytes, target: Path, *, strip_root: str) -> list[str]:
    written: list[str] = []
    target_resolved = target.resolve()
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            member = PurePosixPath(info.filename)
            parts = member.parts
            if parts and parts[0] == strip_root:
                parts = parts[1:]
            if not parts:
                continue
            arcname = PurePosixPath(*parts).as_posix()
            output = (target / arcname).resolve()
            if not (output == target_resolved or target_resolved in output.parents):
                raise ValueError(f'ZIP-Member ausserhalb Ziel abgewiesen: {info.filename!r}')
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(archive.read(info))
            written.append(arcname)
    return written


def _cleanup_orphaned_tmp_dirs(drive_base: Path, *, max_age: timedelta = timedelta(days=1)) -> None:
    """Räumt verwaiste .tmp-*-Ordner auf (z.B. nach einem abgebrochenen Export/Prozessabsturz
    während des Schreibens). Nur Ordner älter als max_age werden entfernt - ein GERADE
    laufender Export hat einen frischen mtime und ist davon nie betroffen. Best effort: Fehler
    beim Aufräumen dürfen den eigentlichen Export nicht verhindern."""
    if not drive_base.is_dir():
        return
    now = datetime.now().timestamp()
    for entry in drive_base.glob('*.tmp-*'):
        try:
            if entry.is_dir() and now - entry.stat().st_mtime > max_age.total_seconds():
                shutil.rmtree(entry, ignore_errors=True)
        except OSError:
            continue


# In-Process-Serialisierung des kritischen Abschnitts (archivieren + atomar ersetzen) je
# Zielordner (P2-4, Codex-Review): der eindeutige tmp-Ordner pro Aufruf (s.o.) verhindert
# bereits, dass ein zweiter Export den tmp-Ordner des ersten mitten im Schreiben löscht - ein
# enges TOCTOU-Fenster blieb aber zwischen "alten Ordner archivieren" und "neuen Ordner
# ersetzen", wenn zwei Aufrufe wirklich gleichzeitig denselben Zielordner treffen.
# export_tax_package_zip_to_drive_sync ist eine SYNCHRONE Funktion (kein await im Aufrufpfad -
# die Route ruft sie blockierend auf); threading.Lock statt asyncio.Lock, damit die Sperre auch
# greift, wenn die Funktion je (z.B. später) aus einem Thread-Pool oder direkt aus einem Skript
# aufgerufen wird. Referenzzählung statt eines einfachen Caps: ein Eintrag verlässt die
# Registry erst, wenn ihn niemand mehr hält/erwartet - kein Eviction-Risiko während aktiver
# Nutzung, aber trotzdem kein unbegrenztes Wachstum (die Registry enthält nur GERADE
# umkämpfte Zielordner, nie alle je exportierten).
_export_target_locks: dict[str, threading.Lock] = {}
_export_target_lock_refcounts: dict[str, int] = {}
_export_target_locks_guard = threading.Lock()


class _ExportTargetLock:
    """Kontextmanager: hält den Lock für genau EINEN Zielordner (per Pfad-String)."""

    def __init__(self, target: Path) -> None:
        self._key = str(target)
        self._lock: threading.Lock | None = None

    def __enter__(self) -> '_ExportTargetLock':
        with _export_target_locks_guard:
            lock = _export_target_locks.setdefault(self._key, threading.Lock())
            _export_target_lock_refcounts[self._key] = _export_target_lock_refcounts.get(self._key, 0) + 1
        lock.acquire()
        self._lock = lock
        return self

    def __exit__(self, *exc_info: object) -> None:
        assert self._lock is not None
        self._lock.release()
        with _export_target_locks_guard:
            remaining = _export_target_lock_refcounts.get(self._key, 1) - 1
            if remaining <= 0:
                _export_target_lock_refcounts.pop(self._key, None)
                _export_target_locks.pop(self._key, None)
            else:
                _export_target_lock_refcounts[self._key] = remaining


def _archive_existing_folder(folder: Path, archive_root: Path) -> Path | None:
    if not folder.exists():
        return None
    archive_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    archive_target = archive_root / f'{stamp}_{folder.name}'
    counter = 2
    while archive_target.exists():
        archive_target = archive_root / f'{stamp}_{counter}_{folder.name}'
        counter += 1
    os.replace(folder, archive_target)
    return archive_target


def export_tax_package_zip_to_drive_sync(
    *,
    zip_bytes: bytes,
    zip_root_folder: str,
    final_folder_name: str,
    drive_base: Path | None = FYNESTRA_FINAL_DRIVE_BASE,
) -> TaxPackageDriveSyncExportResult:
    """Entpackt ein Bundle atomar nach `drive_base/final_folder_name`.

    Guardrails: Es werden nur stabile FYNESTRA-Ordner direkt unter `Fynestra final`
    ersetzt; vorhandene Ordner werden vorher nach `_Archiv` verschoben.
    """
    if drive_base is None:
        raise ValueError('Drive-Ablage ist nicht konfiguriert')
    if Path(final_folder_name).name != final_folder_name or not final_folder_name.endswith('_FYNESTRA'):
        raise ValueError(f'Ungueltiger FYNESTRA-Zielordner: {final_folder_name}')
    if not drive_base.parent.exists():
        raise ValueError(
            f'Drive-Mount nicht gefunden: {drive_base.parent} '
            '(Google-Drive-Desktop-Sync aktiv?)'
        )
    if drive_base.exists() and drive_base.is_symlink():
        raise ValueError(f'Ungueltiges Drive-Ziel abgewiesen: {drive_base}')

    drive_base.mkdir(parents=True, exist_ok=True)
    base_resolved = drive_base.resolve()
    target = drive_base / final_folder_name
    if target.resolve().parent != base_resolved:
        raise ValueError(f'Ungueltiges/unerwartetes Drive-Ziel abgewiesen: {target}')

    _cleanup_orphaned_tmp_dirs(drive_base)
    # Eindeutiger tmp-Ordner PRO AUFRUF (uuid4-Suffix) statt eines deterministischen Pfads:
    # bei einem deterministischen Pfad würde ein zweiter paralleler Export (Doppel-Klick) den
    # tmp-Ordner des ersten Laufs mitten im Schreiben löschen (exists()+rmtree traf denselben
    # Pfad). Mit eindeutigem Pfad kann sich das nicht mehr überschneiden; os.replace unten
    # bleibt für den finalen Ziel-Ordner atomar.
    tmp = drive_base / f'{final_folder_name}.tmp-{uuid.uuid4().hex}'
    tmp.mkdir(parents=True, exist_ok=False)
    try:
        written = _extract_zip_root(zip_bytes, tmp, strip_root=zip_root_folder)
        # Kritischer Abschnitt: nur archivieren+ersetzen läuft unter Lock (Extraktion in den
        # eindeutigen tmp-Ordner ist bereits kollisionsfrei und darf parallel laufen).
        with _ExportTargetLock(target):
            archived = _archive_existing_folder(target, drive_base / '_Archiv')
            os.replace(tmp, target)
    except Exception:
        if tmp.exists():
            shutil.rmtree(tmp)
        raise

    return TaxPackageDriveSyncExportResult(
        folder_name=final_folder_name,
        local_path=target,
        folder_url=target.resolve().as_uri(),
        archived_path=archived,
        written_files=written,
    )


# ---------------------------------------------------------------------------
# ELSTER-Übertragungsprotokoll im Monatsordner der Kanzlei (Teilauftrag 1)
# ---------------------------------------------------------------------------

_MONATE = ('Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August',
           'September', 'Oktober', 'November', 'Dezember')
DRIVE_ITEM_ID_ATTR = 'com.google.drivefs.item-id#S'
_DRIVE_ITEM_ID = re.compile(r'[A-Za-z0-9_-]{10,}')


def steuerpaket_monatsordner(period_year: int, period_kind: str, period_index: int) -> str:
    """Monatsordner für die Periode; Quartale liegen im Ordner ihres letzten Monats."""
    monat = period_index if period_kind == 'monat' else period_index * 3
    return f'{period_year}-{monat:02d}_{_MONATE[monat - 1]}_Steuerpaket_DE'


@dataclass(frozen=True)
class ProtokollAblage:
    pfad: Path
    archiviert: Path | None


def protokoll_ablegen(pdf: bytes, *, de_base: Path, ordnername: str, dateiname: str) -> ProtokollAblage:
    """Legt das Protokoll atomar nach `<de_base>/<ordnername>/Sonstige/<dateiname>`; eine Datei
    mit gleichem Namen wandert vorher nach `Sonstige/_Archiv/`. Fehlende Ordner entstehen, der
    Land-Ordner selbst muss existieren (sonst ist der Drive-Mount nicht da)."""
    if Path(ordnername).name != ordnername or Path(dateiname).name != dateiname:
        raise ValueError(f'Ungueltiges Protokoll-Ziel abgewiesen: {ordnername}/{dateiname}')
    if not de_base.is_dir() or de_base.is_symlink():
        raise ValueError(f'Drive-Ordner nicht gefunden: {de_base} (Google-Drive-Desktop-Sync aktiv?)')
    ziel_dir = de_base / ordnername / 'Sonstige'
    ziel_dir.mkdir(parents=True, exist_ok=True)
    ziel = ziel_dir / dateiname
    tmp = ziel_dir / f'.{dateiname}.tmp-{uuid.uuid4().hex}'
    tmp.write_bytes(pdf)
    try:
        with _ExportTargetLock(ziel):
            archiviert = None
            if ziel.exists():
                archiv = ziel_dir / '_Archiv'
                archiv.mkdir(exist_ok=True)
                stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                archiviert = archiv / f'{stamp}_{dateiname}'
                counter = 2
                while archiviert.exists():
                    archiviert = archiv / f'{stamp}_{counter}_{dateiname}'
                    counter += 1
                os.replace(ziel, archiviert)
            os.replace(tmp, ziel)
    finally:
        if tmp.exists():
            tmp.unlink()
    return ProtokollAblage(pfad=ziel, archiviert=archiviert)


def protokoll_ablage_zurücknehmen(ablage: ProtokollAblage) -> None:
    """Macht protokoll_ablegen rückgängig, wenn der Datenbankschritt danach scheitert."""
    with _ExportTargetLock(ablage.pfad):
        if ablage.pfad.exists():
            ablage.pfad.unlink()
        if ablage.archiviert is not None and ablage.archiviert.exists():
            os.replace(ablage.archiviert, ablage.pfad)
            try:
                ablage.archiviert.parent.rmdir()  # nur, wenn _Archiv dadurch leer ist
            except OSError:
                pass


def drive_datei_id(pfad: Path, *, symlink_folgen: bool = True) -> str | None:
    """Drive-Datei-ID, die Google Drive für Desktop als Dateiattribut setzt (sobald die Datei
    synchronisiert ist); None, solange es fehlt. symlink_folgen=False liest das Attribut des
    Pfads selbst (`xattr -s`), nie das Ziel eines Symlinks."""
    try:
        ergebnis = subprocess.run(['xattr', *([] if symlink_folgen else ['-s']), '-p', DRIVE_ITEM_ID_ATTR, str(pfad)],
                                  capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    wert = ergebnis.stdout.strip() if ergebnis.returncode == 0 else ''
    return wert if _DRIVE_ITEM_ID.fullmatch(wert) else None


def drive_link(item_id: str) -> str:
    return f'https://drive.google.com/file/d/{item_id}/view'
