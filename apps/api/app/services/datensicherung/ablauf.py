"""Sichern, getrennt prüfen und ausschließlich bestätigt live ersetzen."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import fcntl
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import tarfile
import tempfile
import stat
import sys
import time

from app.core.config import settings

from . import archiv, krypto
from .aufbewahrung import zeitpunkt, zu_loeschen, umgebung as namensumgebung
from .entfernt import EntferntesZiel, ziel_ordner
from .schluessel import SchluesselAblage


class PruefFehler(ValueError):
    """Datenprüfung fehlgeschlagen (CLI-Exit 1)."""


def _schluessel(ablage: SchluesselAblage) -> bytes:
    if ablage is None:
        raise ValueError('Für Version 1 ist eine Schlüsselablage erforderlich.')
    wert = ablage.laden()
    if wert is None:
        raise ValueError('Kein Schlüssel vorhanden; zuerst schluessel-anlegen ausführen.')
    return wert


def _json(pfad: Path, inhalt: dict) -> None:
    with pfad.open('x', encoding='utf-8') as datei:
        json.dump(inhalt, datei, ensure_ascii=False, sort_keys=True, indent=2)
    pfad.chmod(0o600)


def _kennzahlen(manifest: dict) -> dict:
    haupt = manifest['datenbanken'].get(manifest['haupt_datenbank'], {})
    return {'anzahl_dateien': len(manifest['dateien']), 'schema_version': manifest['schema_version'],
            'zeilen_hauptdatenbank': sum(haupt.get('tabellen', {}).values()),
            'anzahl_tabellen': len(haupt.get('tabellen', {}))}


def liste(entfernt: EntferntesZiel, ziel: str | None) -> dict[str, int]:
    dateien = entfernt.liste(ziel_ordner(ziel))
    namen = sorted((n for n in dateien if zeitpunkt(n)), key=lambda n: (zeitpunkt(n), n))
    return {n: dateien[n] for n in namen}


def aufraeumen(entfernt: EntferntesZiel, ziel: str | None, taeglich=30, monatlich=12,
               ausfuehren=False, umgebung: str | None = None) -> dict:
    ziel = ziel_ordner(ziel)
    namen = entfernt.liste(ziel)
    umgebung = umgebung if umgebung is not None else settings.app_env
    if umgebung not in ('live', 'demo', 'dev'):
        raise ValueError('Ungültige Umgebung für die Aufbewahrung.')
    loeschen = zu_loeschen([n for n in namen if namensumgebung(n) == umgebung], taeglich, monatlich)
    grenze = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)
    reste = [n for n in sorted(namen) if n.endswith('.teil')
             and zeitpunkt(n[:-5]) is not None and zeitpunkt(n[:-5]) < grenze]
    if ausfuehren:
        for name in loeschen:
            entfernt.loeschen(ziel + '/' + name)
    return {'zu_loeschen': loeschen, 'ausgefuehrt': ausfuehren, 'alte_teilreste': reste}


ARBEITSPRAEFIX = '.fynestra-datensicherung-'


def _verwaiste_entfernen(basis: Path, praefix=ARBEITSPRAEFIX) -> None:
    for pfad in basis.glob(praefix + '*'):
        try:
            info = pfad.lstat()
            if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o700 or time.time() - info.st_mtime <= 3600):
                continue
            fd = os.open(pfad / '.werkzeug', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as marke:
                info = os.fstat(marke.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or marke.read(64) != b'fynestra-datensicherung-v1\n'):
                    continue
                try:
                    fcntl.flock(marke, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                print('Verwaister FYNESTRA-Arbeitsordner wird entfernt: ' + pfad.name, file=sys.stderr)
                shutil.rmtree(pfad)
        except OSError:
            print("Warnung: Verwaister Arbeitsordner konnte nicht bereinigt werden: "
                  + pfad.name, file=sys.stderr)


@contextmanager
def _arbeitsordner(basis: Path | None):
    basis = Path(basis) if basis is not None else Path(tempfile.gettempdir())
    _verwaiste_entfernen(basis)
    with tempfile.TemporaryDirectory(prefix=ARBEITSPRAEFIX, dir=basis) as tmp:
        with (Path(tmp) / '.werkzeug').open('xb') as marke:
            os.fchmod(marke.fileno(), 0o600)
            fcntl.flock(marke, fcntl.LOCK_EX)
            marke.write(b'fynestra-datensicherung-v1\n')
            marke.flush()
            yield Path(tmp)


def schluessel_nach_ziel(ablage: SchluesselAblage, entfernt: EntferntesZiel,
                         ziel: str | None, arbeitsbasis: Path | None = None) -> dict:
    ziel = ziel_ordner(ziel)
    schluessel = _schluessel(ablage)
    abdruck = krypto.fingerabdruck(schluessel)
    name = f'fynestra-datensicherung-schluessel_{abdruck}.txt'
    pfad = ziel + '/schluessel/' + name
    if entfernt.existiert(pfad):
        return {'name': name, 'bereits_vorhanden': True, 'fingerabdruck': abdruck}
    with _arbeitsordner(arbeitsbasis) as tmp:
        datei = Path(tmp) / name
        with datei.open('xb') as ausgang:
            datei.chmod(0o600)
            ausgang.write(b'FYNESTRA-Datensicherungsschluessel v1\n'
                          + base64.urlsafe_b64encode(schluessel) + b'\n')
        entfernt.hochladen(datei, pfad)
    return {'name': name, 'bereits_vorhanden': False, 'fingerabdruck': abdruck}


def sichern(data_dir: Path, haupt_datenbank: str, app_env: str, ablage: SchluesselAblage | None = None,
            entfernt: EntferntesZiel | None = None, ziel: str | None = None,
            nur_lokal: Path | None = None, ohne_aufraeumen=False, taeglich=30, monatlich=12,
            arbeitsordner: Path | None = None, passwort: str | None = None) -> dict:
    data_dir = Path(data_dir).resolve()
    if nur_lokal is None:
        ziel = ziel_ordner(ziel)
        if entfernt is None:
            raise ValueError('Entferntes Ziel ist nicht eingerichtet.')
    else:
        nur_lokal = Path(nur_lokal).resolve()
        archiv.getrennte_pfade(data_dir, nur_lokal)
    zu_loeschen([], taeglich, monatlich)
    schluessel = _schluessel(ablage) if passwort is None else None
    if app_env not in ('live', 'demo', 'dev'):
        raise ValueError('Ungültige Umgebung für die Sicherung.')
    name = datetime.now(timezone.utc).strftime(f'fynestra-sicherung_{app_env}_%Y-%m-%d_%H%M%S.fbk')
    aufraeumen_fehler = None
    if nur_lokal is None and (entfernt.existiert(ziel + '/' + name)
                              or entfernt.existiert(ziel + '/' + name + '.teil')):
        raise ValueError('Sicherung dieses Zeitpunkts existiert bereits; später erneut versuchen.')
    with _arbeitsordner(arbeitsordner) as arbeit:
        tar, manifest, digest = archiv.erstelle_archiv(data_dir, haupt_datenbank, arbeit, app_env)
        container = arbeit / (name + '.teil')
        with tar.open('rb') as quelle, container.open('xb') as ausgang:
            container.chmod(0o600)
            krypto.verschluesseln(quelle, ausgang, schluessel, passwort=passwort)

        class HashZiel:
            def __init__(self):
                import hashlib
                self.hash = hashlib.sha256()

            def write(self, daten):
                self.hash.update(daten)
                return len(daten)

        probe = HashZiel()
        with container.open('rb') as quelle:
            krypto.entschluesseln(quelle, probe, schluessel, passwort=passwort)
        if probe.hash.hexdigest() != digest:
            raise PruefFehler('Probe-Entschlüsselung stimmt nicht mit dem Archiv überein.')
        groesse = container.stat().st_size
        if nur_lokal is not None:
            nur_lokal.mkdir(mode=0o700, parents=True, exist_ok=True)
            endpfad = nur_lokal / name
            if endpfad.exists() or endpfad.is_symlink():
                raise ValueError('Lokale Sicherung existiert bereits.')
            teil = nur_lokal / (name + '.teil')
            ausgang = teil.open('xb')
            try:
                with ausgang:
                    os.fchmod(ausgang.fileno(), 0o600)
                    with container.open('rb') as quelle:
                        shutil.copyfileobj(quelle, ausgang, 1024 * 1024)
                    ausgang.flush()
                    os.fsync(ausgang.fileno())
                os.replace(teil, endpfad)
            finally:
                teil.unlink(missing_ok=True)
        else:
            entfernt.hochladen(container, ziel + '/' + name + '.teil')
            if entfernt.liste(ziel).get(name + '.teil') != groesse:
                raise PruefFehler('Uploadgröße stimmt nicht; .teil-Datei bleibt zur Kontrolle erhalten.')
            entfernt.verschieben(ziel + '/' + name + '.teil', ziel + '/' + name)
            if not ohne_aufraeumen:
                try:
                    aufraeumen(entfernt, ziel, taeglich, monatlich, ausfuehren=True, umgebung=app_env)
                except Exception:
                    aufraeumen_fehler = 'Aufräumen fehlgeschlagen; Sicherung wurde erfolgreich hochgeladen.'
    return {'name': name, 'groesse': groesse, **_kennzahlen(manifest),
            'fingerabdruck': krypto.fingerabdruck(schluessel) if schluessel is not None else None,
            'uebersprungen': manifest['uebersprungen'],
            **({'aufraeumen_fehler': aufraeumen_fehler} if aufraeumen_fehler else {})}


def _pruefort(pruefort: Path, data_dir: Path, leer=False) -> Path:
    pruefort = Path(pruefort)
    if pruefort.is_symlink():
        raise ValueError('Prüfort darf kein Symlink sein.')
    archiv.getrennte_pfade(pruefort, Path(data_dir))
    pruefort = pruefort.resolve()
    if leer and pruefort.exists() and (not pruefort.is_dir() or any(pruefort.iterdir())):
        raise ValueError('Prüfort muss fehlen oder vollständig leer sein.')
    return pruefort


def _manifest(pruefort: Path) -> dict:
    pfad = pruefort / 'MANIFEST.json'
    if pfad.is_symlink() or not pfad.is_file():
        raise PruefFehler('MANIFEST.json fehlt oder ist keine reguläre Datei.')
    try:
        manifest = json.loads(pfad.read_text(encoding='utf-8'))
        if manifest['format'] != 'fynestra-datensicherung' or manifest['version'] != 1:
            raise ValueError()
        if not isinstance(manifest['dateien'], list) or not isinstance(manifest['datenbanken'], dict):
            raise ValueError()
        if 'ordner' in manifest:
            if not isinstance(manifest['ordner'], list):
                raise ValueError()
            ordner = [str(archiv.relativer_pfad(n)) for n in manifest['ordner']]
            if len(set(ordner)) != len(ordner):
                raise ValueError()
        haupt = str(archiv.relativer_pfad(manifest['haupt_datenbank']))
        namen = set()
        sqlite_namen = set()
        for datei in manifest['dateien']:
            name = str(archiv.relativer_pfad(datei['pfad']))
            if name in namen or datei['art'] not in ('datei', 'sqlite-schnappschuss'):
                raise ValueError()
            if not isinstance(datei['groesse'], int) or datei['groesse'] < 0:
                raise ValueError()
            if not isinstance(datei['sha256'], str) or len(bytes.fromhex(datei['sha256'])) != 32:
                raise ValueError()
            namen.add(name)
            if datei['art'] == 'sqlite-schnappschuss':
                sqlite_namen.add(name)
        if haupt not in sqlite_namen or set(manifest['datenbanken']) != sqlite_namen:
            raise ValueError()
        if manifest['schema_version'] != manifest['datenbanken'][haupt]['schema_version']:
            raise ValueError()
        for info in manifest['datenbanken'].values():
            if info['integritaet'] != 'ok' or not isinstance(info['tabellen'], dict):
                raise ValueError()
            if info['schema_version'] is not None and not isinstance(info['schema_version'], str):
                raise ValueError()
            if any(not isinstance(n, str) or type(z) is not int or z < 0
                   for n, z in info['tabellen'].items()):
                raise ValueError()
        return manifest
    except (ValueError, KeyError, TypeError, UnicodeError):
        raise PruefFehler('Manifest ist ungültig oder unvollständig.') from None


def vergleiche(pruefort: Path, manifest: dict) -> list[str]:
    daten = pruefort / 'daten'
    fehler, vorhanden, vorhandene_ordner = [], set(), set()
    if not daten.is_dir() or daten.is_symlink():
        return ['Datenordner fehlt oder ist ein Symlink.']
    def lauf_fehler(fehler):
        raise fehler

    for wurzel, ordner, namen in os.walk(daten, followlinks=False, onerror=lauf_fehler):
        for name in ordner + namen:
            pfad = Path(wurzel) / name
            rel = pfad.relative_to(daten).as_posix()
            if pfad.is_symlink():
                fehler.append(f'Unerlaubter Symlink: {rel}')
            elif pfad.is_file():
                vorhanden.add(rel)
            elif pfad.is_dir():
                vorhandene_ordner.add(rel)
            else:
                fehler.append(f'Unerlaubte Sonderdatei: {rel}')
    if 'ordner' in manifest:
        erwartete_ordner = set(manifest['ordner'])
        fehler.extend('Ordner fehlt: ' + n for n in sorted(erwartete_ordner - vorhandene_ordner))
        fehler.extend('Zusätzlicher Ordner: ' + n for n in sorted(vorhandene_ordner - erwartete_ordner))
    erwartet = {d['pfad'] for d in manifest['dateien']}
    for name in sorted(vorhanden - erwartet):
        fehler.append(f'Zusätzliche Datei: {name}')
    for datei in manifest['dateien']:
        name = datei['pfad']
        pfad = daten / name
        if name not in vorhanden or not pfad.resolve().is_relative_to(daten.resolve()):
            fehler.append(f'Datei fehlt oder unsicherer Pfad: {name}')
        elif pfad.stat().st_size != datei['groesse'] or archiv.sha256(pfad) != datei['sha256']:
            fehler.append(f'Größe oder SHA-256 abweichend: {name}')
    # Beschädigte Daten nicht als SQLite öffnen; erst vollständige Dateiprüfung.
    if not fehler:
        for name, erwartet_info in manifest['datenbanken'].items():
            try:
                info = archiv.datenbank_info(daten / name)
                if info['integritaet'] != 'ok' or info != erwartet_info:
                    fehler.append(f'Datenbankprüfung abweichend: {name}')
            except (sqlite3.Error, OSError):
                fehler.append(f'Datenbank nicht prüfbar: {name}')
    return fehler


def pruefen(data_dir: Path, pruefort: Path, ablage: SchluesselAblage | None = None,
            datei: Path | None = None, stand: str | None = None,
            entfernt: EntferntesZiel | None = None, ziel: str | None = None,
            app_env: str | None = None, passwort=None, passwort_lesen=None) -> dict:
    app_env = app_env if app_env is not None else settings.app_env
    pruefort = _pruefort(pruefort, data_dir, leer=True)
    if (datei is None) == (stand is None):
        raise ValueError('Genau eines von --datei und --stand angeben.')
    if datei is None:
        ziel = ziel_ordner(ziel)
        if entfernt is None:
            raise ValueError('Entferntes Ziel ist nicht eingerichtet.')
        staende = liste(entfernt, ziel)
        if stand == 'neueste':
            stand = next((n for n in reversed(staende) if namensumgebung(n) == app_env), None)
        if stand not in staende:
            raise ValueError('Gewünschte Sicherung ist nicht vorhanden.')
    elif not Path(datei).is_file():
        raise ValueError('Lokale Sicherungsdatei fehlt.')
    pruefort.mkdir(mode=0o700, parents=True, exist_ok=True)
    pruefort.chmod(0o700)
    download = pruefort / '.download'
    download.mkdir(mode=0o700)
    try:
        quelle = Path(datei) if datei is not None else entfernt.herunterladen(ziel + '/' + stand, download)
        if krypto.container_art(quelle) == 'passwort' and passwort is None and passwort_lesen:
            passwort = passwort_lesen()
        return _datei_pruefen(quelle, pruefort, download, ablage, passwort)
    finally:
        if download.exists():
            shutil.rmtree(download)


def _datei_pruefen(quelle: Path, pruefort: Path, download: Path, ablage=None,
                    passwort=None, krypto_fehler_werfen=False) -> dict:
    """Gemeinsamer Prüfkern; Aufrufer schützen und erstellen den Prüfort."""
    bericht = {'ok': False, 'abweichungen': [], 'hinweise': [], 'geprueft_am': archiv.jetzt()}
    try:
        schluessel = _schluessel(ablage) if krypto.container_art(quelle) == 'schluessel' else None
        if schluessel is not None:
            passwort = None
        tar = download / 'klartext.tar.gz'
        with quelle.open('rb') as eingang, tar.open('xb') as ausgang:
            tar.chmod(0o600)
            krypto.entschluesseln(eingang, ausgang, schluessel, passwort=passwort)
        archiv.entpacken(tar, pruefort)
        extras = {p.name for p in pruefort.iterdir()} - {'daten', 'MANIFEST.json', '.download'}
        if extras:
            raise PruefFehler('Archiv enthält zusätzliche Dateien außerhalb von daten/.')
        manifest = _manifest(pruefort)
        bericht['abweichungen'] = vergleiche(pruefort, manifest)
        bericht.update(_kennzahlen(manifest))
        haupt = manifest['datenbanken'][manifest['haupt_datenbank']]
        bericht.update({k: manifest.get(k) for k in ('erstellt_am', 'app_env', 'app_commit')})
        bericht.update(anzahl_tabellen=len(haupt['tabellen']), tabellen=haupt['tabellen'])
        bericht['manifest_sha256'] = archiv.sha256(pruefort / 'MANIFEST.json')
        code_version = max((archiv.migrationsnummer(p.name) for p in archiv.MIGRATIONEN.glob('*.sql')), default=-1)
        if archiv.migrationsnummer(manifest['schema_version']) > code_version:
            bericht['hinweise'].append('Schema-Version ist höher als die höchste Migration im Code.')
        bericht['ok'] = not bericht['abweichungen']
    except krypto.EntschluesselungsFehler as fehler:
        if krypto_fehler_werfen:
            raise
        bericht['abweichungen'].append(str(fehler))
    except (ValueError, OSError, sqlite3.Error, tarfile.TarError, EOFError) as fehler:
        bericht['abweichungen'].append(str(fehler))
    finally:
        shutil.rmtree(download)
    _json(pruefort / 'PRUEFBERICHT.json', bericht)
    return bericht


def _prozesse_pruefen(data_dir: Path) -> None:
    lsof = shutil.which('lsof')
    if not lsof:
        raise ValueError('Warnung: lsof fehlt; Abbruch ohne --ohne-prozesspruefung.')
    ergebnis = subprocess.run([lsof, '+D', str(data_dir), '-F', 'p'],
                              check=False, capture_output=True, text=True)
    if ergebnis.stderr.strip() or ergebnis.returncode not in (0, 1):
        raise ValueError('Prozessprüfung ist unvollständig; Live-Ersatz verweigert.')
    prozesse = {int(z[1:]) for z in ergebnis.stdout.splitlines() if z.startswith('p') and z[1:].isdigit()}
    if prozesse - {os.getpid()}:
        raise ValueError('Ein anderer Prozess hält Dateien im Datenordner offen; App stoppen.')
    if ergebnis.returncode == 0 and not prozesse:
        raise ValueError('Prozessprüfung lieferte kein auswertbares Ergebnis.')


def live_ersetzen(data_dir: Path, pruefort: Path, bestaetigen=False,
                 ohne_prozesspruefung=False, app_env: str | None = None,
                 haupt_datenbank: str | None = None, andere_umgebung_erlauben=False) -> dict:
    app_env = app_env if app_env is not None else settings.app_env
    if haupt_datenbank is None:
        rel = settings.db_path.relative_to(settings.data_dir).relative_to(settings.app_env)
        haupt_datenbank = (Path(app_env) / rel).as_posix()
    data_dir = Path(data_dir)
    if data_dir.is_symlink():
        raise ValueError('Datenordner darf kein Symlink sein.')
    data_dir = data_dir.resolve()
    pruefort = _pruefort(pruefort, data_dir)
    alt = data_dir.with_name(data_dir.name + datetime.now(timezone.utc).strftime('.vor-wiederherstellung-%Y%m%d-%H%M%S'))
    plan = {'bestaetigt': bestaetigen, 'alte_daten': str(alt), 'neue_daten': str(data_dir)}
    if not bestaetigen:
        try:
            manifest = _manifest(pruefort)
        except (PruefFehler, OSError):
            plan['umgebung_passt'] = None
        else:
            plan['umgebung_passt'] = (manifest.get('app_env') == app_env
                                      and manifest['haupt_datenbank'] == haupt_datenbank)
        return plan
    if not data_dir.is_dir() or alt.exists() or alt.is_symlink():
        raise ValueError('Datenordner fehlt oder Ablage für alte Daten existiert bereits.')
    if os.path.ismount(data_dir):
        raise ValueError('Datenordner ist ein Einhängepunkt; Live-Ersatz per Umbenennen ist nicht möglich.')
    if not os.access(data_dir.parent, os.W_OK | os.X_OK):
        raise ValueError('Elternordner des Datenordners ist nicht beschreibbar; Live-Ersatz benötigt Schreibrechte.')
    bericht_pfad = pruefort / 'PRUEFBERICHT.json'
    if bericht_pfad.is_symlink() or not bericht_pfad.is_file():
        raise PruefFehler('Prüfbericht fehlt oder ist unsicher.')
    try:
        bericht = json.loads(bericht_pfad.read_text(encoding='utf-8'))
        if bericht.get('ok') is not True:
            raise PruefFehler('Prüfbericht ist nicht erfolgreich.')
        manifest = _manifest(pruefort)
        if archiv.sha256(pruefort / 'MANIFEST.json') != bericht.get('manifest_sha256'):
            raise PruefFehler('Manifest wurde nach der Prüfung verändert.')
    except (ValueError, AttributeError) as fehler:
        raise PruefFehler('Gültiger erfolgreicher Prüfbericht erforderlich.') from fehler
    if not andere_umgebung_erlauben and (manifest.get('app_env') != app_env
            or manifest['haupt_datenbank'] != haupt_datenbank):
        raise ValueError('Umgebung oder Hauptdatenbank weicht ab; --andere-umgebung-erlauben erforderlich.')
    fehler = vergleiche(pruefort, manifest)
    if fehler:
        raise PruefFehler('Erneute Prüfung fehlgeschlagen: ' + '; '.join(fehler))
    # Erst vollständig kopieren und nochmals prüfen. Ein Kopierfehler lässt Live-Daten unberührt.
    with tempfile.TemporaryDirectory(prefix='.wiederherstellung-', dir=data_dir.parent) as tmp:
        bereit = Path(tmp)
        shutil.copytree(pruefort / 'daten', bereit / 'daten', symlinks=True)
        for wurzel, ordner, dateien in os.walk(bereit / 'daten'):
            Path(wurzel).chmod(0o700)
            for name in dateien:
                (Path(wurzel) / name).chmod(0o600)
        if vergleiche(bereit, manifest):
            raise PruefFehler('Bereitgestellte Daten stimmen nicht mit dem Manifest überein.')
        if not ohne_prozesspruefung:
            _prozesse_pruefen(data_dir)
        alte_maske = None
        if hasattr(signal, 'pthread_sigmask'):
            alte_maske = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM, signal.SIGHUP})
        try:
            os.rename(data_dir, alt)
            try:
                os.rename(bereit / 'daten', data_dir)
            except BaseException:
                os.rename(alt, data_dir)
                raise
        finally:
            if alte_maske is not None:
                signal.pthread_sigmask(signal.SIG_SETMASK, alte_maske)
    return plan
