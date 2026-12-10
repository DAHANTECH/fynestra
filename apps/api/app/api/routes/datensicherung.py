"""Lokale Sicherungs-API mit Origin-Prüfung und exklusiven Operationen."""
import logging
from threading import Lock
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.formparsers import MultiPartException
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.responses import FileResponse

from app.core.config import settings
from app.services.datensicherung import app_ablauf, krypto

sperre = Lock()


def _lokale_herkunft(origin: str, erlaubt) -> bool:
    """Eigene Oberfläche auf diesem Rechner, auch auf einem anderen Port (FRONTEND_PORT, Proxy)."""
    if origin in erlaubt:
        return True
    try:
        teile = urlsplit(origin)
        teile.port  # wirft bei ungültigem Port
    except ValueError:
        return False
    return teile.scheme in ('http', 'https') and teile.hostname in ('localhost', '127.0.0.1', '::1')


async def _schutz(request: Request):
    origin = request.headers.get('origin')
    if origin is not None and not _lokale_herkunft(origin, request.app.state.local_origins):
        raise HTTPException(403, 'Diese Herkunft ist nicht erlaubt.')
    if request.method == 'POST' and request.url.path != '/api/datensicherung/einspielen':
        if request.headers.get('content-type', '').split(';')[0].strip().lower() != 'application/json':
            raise HTTPException(415, 'Content-Type application/json ist erforderlich.')
    if request.method == 'GET':
        yield
        return
    if not sperre.acquire(blocking=False):
        raise HTTPException(409, 'Eine Sicherungsoperation läuft bereits.')
    try:
        yield
    finally:
        sperre.release()


router = APIRouter(prefix='/datensicherung', tags=['datensicherung'], dependencies=[Depends(_schutz)])


async def _json(request: Request) -> dict:
    try:
        wert = await request.json()
        if not isinstance(wert, dict):
            raise ValueError()
        return wert
    except (ValueError, UnicodeError):
        raise HTTPException(422, 'Ein gültiges JSON-Objekt ist erforderlich.') from None


async def _arbeit(funktion, *args):
    try:
        return await run_in_threadpool(funktion, *args)
    except (krypto.PasswortFehler, krypto.EntschluesselungsFehler) as fehler:
        raise HTTPException(422, str(fehler)) from None
    except ValueError:
        raise HTTPException(422, 'Vorgang nicht möglich: Sicherung, Prüfbericht und Umgebung prüfen; eine Vormerkung zuerst verwerfen.') from None
    except Exception as fehler:
        logging.getLogger(__name__).error('Datensicherung: %s', type(fehler).__name__)
        raise HTTPException(500, 'Datensicherung fehlgeschlagen.') from None


@router.post('/export')
async def exportieren(request: Request):
    inhalt = await _json(request)
    if not isinstance(inhalt.get('passwort'), str):
        raise HTTPException(422, 'Ein Passwort ist erforderlich.')
    pfad, name = await _arbeit(app_ablauf.exportieren, inhalt['passwort'])
    return FileResponse(pfad, media_type='application/octet-stream', filename=name,
                        background=BackgroundTask(app_ablauf.export_aufraeumen, pfad.parent))


@router.post('/einspielen')
async def einspielen(request: Request):
    maximum = settings.fynestra_backup_upload_max_mb * 1024 * 1024
    # Auch das vorgeschaltete Multipart-Spooling begrenzen, nicht erst die Dateikopie.
    empfangen = 0
    receive = request._receive

    async def begrenzt():
        nonlocal empfangen
        nachricht = await receive()
        empfangen += len(nachricht.get('body', b''))
        if empfangen > maximum + 1024 * 1024:
            raise MultiPartException('Die Sicherungsdatei ist zu groß.')
        return nachricht

    request._receive = begrenzt
    try:
        async with request.form(max_files=1, max_fields=1) as formular:
            datei, passwort = formular.get('datei'), formular.get('passwort')
            if not isinstance(datei, UploadFile) or not isinstance(passwort, str):
                raise HTTPException(422, 'Datei und Passwort sind erforderlich.')
            pfad = await _arbeit(app_ablauf.upload_vorbereiten)
            try:
                # Datei-I/O und UploadFile-Spool im Threadpool halten.
                def kopieren():
                    groesse = 0
                    with pfad.open('xb') as ausgang:
                        pfad.chmod(0o600)
                        while block := datei.file.read(1024 * 1024):
                            groesse += len(block)
                            if groesse > maximum:
                                raise HTTPException(413, 'Die Sicherungsdatei ist zu groß.')
                            ausgang.write(block)
                await run_in_threadpool(kopieren)
                return await _arbeit(app_ablauf.einspielen_pruefen, pfad, passwort)
            finally:
                await run_in_threadpool(pfad.unlink, missing_ok=True)
    except StarletteHTTPException as fehler:
        if empfangen > maximum + 1024 * 1024:
            raise HTTPException(413, 'Die Sicherungsdatei ist zu groß.') from None
        if fehler.status_code == 400:
            raise HTTPException(422, 'Ungültiges Multipart-Formular.') from None
        raise
    except Exception as fehler:
        logging.getLogger(__name__).error('Datensicherung: %s', type(fehler).__name__)
        raise HTTPException(500, 'Datensicherung fehlgeschlagen.') from None
    finally:
        request._receive = receive


@router.get('/status')
async def status():
    return await _arbeit(app_ablauf.status)


@router.post('/vormerken')
async def vormerken(request: Request):
    inhalt = await _json(request)
    erlauben = inhalt.get('andere_umgebung_erlauben', False)
    schema_erlauben = inhalt.get('neueres_schema_erlauben', False)
    if inhalt.get('bestaetigen') is not True or type(erlauben) is not bool or type(schema_erlauben) is not bool:
        raise HTTPException(422, 'bestaetigen: true und boolesche Erlaubnisse sind erforderlich.')
    return await _arbeit(app_ablauf.vormerken, erlauben, schema_erlauben)


@router.post('/verwerfen')
async def verwerfen(request: Request):
    await _json(request)
    await _arbeit(app_ablauf.verwerfen)
    return {'zustand': 'keiner'}
