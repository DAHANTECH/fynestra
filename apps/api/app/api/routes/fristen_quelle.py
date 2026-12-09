"""fristen-quelle - liest die einzige Fristenquelle `fristen.yaml` im DATEV-Datenort.

Ablage an einem Ort (09.12.2026): Fristen und ihr Status werden ausschließlich in
`<DATEV_DATA_ROOT>/fristen.yaml` gepflegt (DATEV-Repo, gespiegelt nach gbrain per
`scripts/finanz_brain_sync.py`). FYNESTRA zeigt sie nur an.

Rein lesend: die Datei wird nie geschrieben. Ungültige Einträge werden nicht still
verworfen, sondern als `fehler` mit ausgeliefert, damit die Oberfläche sie ausweist.
Die Validierung folgt dem Parser im DATEV-Repo (`scripts/finanz_brain/fristen.py`):
`faellig` ist ein Datum oder ein ISO-String, `status` fehlt -> 'offen'.
"""
from __future__ import annotations

import datetime
import re
from pathlib import Path

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.config import settings

router = APIRouter(tags=['fristen-quelle'])

DATEINAME = 'fristen.yaml'
# IDs der Datei sind Slugs (z.B. 'ustva-2026-12'); sie dienen als Schlüssel und als
# ICS-UID, daher keine Leer-, Steuer- oder Sonderzeichen.
_ID_MUSTER = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')


class QuellFrist(BaseModel):
    id: str
    titel: str
    faellig: str  # ISO YYYY-MM-DD
    status: str


class FristenQuelleAntwort(BaseModel):
    datei: str
    stand: str  # Änderungszeit der Datei (ISO, Sekunden)
    fristen: list[QuellFrist]
    fehler: list[str]


def fristen_pfad() -> Path:
    return settings.datev_data_root / DATEINAME


def _faellig_iso(wert: object) -> str:
    # datetime.datetime ist Subklasse von date - ausdrücklich abweisen.
    if isinstance(wert, datetime.datetime):
        raise ValueError('faellig ist ein Zeitpunkt, erwartet wird ein Datum')
    if isinstance(wert, datetime.date):
        return wert.isoformat()
    if isinstance(wert, str):
        return datetime.date.fromisoformat(wert.strip()).isoformat()
    raise ValueError(f'faellig hat den Typ {type(wert).__name__}, erwartet wird ein Datum')


def parse_fristen(text: str) -> tuple[list[QuellFrist], list[str]]:
    """YAML-Text -> (gültige Fristen nach Fälligkeit sortiert, Fehlerliste)."""
    daten = yaml.safe_load(text)
    if daten is None:  # leere Datei
        return [], []
    if not isinstance(daten, dict):
        raise ValueError(f'YAML-Wurzel muss ein Mapping sein, nicht {type(daten).__name__}')
    # Nur ein fehlender oder leerer Schlüssel gilt als leer; falsche Typen sind ein Quellfehler.
    roh_liste = daten.get('fristen')
    if roh_liste is None:
        return [], []
    if not isinstance(roh_liste, list):
        raise ValueError("'fristen' muss eine Liste sein")

    fristen: list[QuellFrist] = []
    fehler: list[str] = []
    gesehen: set[str] = set()
    for i, roh in enumerate(roh_liste):
        bezeichner = f'Eintrag {i + 1}'
        try:
            if not isinstance(roh, dict):
                raise ValueError('kein Mapping')
            fid = roh.get('id')
            if fid is not None:
                bezeichner = f'Eintrag {i + 1} ({fid})'
            if not fid or not str(fid).strip():
                raise ValueError('id fehlt')
            titel = roh.get('titel')
            if not titel or not str(titel).strip():
                raise ValueError('titel fehlt')
            if roh.get('faellig') is None:
                raise ValueError('faellig fehlt')
            fid = str(fid).strip()
            if not _ID_MUSTER.fullmatch(fid):
                raise ValueError('id enthält unzulässige Zeichen (erlaubt: Buchstaben, Ziffern, . _ -)')
            if fid in gesehen:
                raise ValueError('id doppelt')
            status = roh.get('status')
            fristen.append(QuellFrist(
                id=fid,
                titel=str(titel).strip(),
                faellig=_faellig_iso(roh['faellig']),
                status=str(status).strip() if status is not None and str(status).strip() else 'offen',
            ))
            gesehen.add(fid)
        except ValueError as e:
            fehler.append(f'{bezeichner}: {e}')
    fristen.sort(key=lambda f: (f.faellig, f.id))
    return fristen, fehler


@router.get('/fristen-quelle', response_model=FristenQuelleAntwort)
async def get_fristen_quelle() -> FristenQuelleAntwort:
    pfad = fristen_pfad()
    try:
        text = pfad.read_text(encoding='utf-8')
        stand = datetime.datetime.fromtimestamp(pfad.stat().st_mtime).isoformat(timespec='seconds')
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f'Fristenquelle {DATEINAME} nicht gefunden')
    except UnicodeDecodeError:
        raise HTTPException(status_code=422, detail=f'Fristenquelle {DATEINAME} ist nicht UTF-8-kodiert')
    except OSError as e:
        raise HTTPException(status_code=503, detail=f'Fristenquelle {DATEINAME} nicht lesbar: {type(e).__name__}')
    try:
        fristen, fehler = parse_fristen(text)
    except (yaml.YAMLError, ValueError) as e:
        raise HTTPException(status_code=422, detail=f'Fristenquelle {DATEINAME} ungültig: {e}')
    return FristenQuelleAntwort(datei=DATEINAME, stand=stand, fristen=fristen, fehler=fehler)
