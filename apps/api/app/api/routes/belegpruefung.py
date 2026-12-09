"""Schnittstelle des Moduls Belegprüfung.

Alle Pfade liegen unter /belegpruefung und werden von keinem anderen Bereich
genutzt. Damit ist dieses Modul - anders als die meisten gewachsenen - wirklich
abschaltbar: die Sperre in core/modules.py schliesst auch die Schnittstelle.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import aiosqlite

from app.core.database import get_v2_db
from app.repositories import beleg_pruefung_repo as repo
from app.services import beleg_dokumente
from app.services import beleg_pruefung_monatsbilanz as monatsbilanz
from app.services.beleg_pruefung import normalisiere_guid
from app.services.beleg_pruefung_anreicherung import fall_monat, lade_beleg_anzeige

router = APIRouter(prefix='/belegpruefung', tags=['belegpruefung'])


class BelegAnzeigeEintrag(BaseModel):
    """Anzeige-Info je Beleg-GUID aus `datev_document_export_row` - rein
    optisch (Unterscheidbarkeit der Fälle in der Liste), keine
    Schreibgrundlage. `name`/`betrag` sind `None`, wenn die GUID dort nicht
    gefunden wurde (Deckung ~30%, siehe beleg_pruefung_anreicherung.py) -
    nicht: der Beleg existiert nicht."""
    guid: str
    name: str | None
    betrag: float | None


class Fall(BaseModel):
    id: str
    art: str
    beleg_ids: list[str]
    beleg_anzeige: list[BelegAnzeigeEintrag] = Field(default_factory=list)
    # 'JJJJ-MM' aus dem FRÜHESTEN Belegdatum der Gruppe, sonst None. Das ist der
    # einzige belastbare Zeitbezug eines Falls: `periode_von` trägt den Zeitraum
    # des Prüflaufs, nicht ein Belegdatum. Ohne dieses Feld könnte die Oberfläche nicht nach Monat
    # gruppieren, ohne genau diese Verwechslung zu begehen.
    monat: str | None = None
    dateien: list[str]
    frage: str
    optionen: list[str]
    periode_von: str
    periode_bis: str
    status: str
    # False = die Belege sind in FYNESTRA nicht bekannt. Die Entscheidung ist
    # dokumentiert, aber nicht ausführbar. Ehrlich ausgewiesen, damit die
    # Oberfläche keine Handlungsfähigkeit vortäuscht, die es nicht gibt.
    vollziehbar: bool
    hinweis: str
    # True, sobald hier einmal ein Mensch entschieden hat. Bleibt auch nach einer
    # Rücknahme gesetzt und schützt den Fall vor einem erneuten Übernahmelauf.
    von_mensch: bool
    # False = nur die Löschkandidaten der Gruppe sind bekannt. Destruktive
    # Entscheidungen sind auf solchen Fällen gesperrt.
    gruppe_vollstaendig: bool
    # '' | 'quellen' (zwei Prüfläufe desselben Falls) | 'rollenstreit' (ein Beleg
    # bleibt hier und soll in einem anderen Fall weg).
    konflikt_grund: str
    ergebnis: str | None
    antwort_text: str
    behalten_id: str | None
    entfernen_ids: list[str]
    notiz: str
    herkunft: str | None
    entschieden_am: str | None


class QuellStand(BaseModel):
    quelldatei: str
    quell_gruppen_id: str
    quell_antwort: str
    ergebnis: str
    behalten_id: str | None
    entfernen_ids: list[str]
    erfasst_am: str


class FallMitQuellen(Fall):
    quellstaende: list[QuellStand]


class Fortschritt(BaseModel):
    gesamt: int
    erledigt: int
    offen: int
    konflikt: int
    vertagt: int


class MonatsZahlen(BaseModel):
    """Ein Monat, in dem Fälle liegen, samt den Kontobewegungen dieses Monats."""
    monat: str
    ein: float
    aus: float
    saldo: float
    # 'keine' = in diesem Monat gibt es gar keine Kontobewegungen (der Monat
    # liegt ausserhalb des Kontoauszug-Fensters). 'teil' = der letzte
    # angefangene Buchungsmonat, `bis` nennt den letzten bekannten Tag.
    status: str
    bis: str | None
    faelle: int
    # Kontozeilen dieses Monats OHNE bekannte Richtung. Sie stecken in keiner
    # der drei Zahlen darüber; ausgewiesen, damit die Lücke sichtbar ist statt
    # den Monat still zu klein aussehen zu lassen (Fachregel D4).
    ohne_richtung_anzahl: int
    ohne_richtung_summe: float


class JahresZahlen(BaseModel):
    jahr: str
    ein: float
    aus: float
    saldo: float
    # "nur N von M Monaten mit Kontodaten". M ist die Zahl der Fall-Monate
    # dieses Jahres, nicht 12.
    monate_mit_daten: int
    monate_gesamt: int
    ohne_richtung_anzahl: int
    ohne_richtung_summe: float
    monate: list[MonatsZahlen]


class Monatsbilanz(BaseModel):
    jahre: list[JahresZahlen]
    ohne_datum: int


class EntscheidungEingabe(BaseModel):
    ergebnis: str
    antwort_text: str = ''
    behalten_id: str | None = None
    entfernen_ids: list[str] = Field(default_factory=list)
    notiz: str = ''


def _fall_mit_anzeige(fall: dict, anzeige: dict) -> dict:
    """Reichert einen Fall-Dict mit Name/Betrag je Beleg-GUID an (rein optisch,
    s. BelegAnzeigeEintrag), aus einer vorab geladenen Anzeige-Karte - so wird
    `lade_beleg_anzeige` je Endpunkt nur EINMAL aufgerufen, auch bei einer
    ganzen Liste von Fällen."""
    eintraege = []
    for guid in fall['beleg_ids']:
        gefunden = anzeige.get(normalisiere_guid(guid))
        eintraege.append({
            'guid': guid,
            'name': gefunden.name if gefunden else None,
            'betrag': gefunden.betrag if gefunden else None,
        })
    return {**fall, 'beleg_anzeige': eintraege,
            'monat': fall_monat(fall['beleg_ids'], anzeige)}


@router.get('/faelle', response_model=list[Fall])
async def get_faelle(
    status: str | None = Query(None),
    art: str | None = Query(None),
    periode: str | None = Query(None, description="Monat 'JJJJ-MM'; trifft auch Mehrmonats-Fälle"),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: aiosqlite.Connection = Depends(get_v2_db),
):
    """Die Warteschlange. Konflikte stehen oben."""
    faelle = await repo.liste_faelle(db, status=status, art=art, periode=periode,
                                     limit=limit, offset=offset)
    anzeige = await lade_beleg_anzeige(db)
    return [_fall_mit_anzeige(f, anzeige) for f in faelle]


@router.get('/fortschritt', response_model=Fortschritt)
async def get_fortschritt(
    periode: str | None = Query(None),
    db: aiosqlite.Connection = Depends(get_v2_db),
):
    return await repo.fortschritt(db, periode=periode)


@router.get('/monatsbilanz', response_model=Monatsbilanz)
async def get_monatsbilanz(db: aiosqlite.Connection = Depends(get_v2_db)):
    """Kontobewegungen je Fall-Monat und Jahr - Kontext, keine Fallzahlen.

    Read-only. Die Summen sind die GLOBALEN Monatssummen des Kontos
    (`bank_transaction`), gruppiert nach dem Belegdatum der Fälle; es gibt keine
    Relation Beleg -> Kontoumsatz, also auch keine fallgenauen Beträge. Siehe
    services/beleg_pruefung_monatsbilanz.py.
    """
    bilanz = await monatsbilanz.lade_monatsbilanz(db)
    return {
        'jahre': [
            {**jahr.__dict__, 'monate': [monat.__dict__ for monat in jahr.monate]}
            for jahr in bilanz.jahre
        ],
        'ohne_datum': bilanz.ohne_datum,
    }


@router.get('/faelle/{fall_id}', response_model=FallMitQuellen)
async def get_fall(fall_id: str, db: aiosqlite.Connection = Depends(get_v2_db)):
    """Ein Fall samt seiner übernommenen Stände.

    Die Stände werden mitgeliefert, weil sie bei einem Konflikt die einzige
    Erklärung sind, warum der Fall erneut vorliegt.
    """
    fall = await repo.hole_fall(db, fall_id)
    if fall is None:
        raise HTTPException(status_code=404, detail='Unbekannter Fall')
    anzeige = await lade_beleg_anzeige(db)
    return {**_fall_mit_anzeige(fall, anzeige), 'quellstaende': await repo.hole_quellstaende(db, fall_id)}


@router.put('/faelle/{fall_id}/entscheidung', response_model=Fall)
async def put_entscheidung(
    fall_id: str,
    body: EntscheidungEingabe,
    db: aiosqlite.Connection = Depends(get_v2_db),
):
    """Entscheiden. Ersetzt eine übernommene Entscheidung - der Mensch entscheidet."""
    try:
        fall = await repo.setze_entscheidung(
            db, fall_id, body.ergebnis, antwort_text=body.antwort_text,
            behalten_id=body.behalten_id, entfernen_ids=body.entfernen_ids,
            notiz=body.notiz,
        )
    except repo.EntscheidungUngueltig as fehler:
        raise HTTPException(status_code=422, detail=str(fehler))
    if fall is None:
        raise HTTPException(status_code=404, detail='Unbekannter Fall')
    return _fall_mit_anzeige(fall, await lade_beleg_anzeige(db))


@router.delete('/faelle/{fall_id}/entscheidung', response_model=Fall)
async def delete_entscheidung(fall_id: str, db: aiosqlite.Connection = Depends(get_v2_db)):
    """Entscheidung zurücknehmen. Ein Widerspruch der Quellen lebt dabei wieder auf."""
    fall = await repo.entferne_entscheidung(db, fall_id)
    if fall is None:
        raise HTTPException(status_code=404, detail='Unbekannter Fall')
    return _fall_mit_anzeige(fall, await lade_beleg_anzeige(db))


class DokumentEintrag(BaseModel):
    """Ein anzeigbares Beleg-Dokument des Falls. `nr` ist der interne Index für
    die Auslieferungsroute darunter - der Client erhält NIE einen Pfad
    (Sicherheitsregel wie in 8766: Auslieferung nur über interne Indizes).
    `vorhanden=False` heisst "Datei lokal nicht auffindbar" - der Beleg selbst
    kann in DATEV trotzdem existieren."""
    nr: int
    datei: str
    guid: str | None
    vorhanden: bool


@router.get('/faelle/{fall_id}/dokumente', response_model=list[DokumentEintrag])
async def get_dokumente(fall_id: str, db: aiosqlite.Connection = Depends(get_v2_db)):
    """Die lokal auflösbaren Beleg-Dokumente eines Falls (Reihenfolge: erst
    Beleg-GUIDs, dann fachliche Dateien - stabil, weil die Auslieferungsroute
    über den Index geht)."""
    fall = await repo.hole_fall(db, fall_id)
    if fall is None:
        raise HTTPException(status_code=404, detail='Unbekannter Fall')
    return await beleg_dokumente.fall_dokumente(db, fall)


@router.get('/faelle/{fall_id}/dokumente/{nr}')
async def get_dokument_datei(fall_id: str, nr: int, db: aiosqlite.Connection = Depends(get_v2_db)):
    """Streamt genau EIN Dokument, serverseitig über Manifest+DB aufgelöst."""
    fall = await repo.hole_fall(db, fall_id)
    if fall is None:
        raise HTTPException(status_code=404, detail='Unbekannter Fall')
    pfad = await beleg_dokumente.dokument_pfad(db, fall, nr)
    if pfad is None or not pfad.is_file():
        raise HTTPException(status_code=404, detail='Dokument nicht auffindbar')
    return FileResponse(pfad, media_type=beleg_dokumente.medientyp(pfad.name))
