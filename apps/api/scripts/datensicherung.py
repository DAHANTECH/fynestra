"""CLI für verschlüsselte Datensicherungen; alle Datenabläufe liegen im Service."""
from __future__ import annotations

import argparse
import getpass
import os
import json
import re
import signal
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.services.datensicherung import ablauf, krypto  # noqa: E402
from app.services.datensicherung.entfernt import MegaCmd, ziel_ordner  # noqa: E402
from app.services.datensicherung.schluessel import ablage_aus_einstellung  # noqa: E402


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(description='Verschlüsselte FYNESTRA-Datensicherung')
    befehle = cli.add_subparsers(dest='befehl', required=True)
    for name in ('schluessel-anlegen', 'schluessel-nach-ziel', 'sichern', 'liste',
                 'aufraeumen', 'pruefen', 'live-ersetzen'):
        befehl = befehle.add_parser(name)
        befehl.add_argument('--data-dir', type=Path, default=settings.data_dir)
        befehl.add_argument('--env', choices=['live', 'demo', 'dev'], default=settings.app_env)
        if name in ('sichern', 'liste', 'aufraeumen', 'pruefen', 'schluessel-nach-ziel'):
            befehl.add_argument('--ziel', default=settings.fynestra_backup_remote_dir)
        if name in ('schluessel-anlegen', 'schluessel-nach-ziel', 'sichern', 'pruefen'):
            befehl.add_argument('--schluessel', default=settings.fynestra_backup_key)
        if name in ('sichern', 'aufraeumen'):
            befehl.add_argument('--taeglich', '--keep-daily', type=int,
                                default=settings.fynestra_backup_keep_daily)
            befehl.add_argument('--monatlich', '--keep-monthly', type=int,
                                default=settings.fynestra_backup_keep_monthly)
        if name in ('sichern', 'schluessel-nach-ziel'):
            befehl.add_argument('--arbeitsordner', type=Path, default=settings.fynestra_backup_work_dir)
        if name == 'sichern':
            befehl.add_argument('--mit-passwort', action='store_true')
            befehl.add_argument('--nur-lokal', type=Path)
            befehl.add_argument('--ohne-aufraeumen', action='store_true')
        elif name == 'aufraeumen':
            befehl.add_argument('--ausfuehren', action='store_true')
        elif name == 'pruefen':
            quelle = befehl.add_mutually_exclusive_group(required=True)
            quelle.add_argument('--stand')
            quelle.add_argument('--datei', type=Path)
            befehl.add_argument('--pruefort', type=Path, required=True)
        elif name == 'live-ersetzen':
            befehl.add_argument('--pruefort', type=Path, required=True)
            befehl.add_argument('--bestaetigen', action='store_true')
            befehl.add_argument('--andere-umgebung-erlauben', action='store_true')
            befehl.add_argument('--ohne-prozesspruefung', action='store_true')
    return cli


def _abbruch(signum, frame):
    raise SystemExit(2)


def _kurztext(fehler):
    return re.sub(r'(?<![\w/+=.-])[A-Za-z0-9_+=-]{43,}(?![\w/+=.-])', '[vertraulicher Wert]', str(fehler))


def _passwort(bestaetigen=False):
    wert = os.environ.get('FYNESTRA_BACKUP_PASSWORD')
    if wert is None:
        wert = getpass.getpass('Passwort der Sicherung: ')
        if bestaetigen and wert != getpass.getpass('Passwort wiederholen: '):
            raise krypto.PasswortFehler('Die Passwörter stimmen nicht überein.')
    return wert


class _VerzoegerteAblage:
    def __init__(self, einstellung):
        self.einstellung = einstellung

    def laden(self):
        return ablage_aus_einstellung(self.einstellung).laden()


def main(argv=None) -> int:
    signal.signal(signal.SIGTERM, _abbruch)
    signal.signal(signal.SIGHUP, _abbruch)
    args = parser().parse_args(argv)
    try:
        if (args.befehl in ('liste', 'aufraeumen', 'schluessel-nach-ziel')
                or args.befehl == 'sichern' and args.nur_lokal is None
                or args.befehl == 'pruefen' and args.datei is None):
            ziel_ordner(args.ziel)
        entfernt = MegaCmd()
        ablage = None
        if args.befehl in ('sichern', 'pruefen'):
            ablage = _VerzoegerteAblage(args.schluessel)
        elif hasattr(args, 'schluessel'):
            ablage = ablage_aus_einstellung(args.schluessel)
        if args.befehl == 'schluessel-anlegen':
            print(krypto.fingerabdruck(ablage.anlegen()))
            return 0
        if args.befehl == 'schluessel-nach-ziel':
            ergebnis = ablauf.schluessel_nach_ziel(ablage, entfernt, args.ziel, args.arbeitsordner)
        elif args.befehl == 'sichern':
            rel = settings.db_path.relative_to(settings.data_dir).relative_to(settings.app_env)
            ergebnis = ablauf.sichern(args.data_dir, (Path(args.env) / rel).as_posix(), args.env,
                                     ablage, entfernt, args.ziel, args.nur_lokal,
                                     args.ohne_aufraeumen, args.taeglich, args.monatlich, args.arbeitsordner,
                                     passwort=_passwort(True) if args.mit_passwort else None)
        elif args.befehl == 'liste':
            ergebnis = ablauf.liste(entfernt, args.ziel)
        elif args.befehl == 'aufraeumen':
            ergebnis = ablauf.aufraeumen(entfernt, args.ziel, args.taeglich,
                                        args.monatlich, args.ausfuehren, umgebung=args.env)
        elif args.befehl == 'pruefen':
            ergebnis = ablauf.pruefen(args.data_dir, args.pruefort, ablage, args.datei,
                                     args.stand, entfernt, args.ziel, args.env, passwort_lesen=_passwort)
            print('Prüfung erfolgreich.' if ergebnis['ok'] else 'Prüfung fehlgeschlagen.')
            print(json.dumps(ergebnis, ensure_ascii=False, indent=2))
            return 0 if ergebnis['ok'] else 1
        else:
            rel = settings.db_path.relative_to(settings.data_dir).relative_to(settings.app_env)
            ergebnis = ablauf.live_ersetzen(args.data_dir, args.pruefort,
                                           args.bestaetigen, args.ohne_prozesspruefung, args.env,
                                           (Path(args.env) / rel).as_posix(), args.andere_umgebung_erlauben)
        print(json.dumps(ergebnis, ensure_ascii=False, indent=2))
        return 0
    except (ablauf.PruefFehler, krypto.EntschluesselungsFehler) as fehler:
        print(_kurztext(fehler), file=sys.stderr)
        return 1
    except (ValueError, OSError) as fehler:
        print(f'Aufruf- oder Konfigurationsfehler: {_kurztext(fehler)}', file=sys.stderr)
        return 2
    except Exception:
        print('Datensicherung fehlgeschlagen: unerwarteter Fehler.', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
