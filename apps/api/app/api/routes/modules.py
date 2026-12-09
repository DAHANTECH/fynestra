from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.modules import MODUL_KATALOG, gestoerte_module, lade_zustand, setze_aktiv

router = APIRouter(tags=['modules'])


class ModulInfo(BaseModel):
    id: str
    titel: str
    aktiv: bool
    kern: bool
    # False = das Abschalten entfernt nur die Oberfläche, die API bleibt offen.
    # Ehrlich ausgewiesen, statt eine Backend-Zuordnung vorzutäuschen.
    sperrt_api: bool
    # Grund, falls der Router des Moduls beim Start nicht geladen werden konnte.
    # Das Modul bleibt eingeschaltet - die Störung wird gemeldet, nicht behoben,
    # und das Abschalten bleibt die Entscheidung des Menschen.
    stoerung: str | None = None


class ModulSchalten(BaseModel):
    aktiv: bool


def _als_info() -> list[ModulInfo]:
    zustand = lade_zustand()
    stoerungen = gestoerte_module()
    return [
        ModulInfo(
            id=e.id,
            titel=e.titel,
            aktiv=zustand[e.id].aktiv,
            kern=e.kern,
            sperrt_api=bool(e.api_praefixe),
            stoerung=stoerungen.get(e.id),
        )
        for e in MODUL_KATALOG
    ]


@router.get('/modules', response_model=list[ModulInfo])
async def get_modules():
    """Alle Module dieser Instanz mit ihrem Schaltzustand."""
    return _als_info()


@router.patch('/modules/{modul_id}', response_model=list[ModulInfo])
async def patch_module(modul_id: str, body: ModulSchalten):
    """Ein Modul ein- oder ausschalten.

    Gibt die vollständige Liste zurück, damit der Aufrufer keinen eigenen
    Teilzustand fortschreiben muss - das wäre eine zweite Wahrheit.
    """
    try:
        setze_aktiv(modul_id, body.aktiv)
    except KeyError:
        raise HTTPException(status_code=404, detail='Unbekanntes Modul')
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return _als_info()
