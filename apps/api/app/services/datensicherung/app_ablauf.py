"""Private App-Sicherungen und Ersatz beim Start vor dem Öffnen der Datenbank."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import fcntl
import logging
import os
from pathlib import Path
import shutil
import sys
import tempfile

from app.core.config import settings
from . import ablauf, archiv, krypto


EXPORTPRAEFIX = '.fynestra-export-'
_exportmarken = {}


def _exportreste_entfernen(basis=None):
    basis = basis if basis is not None else settings.fynestra_backup_work_dir
    ablauf._verwaiste_entfernen(
        Path(basis) if basis is not None else Path(tempfile.gettempdir()), EXPORTPRAEFIX)


def _bereich(data_dir=None) -> Path:
    daten = Path(data_dir if data_dir is not None else settings.data_dir)
    if daten.is_symlink():
        raise ValueError('Datenordner darf kein Symlink sein.')
    bereich = daten / '.wiederherstellung'
    if bereich.is_symlink():
        raise ValueError('Arbeitsbereich darf kein Symlink sein.')
    return bereich


def _lesen(pfad: Path) -> dict:
    if pfad.is_symlink() or not pfad.is_file():
        raise ablauf.PruefFehler('Erforderlicher Bericht fehlt oder ist unsicher.')
    try:
        wert = json.loads(pfad.read_text(encoding='utf-8'))
        if not isinstance(wert, dict):
            raise ValueError()
        return wert
    except (ValueError, UnicodeError):
        raise ablauf.PruefFehler('Bericht ist ungültig.') from None


def _ort(bereich: Path) -> Path:
    ort = bereich / 'pruefort'
    if ort.is_symlink():
        raise ablauf.PruefFehler('Prüfort darf kein Symlink sein.')
    return ort


def _umgebung(manifest: dict) -> bool:
    return (manifest.get('app_env') == settings.app_env
            and manifest['haupt_datenbank'] == settings.db_path.relative_to(settings.data_dir).as_posix())


def _reservierte_pruefen(manifest: dict) -> None:
    namen = manifest.get('ordner', []) + [d['pfad'] for d in manifest['dateien']]
    if any(archiv.reserviert(n.split('/')[0]) for n in namen):
        raise ablauf.PruefFehler('Archiv enthält reservierte Wiederherstellungspfade.')


def export_aufraeumen(pfad: Path) -> None:
    """Entfernt ausschließlich einen von exportieren erzeugten privaten Ordner."""
    pfad = Path(pfad)
    if pfad.is_symlink() or not pfad.name.startswith('.fynestra-export-'):
        raise ValueError('Kein Exportarbeitsordner.')
    try:
        shutil.rmtree(pfad)
    finally:
        marke = _exportmarken.pop(pfad, None)
        if marke is not None:
            marke.close()


def exportieren(passwort: str, arbeitsordner=None) -> tuple[Path, str]:
    basis = arbeitsordner if arbeitsordner is not None else settings.fynestra_backup_work_dir
    if basis is not None:
        archiv.getrennte_pfade(settings.data_dir, Path(basis))
    _exportreste_entfernen(basis)
    arbeit = Path(tempfile.mkdtemp(prefix=EXPORTPRAEFIX, dir=basis))
    try:
        marke = (arbeit / '.werkzeug').open('xb')
        _exportmarken[arbeit] = marke
        os.fchmod(marke.fileno(), 0o600)
        fcntl.flock(marke, fcntl.LOCK_EX)
        marke.write(b'fynestra-datensicherung-v1\n')
        marke.flush()
        ergebnis = ablauf.sichern(
            settings.data_dir, settings.db_path.relative_to(settings.data_dir).as_posix(),
            settings.app_env, nur_lokal=arbeit, arbeitsordner=basis, passwort=passwort)
        return arbeit / ergebnis['name'], ergebnis['name']
    except BaseException:
        export_aufraeumen(arbeit)
        raise


def upload_vorbereiten() -> Path:
    bereich = _bereich()
    if not bereich.parent.is_dir():
        raise ValueError('Datenordner fehlt; Arbeitsbereich kann nicht angelegt werden.')
    if (bereich / 'VORGEMERKT.json').exists():
        raise ValueError('Wiederherstellung ist vorgemerkt; zuerst verwerfen.')
    verwerfen()
    bereich.mkdir(mode=0o700, parents=False)
    return bereich / 'eingang.fbk'


def einspielen_pruefen(upload_pfad: Path, passwort: str) -> dict:
    _exportreste_entfernen()
    bereich = _bereich()
    if not bereich.parent.is_dir():
        raise ValueError('Datenordner fehlt; Arbeitsbereich kann nicht angelegt werden.')
    if (bereich / 'VORGEMERKT.json').exists():
        raise ValueError('Wiederherstellung ist vorgemerkt; zuerst verwerfen.')
    upload_pfad = Path(upload_pfad)
    if upload_pfad.is_symlink() or not upload_pfad.is_file():
        raise ValueError('Upload fehlt oder ist unsicher.')
    eingang = bereich / 'eingang.fbk'
    if upload_pfad.absolute() != eingang.absolute():
        if bereich.resolve() in upload_pfad.resolve().parents:
            raise ValueError('Upload muss außerhalb des bisherigen Arbeitsbereichs liegen.')
        upload_vorbereiten()
        shutil.move(upload_pfad, eingang)
    else:
        # Der Router hat bereits einen frischen Arbeitsbereich für den Upload angelegt.
        if set(p.name for p in bereich.iterdir()) != {'eingang.fbk'}:
            raise ValueError('Uploadarbeitsbereich ist nicht leer.')
    eingang.chmod(0o600)
    ort = _ort(bereich)
    ort.mkdir(mode=0o700)
    download = ort / '.download'
    download.mkdir(mode=0o700)
    try:
        if krypto.container_art(eingang) != 'passwort':
            raise ValueError('Die App benötigt eine passwortgeschützte Sicherung.')
        bericht = ablauf._datei_pruefen(eingang, ort, download, passwort=passwort,
                                        krypto_fehler_werfen=True)
        if (ort / 'MANIFEST.json').is_file():
            try:
                manifest = ablauf._manifest(ort)
                _reservierte_pruefen(manifest)
                bericht['umgebung_passt'] = _umgebung(manifest)
            except ValueError as fehler:
                bericht['ok'] = False
                bericht['abweichungen'].append(str(fehler))
        bericht.setdefault('umgebung_passt', False)
        # Keine Eingabegeheimnisse in Berichten, auch bei präparierten Archivnamen.
        text = json.dumps(bericht, ensure_ascii=False)
        if passwort:
            text = text.replace(json.dumps(passwort, ensure_ascii=False)[1:-1], '[vertraulich]')
        bericht = json.loads(text)
        (ort / 'PRUEFBERICHT.json').unlink()
        ablauf._json(ort / 'PRUEFBERICHT.json', bericht)
        return bericht
    finally:
        eingang.unlink(missing_ok=True)
        if download.exists():
            shutil.rmtree(download)


def status() -> dict:
    bereich = _bereich()
    ergebnis = {'zustand': 'keiner', 'fruehere_staende': [], 'hinweise': []}

    def bericht_lesen(pfad):
        try:
            return _lesen(pfad)
        except (ValueError, OSError):
            ergebnis['hinweise'].append(f'{pfad.name} ist nicht lesbar oder beschädigt.')
            return None

    ort = _ort(bereich)
    if (ort / 'PRUEFBERICHT.json').exists():
        ergebnis.update(zustand='geprueft', bericht=bericht_lesen(ort / 'PRUEFBERICHT.json'))
    if (bereich / 'VORGEMERKT.json').exists():
        ergebnis['zustand'] = 'vorgemerkt'
    if (bereich / 'FEHLGESCHLAGEN.json').exists():
        fehl = bericht_lesen(bereich / 'FEHLGESCHLAGEN.json')
        ergebnis.update(zustand='fehlgeschlagen', fehler=fehl.get('grund') if fehl else None)
    for pfad in sorted(Path(settings.data_dir).glob('.vor-wiederherstellung-*'), reverse=True):
        if pfad.is_dir() and not pfad.is_symlink():
            meta = pfad / 'WIEDERHERSTELLUNG.json'
            inhalt = bericht_lesen(meta) if meta.exists() else None
            zeitpunkt = inhalt.get('zeitpunkt') if inhalt else None
            ergebnis['fruehere_staende'].append({'name': pfad.name, 'zeitpunkt': zeitpunkt})
    return ergebnis


def vormerken(andere_umgebung_erlauben=False, neueres_schema_erlauben=False) -> dict:
    bereich = _bereich()
    ort = _ort(bereich)
    bericht = _lesen(ort / 'PRUEFBERICHT.json')
    if bericht.get('ok') is not True:
        raise ablauf.PruefFehler('Ein erfolgreicher Prüfbericht ist erforderlich.')
    manifest = ablauf._manifest(ort)
    _reservierte_pruefen(manifest)
    digest = archiv.sha256(ort / 'MANIFEST.json')
    if digest != bericht.get('manifest_sha256'):
        raise ablauf.PruefFehler('Manifest wurde nach der Prüfung verändert.')
    if not andere_umgebung_erlauben and not _umgebung(manifest):
        raise ValueError('Umgebung oder Hauptdatenbank weicht ab; ausdrückliche Erlaubnis erforderlich.')
    code_version = max((archiv.migrationsnummer(p.name) for p in archiv.MIGRATIONEN.glob('*.sql')), default=-1)
    if not neueres_schema_erlauben and archiv.migrationsnummer(manifest['schema_version']) > code_version:
        raise ValueError('Schema-Version ist höher als die höchste Migration im Code; ausdrückliche Erlaubnis erforderlich.')
    ablauf._json(bereich / 'VORGEMERKT.json', {
        'zeitpunkt': archiv.jetzt(), 'manifest_sha256': digest,
        'andere_umgebung_erlauben': andere_umgebung_erlauben})
    return {'zustand': 'vorgemerkt', 'hinweis': 'Der Ersatz erfolgt beim nächsten Start der App.'}


def verwerfen() -> None:
    bereich = _bereich()
    if bereich.exists():
        shutil.rmtree(bereich)


def vorgemerkte_ausfuehren(data_dir: Path) -> dict | None:
    """Vollständig prüfen, innerhalb des Volumes ersetzen und bei Fehlern zurückrollen."""
    daten = Path(data_dir)
    bereich = daten / '.wiederherstellung'
    marker = bereich / 'VORGEMERKT.json'
    try:
        if not marker.exists() and not marker.is_symlink():
            return None
    except OSError:
        logging.getLogger(__name__).warning('Vormerkung der Wiederherstellung ist nicht lesbar; Start ohne Ersatz.')
        return None
    verschoben = []
    alt = None
    alt_angelegt = False
    vormerkung = {}
    try:
        bereich = _bereich(daten)
        ort = _ort(bereich)
        vormerkung = _lesen(marker)
        manifest = ablauf._manifest(ort)
        _reservierte_pruefen(manifest)
        if archiv.sha256(ort / 'MANIFEST.json') != vormerkung.get('manifest_sha256'):
            raise ablauf.PruefFehler('Manifest wurde nach der Vormerkung verändert.')
        if not _umgebung(manifest) and vormerkung.get('andere_umgebung_erlauben') is not True:
            raise ablauf.PruefFehler('Umgebung oder Hauptdatenbank weicht ab; Erlaubnis fehlt.')
        if ablauf.vergleiche(ort, manifest):
            raise ablauf.PruefFehler('Erneute vollständige Prüfung fehlgeschlagen.')
        alt = daten / datetime.now(timezone.utc).strftime('.vor-wiederherstellung-%Y%m%d-%H%M%S')
        alt.mkdir(mode=0o700)
        alt_angelegt = True
        for quelle in sorted(daten.iterdir()):
            if not archiv.reserviert(quelle.name):
                ziel = alt / quelle.name
                os.rename(quelle, ziel)
                verschoben.append((quelle, ziel))
        for quelle in sorted((ort / 'daten').iterdir()):
            ziel = daten / quelle.name
            os.rename(quelle, ziel)
            verschoben.append((quelle, ziel))
        ergebnis = {'zeitpunkt': archiv.jetzt(), **ablauf._kennzahlen(manifest), 'ergebnis': 'ok'}
        ablauf._json(alt / 'WIEDERHERSTELLUNG.json', ergebnis)
        shutil.rmtree(bereich)
    except BaseException as fehler:
        rueckrollfehler = False
        for quelle, ziel in reversed(verschoben):
            try:
                quelle.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                os.rename(ziel, quelle)
            except BaseException:
                rueckrollfehler = True
        # Nur den selbst angelegten Altordner entfernen, wenn er wieder leer ist.
        if alt_angelegt and not rueckrollfehler:
            try:
                (alt / 'WIEDERHERSTELLUNG.json').unlink(missing_ok=True)
                alt.rmdir()
            except OSError:
                pass
        ursache = str(fehler) if isinstance(fehler, ablauf.PruefFehler) else type(fehler).__name__
        grund = ('Wiederherstellung fehlgeschlagen: ' + ursache + ' '
                 + (f'Rückrollen unvollständig; App-Start abgebrochen. Altordner prüfen: {alt}.' if rueckrollfehler
                    else 'Bisherige Daten bleiben erhalten.'))
        try:
            bereich = _bereich(daten)
            bereich.mkdir(mode=0o700, parents=False, exist_ok=True)
            fehl = bereich / 'FEHLGESCHLAGEN.json'
            zwischen = bereich / '.fehler.tmp'
            zwischen.unlink(missing_ok=True)
            ablauf._json(zwischen, {**vormerkung, 'grund': grund})
            os.replace(zwischen, marker)
            os.rename(marker, fehl)
        except BaseException:
            logging.getLogger(__name__).error('Fehlerstatus der Wiederherstellung konnte nicht gespeichert werden.')
        logging.getLogger(__name__).error('%s', grund)
        print(grund, file=sys.stderr)
        if rueckrollfehler:
            raise RuntimeError(grund) from None
        if isinstance(fehler, (KeyboardInterrupt, SystemExit)):
            raise
        return {'ok': False, 'fehler': grund}
    print(f"Wiederherstellung erfolgreich: {ergebnis['anzahl_dateien']} Dateien, "
          f"{ergebnis['zeilen_hauptdatenbank']} Datenbankzeilen.", file=sys.stderr)
    return {'ok': True, **ergebnis}
