"""Private Dateikopien, konsistente SQLite-Schnappschüsse und sicheres tar."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import inspect
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import stat
import subprocess
import tarfile
import time

SQLITE_MAGIC = b'SQLite format 3\0'
REPO = Path(__file__).resolve().parents[5]
MIGRATIONEN = Path(__file__).resolve().parents[3] / 'migrations'


def reserviert(name: str) -> bool:
    return name == '.wiederherstellung' or name.startswith('.vor-wiederherstellung-')


def jetzt() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(pfad: Path) -> str:
    with pfad.open('rb') as datei:
        return hashlib.file_digest(datei, 'sha256').hexdigest()


def migrationsnummer(name: str | None) -> int:
    treffer = re.match(r'^(\d+)_', name or '')
    return int(treffer[1]) if treffer else -1


def schema_version(db: sqlite3.Connection) -> str | None:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='_migrations'").fetchone():
        return None
    namen = [r[0] for r in db.execute('SELECT name FROM _migrations') if migrationsnummer(r[0]) >= 0]
    return max(namen, key=lambda n: (migrationsnummer(n), n), default=None)


def datenbank_info(pfad: Path) -> dict:
    with closing(sqlite3.connect(pfad.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        integritaet = '\n'.join(r[0] for r in db.execute('PRAGMA integrity_check'))
        tabellen = {}
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
            if not name.startswith('sqlite_'):
                zitiert = '"' + name.replace('"', '""') + '"'
                tabellen[name] = db.execute(f'SELECT COUNT(*) FROM {zitiert}').fetchone()[0]
        return {'tabellen': tabellen, 'schema_version': schema_version(db), 'integritaet': integritaet}


def _schnappschuss(quelle: Path, ziel: Path) -> None:
    gesamtfrist = time.monotonic() + 30 * 60
    frist = time.monotonic() + 60

    def fortschritt(status, rest, gesamt):
        nonlocal frist
        if time.monotonic() > gesamtfrist:
            raise TimeoutError('SQLite-Schnappschuss überschreitet die Gesamtfrist von 30 Minuten.')
        if status == sqlite3.SQLITE_OK:
            frist = time.monotonic() + 60
        if time.monotonic() > frist:
            raise TimeoutError('SQLite-Schnappschuss überschreitet die Wartezeit.')

    with closing(sqlite3.connect(quelle.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        with closing(sqlite3.connect(ziel)) as kopie:
            db.backup(kopie, pages=1024, progress=fortschritt)
            # Die Kopie braucht keine WAL-Begleiter für die Wiederherstellung.
            kopie.execute('PRAGMA journal_mode=DELETE')
    ziel.chmod(0o600)


def _commit() -> str | None:
    try:
        ergebnis = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=REPO,
                                  capture_output=True, text=True, check=False)
        if ergebnis.returncode == 0:
            return ergebnis.stdout.strip()
    except OSError:
        pass
    return os.environ.get('FYNESTRA_APP_COMMIT') or None


def relativer_pfad(text: str) -> PurePosixPath:
    if not isinstance(text, str) or not text or '\\' in text or '\0' in text:
        raise ValueError('Ungültiger relativer Archivpfad.')
    pfad = PurePosixPath(text)
    if pfad.is_absolute() or any(t in ('', '.', '..') for t in text.split('/')):
        raise ValueError('Unsicherer Archivpfad: absolute Pfade und .. sind verboten.')
    return pfad


def getrennte_pfade(a: Path, b: Path) -> None:
    a, b = a.resolve(), b.resolve()
    if a == b or a in b.parents or b in a.parents:
        raise ValueError('Datenordner und Prüfort/Arbeitsordner müssen vollständig getrennt sein.')


def _regulaer_oeffnen(pfad: Path):
    fd = os.open(pfad, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise ValueError('Datei ist nicht regulär.')
    return os.fdopen(fd, 'rb')


def erstelle_archiv(data_dir: Path, haupt_datenbank: str, arbeitsordner: Path,
                    app_env: str) -> tuple[Path, dict, str]:
    data_dir, arbeitsordner = Path(data_dir).resolve(), Path(arbeitsordner).resolve()
    getrennte_pfade(data_dir, arbeitsordner)
    haupt = str(relativer_pfad(haupt_datenbank))
    if not data_dir.is_dir():
        raise ValueError('Datenordner fehlt.')
    arbeitsordner.mkdir(mode=0o700, parents=True, exist_ok=True)
    arbeitsordner.chmod(0o700)
    inhalt = arbeitsordner / 'inhalt'
    inhalt.mkdir(mode=0o700)
    manifest = {'format': 'fynestra-datensicherung', 'version': 1, 'erstellt_am': jetzt(),
                'app_commit': _commit(), 'app_env': app_env, 'haupt_datenbank': haupt,
                'schema_version': None, 'ordner': [], 'dateien': [], 'datenbanken': {}, 'uebersprungen': []}
    dateien, datenbanken = [], set()

    def ueberspringen(pfad, grund):
        manifest['uebersprungen'].append({'pfad': pfad, 'grund': grund})

    def lauf_fehler(fehler):
        raise fehler

    for wurzel, ordner, namen in os.walk(data_dir, followlinks=False, onerror=lauf_fehler):
        for name in sorted(ordner + namen):
            if Path(wurzel) == data_dir and reserviert(name):
                if name in ordner:
                    ordner.remove(name)
                continue
            pfad = Path(wurzel) / name
            rel = pfad.relative_to(data_dir).as_posix()
            modus = pfad.lstat().st_mode
            if stat.S_ISLNK(modus):
                ueberspringen(rel, 'Symlink wird nicht verfolgt.')
                if name in ordner:
                    ordner.remove(name)
            elif stat.S_ISREG(modus):
                relativer_pfad(rel)
                with _regulaer_oeffnen(pfad) as datei:
                    if datei.read(16) == SQLITE_MAGIC:
                        datenbanken.add(rel)
                dateien.append((rel, pfad))
            elif stat.S_ISDIR(modus):
                relativer_pfad(rel)
                manifest['ordner'].append(rel)
            else:
                ueberspringen(rel, 'Sonderdatei wird nicht archiviert.')
    if haupt not in datenbanken:
        raise ValueError('Hauptdatenbank fehlt oder ist keine reguläre SQLite-Datenbank.')
    begleiter = {name + endung for name in datenbanken for endung in ('-wal', '-shm', '-journal')}
    for rel, quelle in sorted(dateien):
        if rel in begleiter:
            continue
        ziel = inhalt / 'daten' / rel
        ziel.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        art = 'datei'
        if rel in datenbanken:
            try:
                if quelle.is_symlink():
                    raise ValueError('Datenbank wurde durch Symlink ersetzt.')
                _schnappschuss(quelle, ziel)
                info = datenbank_info(ziel)
                if info['integritaet'] != 'ok':
                    raise ValueError('Integritätsprüfung fehlgeschlagen.')
            except (sqlite3.Error, OSError, ValueError, TimeoutError) as fehler:
                if rel == haupt:
                    raise ValueError('Schnappschuss der Hauptdatenbank fehlgeschlagen.') from fehler
                ueberspringen(rel, f'SQLite-Schnappschuss fehlgeschlagen ({type(fehler).__name__}).')
                continue
            manifest['datenbanken'][rel] = info
            art = 'sqlite-schnappschuss'
        else:
            with _regulaer_oeffnen(quelle) as eingang, ziel.open('xb') as ausgang:
                shutil.copyfileobj(eingang, ausgang, 1024 * 1024)
        ziel.chmod(0o600)
        manifest['dateien'].append({'pfad': rel, 'groesse': ziel.stat().st_size,
                                   'sha256': sha256(ziel), 'art': art})
    manifest['ordner'].sort()
    manifest['schema_version'] = manifest['datenbanken'][haupt]['schema_version']
    manifest_pfad = inhalt / 'MANIFEST.json'
    manifest_pfad.write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2), encoding='utf-8')
    manifest_pfad.chmod(0o600)
    archiv = arbeitsordner / 'daten.tar.gz'
    digest = hashlib.sha256()

    class HashSchreiber:
        def __init__(self, datei):
            self.datei = datei

        def write(self, daten):
            geschrieben = self.datei.write(daten)
            digest.update(daten[:geschrieben])
            return geschrieben

    with archiv.open('xb') as ausgang:
        with tarfile.open(fileobj=HashSchreiber(ausgang), mode='w|gz') as tar:
            for name in ['daten', *['daten/' + n for n in manifest['ordner']]]:
                info = tarfile.TarInfo(name)
                info.type, info.mode = tarfile.DIRTYPE, 0o700
                tar.addfile(info)
            for name in ['MANIFEST.json', *['daten/' + d['pfad'] for d in manifest['dateien']]]:
                pfad = inhalt / name
                info = tarfile.TarInfo(name)
                info.size, info.mode = pfad.stat().st_size, 0o600
                info.uid = info.gid = 0
                info.uname = info.gname = ''
                with pfad.open('rb') as eingang:
                    tar.addfile(info, eingang)
    archiv.chmod(0o600)
    return archiv, manifest, digest.hexdigest()


def entpacken(archiv: Path, ziel: Path) -> None:
    """Prüft auch auf älteren Python-Versionen selbst, bevor etwas entpackt wird."""
    ziel = Path(ziel)
    ziel.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tarfile.open(archiv, 'r:gz') as tar:
        gesehen = set()
        gesamt = 0
        from app.core.config import settings
        maximum = settings.fynestra_backup_unpack_max_mb * 1024 * 1024
        for info in tar:
            if info.size < 0:
                raise ValueError('Archiv enthält eine negative Mitgliedsgröße.')
            gesamt += info.size
            if gesamt > maximum:
                raise ValueError('Entpackte Gesamtgröße überschreitet die erlaubte Grenze.')
            name = info.name.rstrip('/') if info.isdir() else info.name
            rel = relativer_pfad(name)
            if not (name == 'MANIFEST.json' and info.isfile()
                    or rel.parts[0] == 'daten' and (len(rel.parts) > 1 or info.isdir())):
                raise ValueError('Archiv enthält Mitglieder außerhalb von daten/ und MANIFEST.json.')
            if not (info.isfile() or info.isdir()) or info.issparse():
                raise ValueError('Archiv enthält Links, Geräte oder andere unerlaubte Mitglieder.')
            if name in gesehen:
                raise ValueError('Archiv enthält doppelte Pfade.')
            gesehen.add(name)
            pfad = ziel / rel
            if not pfad.resolve().is_relative_to(ziel.resolve()) or pfad.is_symlink():
                raise ValueError('Archivpfad verlässt den Prüfort.')
            if pfad.exists():
                raise ValueError('Archiv würde eine vorhandene Datei überschreiben.')
        if shutil.disk_usage(ziel).free < (gesamt * 11 + 9) // 10:
            raise ValueError('Nicht genügend freier Speicher zum Entpacken (einschließlich 10 Prozent Reserve).')
        # Modus und Eigentümer niemals aus einem fremden Archiv übernehmen.
        for info in tar.getmembers():
            info.mode = 0o700 if info.isdir() else 0o600
            info.uid = info.gid = 0
            info.uname = info.gname = ''
        kwargs = {'filter': 'data'} if 'filter' in inspect.signature(tar.extractall).parameters else {}
        tar.extractall(ziel, **kwargs)
    for wurzel, ordner, _ in os.walk(ziel):
        for name in ordner:
            (Path(wurzel) / name).chmod(0o700)
