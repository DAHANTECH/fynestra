"""tax_filing - Abgabe-/Erledigt-Status je Steuerfrist (Overlay, kein Fristen-Speicher).

Nur noch lesend über HTTP: GET liefert die Status-Zeilen eines Jahres (inkl.
Vorjahresperioden, die erst im Jahr fällig werden), dazu die gespeicherten Nachweis-Dateien.
Den Abgabe-Status pflegt allein fristen.yaml; die früheren Schreibwege PUT/DELETE und der
Nachweis-Upload sind entfernt (09.12.2026). Intern schreibt weiter der ELSTER-Protokoll-
Import (ustva_protokoll) über das Repository.
"""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Response
import aiosqlite

from app.core.config import settings
from app.core.database import get_v2_db
from app.repositories.tax_filing_repo import fetch_filings_for_year

router = APIRouter(tags=['tax-filing'])

_ALLOWED_TYPES = {
    'application/pdf': '.pdf',
    'image/png': '.png',
    'image/jpeg': '.jpg',
    'image/webp': '.webp',
}


def _nachweise_dir() -> Path:
    d = settings.db_path.parent / 'tax-nachweise'
    d.mkdir(parents=True, exist_ok=True)
    return d


def _detect_type(body: bytes, content_type: str) -> tuple[str, str]:
    ctype = content_type.split(';', 1)[0].strip().lower()
    detected: tuple[str, str] | None = None
    if body.startswith(b'%PDF-'):
        detected = ('application/pdf', '.pdf')
    elif body.startswith(b'\x89PNG\r\n\x1a\n'):
        detected = ('image/png', '.png')
    elif body.startswith(b'\xff\xd8\xff'):
        detected = ('image/jpeg', '.jpg')
    elif body.startswith(b'RIFF') and body[8:12] == b'WEBP':
        detected = ('image/webp', '.webp')
    if detected and (not ctype or ctype == 'application/octet-stream' or ctype == detected[0]):
        return detected
    if detected and ctype in _ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail='Dateityp passt nicht zum Inhalt')
    raise HTTPException(status_code=415, detail='Nur PDF, PNG, JPG oder WebP werden akzeptiert')


def _stored_nachweis_file(filename: str) -> Path:
    base = _nachweise_dir().resolve()
    target = (base / Path(filename).name).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        raise HTTPException(status_code=400, detail='Ungueltiger Dateiname')
    if not target.is_file():
        raise HTTPException(status_code=404, detail='Nachweis nicht gefunden')
    return target


@router.get('/tax-filing')
async def list_filings(
    year: int = Query(..., description='Anzeigejahr; liefert Perioden aus Vorjahr+Jahr'),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    filings = await fetch_filings_for_year(v2_db, year)
    return {'filings': filings}


@router.get('/tax-filing/nachweis-file/{filename}')
async def get_nachweis_file(filename: str) -> Response:
    target = _stored_nachweis_file(filename)
    content = target.read_bytes()
    content_type, _ = _detect_type(content, '')
    return Response(
        content=content,
        media_type=content_type,
        headers={
            'Content-Disposition': f'inline; filename="{target.name}"',
            'X-Content-Type-Options': 'nosniff',
            'Cache-Control': 'no-store',
        },
    )
