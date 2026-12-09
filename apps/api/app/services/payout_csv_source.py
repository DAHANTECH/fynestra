"""Slice 4 Steuerpaket-Roadmap: Stripe-/PayPal-Monats-Rohdaten-CSV aus einem lokal gepflegten
Ordner lesen (außerhalb der App gepflegt, Owner exportiert monatlich manuell aus Stripe/PayPal).

Kein Picker/Listing wie fyrst_source/breakeven_source - die Dateinamen sind deterministisch
(``<kanal>_<jahr>-<monat>.csv``), ein direktes Auflösen genügt. Ordner ist per Env-Var
FYNESTRA_PAYOUT_CSV_DIR überschreibbar (Fallback-Muster wie ``_DATEV_ARBEITSLISTE_DIR`` in
documents.py), Ohne Konfiguration bleibt die Quelle deaktiviert. Reines Lesen: die DB
(bank_transaction) bleibt die Kontoauszug-Verarbeitungswahrheit, diese CSVs werden nur roh
(byte-identisch) ins Steuerpaket eingebettet.

Statusvertrag (Codex-Review-Fix, EINE Invariante auf allen Ebenen - Reader/Bundle-Manifest/
Readiness): jeder Dateisystem-Zugriff liefert genau einen von drei Zuständen:
  - 'gefunden'      Datei gelesen, Bytes vorhanden.
  - 'fehlt'         Datei existiert wirklich nicht in einem intakten, lesbaren Ordner.
  - 'nicht_pruefbar' alles andere - Symlink, Permission, I/O-Fehler, kaputter/fehlender Mount,
                     Scan-Fehler. IMMER mit Grund.
Ein Fehler wird NIE als normales Fehlen oder als 'bereit' maskiert. Die Funktionen werfen nie,
damit ein Bundle-Build nie mit 500 endet.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional

from app.services.safe_local_read import SafeLocalReadNotRegular, regular_reader

Kanal = Literal['stripe', 'paypal']
PayoutCsvStatus = Literal['gefunden', 'fehlt', 'nicht_pruefbar']

from app.core.config import settings

PAYOUT_CSV_DIR = settings.fynestra_payout_csv_dir

# O_NOFOLLOW härtet gegen Symlink-TOCTOU (Datei UND Verzeichnis), O_NONBLOCK gegen FIFO/Device-
# Blockade des async-Workers, O_DIRECTORY erzwingt beim Verzeichnis-Pin ein echtes Verzeichnis.
_OPEN_FILE_FLAGS = os.O_RDONLY | os.O_NONBLOCK | getattr(os, 'O_NOFOLLOW', 0)
_OPEN_DIR_FLAGS = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)


@dataclass(frozen=True)
class PayoutCsvResult:
    kanal: Kanal
    jahr: int
    monat: int
    filename: str
    data: Optional[bytes]
    status: PayoutCsvStatus
    reason: str = ''


def _filename(kanal: Kanal, jahr: int, monat: int) -> str:
    return f'{kanal}_{jahr}-{monat:02d}.csv'


def resolve_csv(kanal: Kanal, jahr: int, monat: int, *, base: Optional[Path] = None) -> PayoutCsvResult:
    """Löst die deterministisch benannte Monats-CSV eines Kanals auf. Wirft NIE.

    Das Wurzelverzeichnis wird EINMAL per Datei-Deskriptor gepinnt (O_DIRECTORY|O_NOFOLLOW);
    die Zieldatei wird relativ dazu (dir_fd, openat-Äquivalent) aufgelöst. Das schließt das
    TOCTOU-Fenster zwischen Verzeichnis-Check und Datei-Open - ein danach ausgetauschter Pfad
    oder ein Eltern-Symlink kann den bereits gepinnten Deskriptor nicht mehr umleiten.
    """
    root = base if base is not None else PAYOUT_CSV_DIR
    filename = _filename(kanal, jahr, monat)

    def _result(status: PayoutCsvStatus, reason: str = '', data: Optional[bytes] = None) -> PayoutCsvResult:
        return PayoutCsvResult(kanal, jahr, monat, filename, data, status, reason)

    if root is None:
        return _result('nicht_pruefbar', 'FYNESTRA_PAYOUT_CSV_DIR ist nicht konfiguriert')
    try:
        dir_fd = os.open(str(root), _OPEN_DIR_FLAGS)
    except FileNotFoundError:
        return _result('nicht_pruefbar', f'Rohdaten-Ordner nicht gefunden (Drive-Mount aktiv?): {root}')
    except OSError as exc:
        # NotADirectoryError (Pfad ist kein Ordner), ELOOP (Ordner ist/liegt hinter einem
        # Symlink), EACCES (Permission) - alles außer echtem Fehlen ist 'nicht_pruefbar'.
        return _result('nicht_pruefbar', f'Rohdaten-Ordner nicht öffenbar: {exc}')

    try:
        try:
            fd = os.open(filename, _OPEN_FILE_FLAGS, dir_fd=dir_fd)
        except FileNotFoundError:
            return _result('fehlt', f'{filename} nicht im Rohdaten-Ordner gefunden')
        except OSError as exc:
            # ELOOP (Datei ist ein Symlink), EACCES, ... - kein sauberes 'fehlt'.
            return _result('nicht_pruefbar', f'{filename} nicht prüfbar (evtl. Symlink/Permission): {exc}')

        try:
            fh, _st = regular_reader(fd)
        except SafeLocalReadNotRegular:
            return _result('nicht_pruefbar', f'{filename} ist kein reguläres File (evtl. Symlink)')
        except OSError as exc:
            return _result('nicht_pruefbar', f'{filename} nicht prüfbar (Lesefehler): {exc}')

        try:
            with fh:
                data = fh.read()
        except OSError as exc:
            # z.B. Cloud-Sync-I/O-Fehler NACH erfolgreichem Open (Datei laut Verzeichnis da,
            # Inhalt aber (noch) nicht lokal verfügbar) - kein 500, sondern klarer Zustand.
            return _result('nicht_pruefbar', f'{filename} nicht prüfbar (I/O-Fehler beim Lesen, evtl. Cloud-Sync): {exc}')
    finally:
        os.close(dir_fd)

    return _result('gefunden', data=data)


@dataclass(frozen=True)
class PayoutCsvScan:
    ok: bool
    periods: tuple[str, ...]
    reason: str = ''


def scan_periods(kanal: Kanal, *, base: Optional[Path] = None) -> PayoutCsvScan:
    """Scannt den Rohdaten-Ordner nach allen 'JAHR-MONAT'-Perioden eines Kanals (alle Jahre,
    sortiert). ``ok=False`` heißt 'nicht prüfbar' (Mount fehlt/kaputt, Scan-Fehler) und wird
    NIE als 'leer=bereit' maskiert - das ist die EINE Wahrheit, aus der sowohl die Coverage-
    Kurzfassung als auch das Monatsraster und der Mount-Status der Readiness abgeleitet werden
    (keine zweite, separate is_dir()-Prüfung). Monate außerhalb 01-12 (Tippfehler im
    Dateinamen wie 'stripe_2026-13.csv') werden ignoriert - verfälschen weder Anzahl noch
    Monatsbereich."""
    root = base if base is not None else PAYOUT_CSV_DIR
    if root is None:
        return PayoutCsvScan(False, (), 'FYNESTRA_PAYOUT_CSV_DIR ist nicht konfiguriert')
    pattern = re.compile(rf'^{re.escape(kanal)}_(\d{{4}})-(\d{{2}})\.csv$')
    periods: list[str] = []
    try:
        with os.scandir(root) as it:
            for entry in it:
                if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                    continue
                match = pattern.match(entry.name)
                if not match:
                    continue
                year, month = match.group(1), match.group(2)
                if not 1 <= int(month) <= 12:
                    continue
                periods.append(f'{year}-{month}')
    except FileNotFoundError:
        return PayoutCsvScan(False, (), f'Rohdaten-Ordner nicht gefunden (Drive-Mount aktiv?): {root}')
    except OSError as exc:
        return PayoutCsvScan(False, (), f'Rohdaten-Ordner nicht scanbar: {exc}')
    return PayoutCsvScan(True, tuple(sorted(periods)))
