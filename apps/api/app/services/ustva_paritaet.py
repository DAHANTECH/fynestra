"""Vergleicht ausschließlich Generatorwerte mit der übermittelten Monatsmeldung."""
from __future__ import annotations

import asyncio
import fcntl
import json
import logging
import os
import re
import signal
import tempfile
from collections import deque
from datetime import datetime
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

import yaml

from app.core.config import settings

ZEITGRENZE = 900
GATE_ROT = 2
_LAUF_LOCK = asyncio.Lock()
# uvicorn richtet nur seine eigenen Logger ein. Dieser Logger hat keinen Handler und reicht
# an den Root-Logger ohne Handler weiter; dort greift logging.lastResort (stderr, erst ab
# WARNING). INFO erscheint deshalb nie im API-Log, WARNING landet in api.err.log.
_LOG = logging.getLogger(__name__)
_PREFIX = '__UVA_GENERATOR__:'
_STEUERFAELLE_PREFIX = '__STEUERFAELLE__:'
# Maschinenzeilen (__NAME__:{json}) tragen Beträge und gehören nicht ins Protokoll.
_MASCHINENZEILE = re.compile(r'__[A-Z0-9_]+__:')
_FEHLERZEILEN = 40


class ParitaetFehler(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


def echtlauf_sperrdatei() -> Path:
    return settings.data_dir / settings.app_env / 'steuerpaket-echtlauf.lock'


def echtlauf_sperre_belegt() -> bool:
    """Prozessübergreifend: hält ein echter Generatorlauf (auch einer, der einen Neustart
    der API überlebt hat) die Dateisperre?"""
    pfad = echtlauf_sperrdatei()
    if not pfad.exists():
        return False
    try:
        with open(pfad, 'a') as datei:
            fcntl.flock(datei, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(datei, fcntl.LOCK_UN)
        return False
    except OSError:
        return True


def echtlauf_nicht_aktiv() -> None:
    # Kein zweiter Generator gegen denselben Datenbestand, solange ein echter Lauf läuft.
    if echtlauf_sperre_belegt():
        raise ParitaetFehler(409, 'Ein echter Steuerpaket-Lauf läuft gerade')


def generator_eingerichtet() -> bool:
    ordner = settings.steuerpaket_generator_dir
    return bool(ordner and (ordner / 'venv/bin/python3').is_file()
                and (ordner / 'scripts/steuerpaket_de.py').is_file())


def _kennzahlen(werte: object, *, soll: bool = False) -> dict[str, Decimal | None]:
    if not isinstance(werte, dict):
        raise ValueError('Kennzahlen sind kein Objekt')
    result = {}
    for kz, wert in werte.items():
        if not isinstance(kz, str) or not re.fullmatch(r'[0-9]+', kz):
            raise ValueError('Ungültige Kennzahl')
        if wert is None and not soll:
            result[kz] = None
            continue
        if isinstance(wert, bool) or (soll and not isinstance(wert, str)):
            raise ValueError('Ungültiger Betrag')
        betrag = Decimal(str(wert))
        if not betrag.is_finite():
            raise ValueError('Nicht endlicher Betrag')
        result[kz] = betrag
    return result


def _soll_lesen(monat: str) -> tuple[dict | None, dict[str, Decimal | None]]:
    try:
        daten = yaml.safe_load((settings.datev_data_root / 'fristen.yaml').read_text(encoding='utf-8'))
        if not isinstance(daten, dict) or not isinstance(daten.get('fristen', []), list):
            raise ValueError('Ungültige Fristenquelle')
        einträge = [e for e in daten.get('fristen', [])
                    if isinstance(e, dict) and str(e.get('id')).strip() == f'ustva-{monat}']
        if len(einträge) > 1:
            raise ValueError('Doppelter Monat')
        if not einträge or 'übermittelt' not in einträge[0]:
            return None, {}
        block = einträge[0]['übermittelt']
        if not isinstance(block, dict):
            raise ValueError('Ungültiger Sollblock')
        werte = _kennzahlen(block.get('kennzahlen'), soll=True)
        quelle = {key: str(block[key]) if block.get(key) is not None else None
                  for key in ('stand', 'ticket')}
        return quelle, werte
    except (OSError, UnicodeError, yaml.YAMLError, ValueError, InvalidOperation):
        raise ParitaetFehler(502, 'Fristenquelle fehlt oder ist unlesbar') from None


def _steuerfaelle(zeilen: list[str], monat: str) -> tuple[list[dict] | None, str | None]:
    if not zeilen:
        return None, 'Generator liefert keine Steuerfälle'
    try:
        if len(zeilen) != 1:
            raise ValueError('Mehrdeutige Steuerfälle')
        daten = json.loads(zeilen[0], parse_float=Decimal, parse_int=Decimal)
        if not isinstance(daten, dict) or set(daten) != {'monat', 'faelle'}:
            raise ValueError('Ungültiges Objekt')
        if daten['monat'] != monat or not isinstance(daten['faelle'], list):
            raise ValueError('Ungültiger Monat oder Fälle')
        ergebnis = []
        pflicht = {'bestellung', 'monat', 'kz', 'netto', 'ust', 'brutto', 'land',
                   'zahltag', 'quelle', 'teilsendung', 'nachweis'}
        for fall in daten['faelle']:
            if not isinstance(fall, dict) or not pflicht <= fall.keys() or fall.keys() - pflicht - {'zahltag_korrigiert'}:
                raise ValueError('Ungültiger Fall')
            if not isinstance(fall['bestellung'], str) or fall['monat'] != monat:
                raise ValueError('Ungültige Bestellung oder Monat')
            if fall['kz'] not in ('81', '86', '41', '43', 'AT', 'OSS', 'unklar', 'ohne_satz', 'unbekannt'):
                raise ValueError('Ungültige Kennzahl')
            if fall['quelle'] not in ('automatik', 'pruefstand', 'fynestra'):
                raise ValueError('Ungültige Quelle')
            for feld in ('land', 'zahltag', 'nachweis'):
                if fall[feld] is not None and not isinstance(fall[feld], str):
                    raise ValueError('Ungültiger Text')
            if not isinstance(fall['teilsendung'], bool):
                raise ValueError('Ungültige Teilsendung')
            if 'zahltag_korrigiert' in fall:
                if not isinstance(fall['zahltag_korrigiert'], bool):
                    raise ValueError('Ungültige Zahltagkorrektur')
            elif fall['quelle'] != 'pruefstand':
                raise ValueError('Fehlende Zahltagkorrektur')
            ausgabe = dict(fall)
            for feld in ('netto', 'ust', 'brutto'):
                wert = fall[feld]
                if wert is not None:
                    # Größe begrenzen: ein riesiger Exponent würde beim Formatieren Speicher sprengen.
                    if (not isinstance(wert, Decimal) or not wert.is_finite()
                            or wert.adjusted() > 15 or wert.as_tuple().exponent < -10):
                        raise ValueError('Ungültiger Betrag')
                    ausgabe[feld] = format(wert, 'f')
            ergebnis.append(ausgabe)
        return ergebnis, None
    except (ValueError, InvalidOperation, RecursionError):
        return None, 'Steuerfälle unlesbar'


async def _generator(monat: str, ziel: Path) -> tuple[dict[str, Decimal | None], int, list[dict] | None, str | None]:
    ordner = settings.steuerpaket_generator_dir.resolve()
    ende: deque[str] = deque(maxlen=_FEHLERZEILEN)
    maschinenzeilen: list[str] = []
    steuerfallzeilen: list[str] = []
    fehler: ParitaetFehler | None = None
    start = datetime.now()
    try:
        prozess = await asyncio.create_subprocess_exec(
            str(ordner / 'venv/bin/python3'), 'scripts/steuerpaket_de.py',
            '--zeitraum', monat, '--paket-ziel', str(ziel), cwd=ordner,
            env={**os.environ, 'DATEV_DATA_ROOT': str(settings.datev_data_root)},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            limit=4 * 1024 * 1024,  # lange Rauschzeilen dürfen den Lauf nicht verwerfen
            start_new_session=True,
        )
    except OSError:
        raise ParitaetFehler(502, 'Generator konnte nicht gestartet werden') from None

    async def lesen() -> None:
        async for roh in prozess.stdout:
            zeile = roh.decode('utf-8', errors='replace').rstrip('\r\n')
            if not _MASCHINENZEILE.match(zeile):
                ende.append(zeile[:500])
            if zeile.startswith(_PREFIX):
                # Zwei Zeilen genügen, um eine mehrdeutige Ausgabe abzuweisen.
                if len(maschinenzeilen) < 2:
                    maschinenzeilen.append(zeile[len(_PREFIX):])
            if zeile.startswith(_STEUERFAELLE_PREFIX) and len(steuerfallzeilen) < 2:
                steuerfallzeilen.append(zeile[len(_STEUERFAELLE_PREFIX):])
        await prozess.wait()

    try:
        try:
            await asyncio.wait_for(lesen(), timeout=ZEITGRENZE)
        except asyncio.TimeoutError:
            raise ParitaetFehler(504, 'Zeitgrenze des Generators überschritten') from None
        except ValueError:
            raise ParitaetFehler(502, 'Generatorausgabe unlesbar') from None
        # Exit 2 = Prüf-Gate des Pakets rot (nicht versandfertig). Der Generator druckt die
        # Kennzahlen vorher; mit Maschinenzeile ist der Monat gerechnet. Bricht er früher mit 2
        # ab, fehlt die Zeile und es bleibt bei 502.
        if prozess.returncode not in (0, GATE_ROT):
            raise ParitaetFehler(502, f'Generator beendet mit Exit-Code {prozess.returncode}')
        try:
            if len(maschinenzeilen) != 1:
                raise ValueError('Maschinenzeile fehlt oder ist mehrdeutig')
            daten = json.loads(maschinenzeilen[0], parse_float=Decimal, parse_int=Decimal)
            if not isinstance(daten, dict) or daten.get('monat') != monat:
                raise ValueError('Falscher Monat')
            return _kennzahlen(daten.get('kennzahlen')), prozess.returncode, *_steuerfaelle(steuerfallzeilen, monat)
        except (ValueError, InvalidOperation):
            raise ParitaetFehler(502, 'Generatormaschinenzeile fehlt oder ist ungültig') from None
    except ParitaetFehler as f:
        fehler = f
        raise
    finally:
        # Auch bei Abbruch des Requests darf kein Generator weiterlaufen.
        try:
            os.killpg(prozess.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        # Die Pipe leeren, damit auch ein voller Ausgabepuffer das Aufräumen nicht blockiert.
        # Abgeschirmt: Starlette/anyio stellt einen Abbruch bei jedem weiteren await erneut zu;
        # ohne Schirm bliebe der getötete Generator ungeerntet als Zombie stehen.
        await asyncio.shield(prozess.communicate())
        if fehler is not None:
            # Nur ins API-Log; die HTTP-Antwort bleibt bei der knappen Meldung.
            _LOG.warning('Parität %s: %s (Start %s, Dauer %.0f s, Exit-Code %s). '
                         'Generatorausgabe (letzte %d Zeilen ohne Maschinenzeilen):\n%s',
                         monat, fehler.detail, start.strftime('%Y-%m-%d %H:%M:%S'),
                         (datetime.now() - start).total_seconds(), prozess.returncode,
                         len(ende), '\n'.join(ende))
        elif ende:
            _LOG.info('Generatorausgabe (letzte 20 Zeilen):\n%s', '\n'.join(list(ende)[-20:]))


def _differenz(ist: Decimal, soll: Decimal) -> str:
    # Genügend Stellen auch jenseits der Standardpräzision, ohne Beträge zu runden.
    with localcontext() as kontext:
        kontext.prec = max(ist.adjusted(), soll.adjusted(), 0) - min(
            ist.as_tuple().exponent, soll.as_tuple().exponent, 0) + 2
        return str(ist - soll)


async def abgleichen(monat: str) -> dict:
    if not generator_eingerichtet():
        raise ParitaetFehler(503, 'Steuerpaket-Generator nicht eingerichtet')
    async with _LAUF_LOCK:
        if not generator_eingerichtet():
            raise ParitaetFehler(503, 'Steuerpaket-Generator nicht eingerichtet')
        echtlauf_nicht_aktiv()
        quelle, sollwerte = _soll_lesen(monat)
        with tempfile.TemporaryDirectory(prefix='ustva-paritaet-') as temp:
            ziel = Path(temp) / monat
            if ziel.resolve().is_relative_to(settings.datev_data_root.resolve()):
                raise ParitaetFehler(503, 'Kein unabhängiger temporärer Paketordner verfügbar')
            istwerte, exit_code, steuerfaelle, steuerfaelle_hinweis = await _generator(monat, ziel)
        zeilen = []
        for kz in sorted(sollwerte.keys() | istwerte.keys(), key=int):
            soll = sollwerte.get(kz, Decimal(0)) if quelle is not None else None
            ist = istwerte.get(kz)
            differenz = None
            if quelle is None:
                status = 'kein_soll'
            elif kz not in istwerte:
                status = 'nicht_geprueft'
            elif ist is None:
                status = 'fehlt_im_generator'
            else:
                status = 'gleich' if ist == soll else 'abweichend'
                differenz = _differenz(ist, soll)
            zeilen.append({'kz': kz, 'soll': str(soll) if soll is not None else None,
                           'ist': str(ist) if ist is not None else None,
                           'differenz': differenz, 'status': status})
        ergebnis = 'kein_soll' if quelle is None else (
            'abweichend' if any(z['status'] in ('abweichend', 'fehlt_im_generator')
                               for z in zeilen) else 'gleich')
        return {'monat': monat, 'ergebnis': ergebnis, 'soll_quelle': quelle, 'kennzahlen': zeilen,
                'paket_gate_rot': exit_code == GATE_ROT, 'steuerfaelle': steuerfaelle,
                'steuerfaelle_hinweis': steuerfaelle_hinweis}
