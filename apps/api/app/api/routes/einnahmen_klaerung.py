"""Einnahmen-Klärung: Einzelbelege zur aggregierten Ausgangslücke anzeigen.

Die Liste bleibt lesend. Optionen und Klassifikation sind auf bearbeitbare Belege
begrenzt; abgestimmte Jahre bleiben serverseitig gesperrt. Beide Endpunkte nutzen
dieselbe Schreibbarkeitsdefinition wie die Liste, unabhängig von der UI.
"""
from __future__ import annotations

from typing import Literal, Optional

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.database import get_v2_db
from app.repositories.audit_repo import append_audit
from app.services.woocommerce_shipment_origin import FIBU_ABGESTIMMTE_JAHRE
from app.repositories.tax_report_repo import (
    PeriodError,
    ausgang_luecke_schreibbar_exists_sql,
    fetch_ausgang_luecke,
    fetch_ausgang_luecke_beleg_fuer_schreiben,
    fetch_ausgang_luecke_belege,
    fetch_regime_grenze,
    fetch_tax_rate_kandidaten,
    fetch_unklassifizierte_ausgangsumsaetze,
    period_window,
    tax_rate_kandidat_exists_sql,
)

# ⛔ Muss zum Bucket-Namen in `fetch_ausgang_luecke_belege` passen. Er markiert die Belege,
# deren Netto unbekannt ist - und die das kanonische Aggregat aus jeder USt-Summe heraushält.
_BUCKET_BETRAG_UNBEKANNT = 'betrag_unbekannt'

router = APIRouter(tags=['einnahmen-klaerung'])


class LueckeBeleg(BaseModel):
    id: str
    datum: Optional[str] = None
    jahr: Optional[int] = None
    rechnungsnummer: Optional[str] = None
    quelle: Optional[str] = None
    kunde: Optional[str] = None
    # Das Land, nach dem das Klärungsmuster gebildet wurde (Kundenstamm).
    land: Optional[str] = None
    # Das Land am Beleg selbst. Weicht es ab, ist die Einordnung fraglich - die Seite zeigt
    # das an, statt eine der beiden Zahlen stillschweigend zu bevorzugen.
    beleg_land: Optional[str] = None
    land_abweichung: bool = False
    netto: Optional[float] = None
    brutto: Optional[float] = None
    # ⛔ Optional, weil `ust_amount` nullable ist und das Repository die NULL bewusst durchreicht.
    # Stand hier `float = 0.0`, warf `LueckeBeleg(**b)` bei einem solchen Beleg eine
    # ValidationError und der ganze Endpunkt antwortete mit 500 - eingebaut beim Umstellen der
    # Repository-Schicht, ohne das Modell mitzuziehen (Codex-Review 26.08.2026, Runde 3, P1).
    ust: Optional[float] = None
    satz: Optional[float] = None
    bucket: str
    bucket_label: str
    zur_pruefung: bool = False
    herkunft_zustand: Optional[str] = None
    fibu_abgestimmt: bool = False
    # ⛔ `not fibu_abgestimmt` allein reicht NICHT als "kann hier eingeordnet werden": ein
    # Beleg mit österreichischer Warenherkunft (shipment_origin='AT') darf laut Migration 098
    # nie eine deutsche tax_rate_id tragen, und ein 2026er WooCommerce-Beleg ohne bekannte
    # Warenherkunft ist ebenfalls nicht klassifizierbar.
    # Ohne dieses Flag zeigte die Liste für einen solchen Beleg ein Einordnen-Element, das der
    # Schreibpfad jedes Mal ablehnt (Codex-Review 26.08.2026, Runde 3/5, P2/P1).
    schreibbar: bool = False
    # Nur gesetzt, wenn `schreibbar=False` und `fibu_abgestimmt=False`: 'at_herkunft' oder
    # 'herkunft_ungeklaert' - zwei verschiedene Ursachen mit verschiedener Behebung, die
    # NICHT unter einem einzigen Text zusammengefasst werden dürfen (Codex-Review 26.08.2026,
    # Runde 6, P2).
    sperrgrund: Optional[str] = None
    # Ob der Beleg in der Paketsperre desselben Fensters zählt. Die Liste zeigt die ganze
    # Ausgangslücke, die Sperre nur realisierte Umsätze (etwa keine noch nicht bezahlten).
    in_sperre: bool = False


class LueckeGruppe(BaseModel):
    """Eine Lage der Liste, mit ihrer Materialität.

    ⛔ `ust` ist optional, und das ist kein Schönheitsfehler: für die historische Lage liefert
    das Aggregat keine USt-Summe. Sie dort als 0.0 auszugeben hieße "auf diesen Belegen
    ist keine USt ausgewiesen" - eine Aussage, die niemand geprüft hat. `null` heisst
    "nicht erhoben", und die Seite gibt es als solches aus.

    ⛔ Aus demselben Grund steht die Brutto-Materialität getrennt: ein Beleg, von dem nur der
    Bruttobetrag bekannt ist, geht NICHT mit netto 0 in die Summe ein. Er wäre dann ein Beleg
    über 0,00 Euro, und die Kennzahl meldete "1 Beleg mit 0,00 Euro netto", obwohl 250 Euro
    brutto bekannt sind (Codex-Review 26.08.2026, P2). `netto` zählt nur, was als Netto
    feststeht; `brutto_ohne_netto` trägt den Rest, und `count_ohne_netto` sagt, wie viele
    Belege das sind.
    """

    count: int
    netto: float
    ust: Optional[float] = None
    count_ohne_netto: int = 0
    brutto_ohne_netto: Optional[float] = None
    # False heisst: `netto` deckt nicht sicher alle gezählten Belege ab, und wie viele fehlen,
    # ist nicht erhoben. Gilt für die historische Lage, deren Aggregat das nicht ausweist.
    # Wie viele der gezählten Belege einen bekannten Nettobetrag haben. None heisst: nicht
    # erhoben. 0 heisst: `netto` ist keine Aussage - die Seite lässt den Betrag dann weg.
    netto_belege: Optional[int] = None
    netto_vollstaendig: bool = True
    # False heisst: mindestens ein Beleg dieser Lage traegt gar keinen USt-Betrag, die Summe
    # deckt also nicht alle ab. Das kanonische Aggregat ersetzt NULL zuvor per COALESCE durch
    # 0 - ohne dieses Flag laese die Seite eine unmarkierte Teilsumme als Gesamtwert, und bei
    # lauter unbekannten Werten stuende dort "0,00 Euro ausgewiesene USt"
    # (Codex-Review 26.08.2026, Runde 3, P2).
    ust_vollstaendig: bool = True


class EinnahmenKlaerungResponse(BaseModel):
    """Die offene Ausgangslücke, Beleg für Beleg.

    ⛔ `bearbeitbar`, `fibu_abgestimmt` und `nicht_schreibbar` sind keine Filter-Bequemlichkeit,
    sondern die fachliche Trennung: nur `bearbeitbar` ist Arbeit, die jemand heute aufnehmen
    kann. `nicht_schreibbar` sind Belege ausserhalb der abgestimmten Jahre, die der
    Schreibpfad trotzdem ablehnt (aktuell: österreichische Warenherkunft, Migration 098) -
    ohne diese dritte Gruppe verschwänden sie kommentarlos aus `bearbeitbar`, ohne dass die
    Kopfzahlen noch zu `gesamt` aufsummiert würden (Codex-Review 26.08.2026, Runde 4, P2).
    `historisch` wiederholt die Zahl aus dem Aggregat, damit die Seite nicht so aussieht, als
    seien die Vor-Regime-Belege verschwunden - sie sind bewusst keine offene Arbeit.
    """

    regime_grenze: str
    # ⛔ Die abgestimmten Jahre kommen mit, statt in der Oberfläche als Text zu stehen. Sonst
    # führte die Seite eine zweite Jahresliste: wird ein Jahr abgestimmt oder fällt eines
    # weg, markierte das Backend die Belege nach der neuen Lage, während der Text die alte
    # behauptete (Codex-Review 26.08.2026, P2).
    fibu_jahre: list[int]
    gesamt: LueckeGruppe
    bearbeitbar: LueckeGruppe
    fibu_abgestimmt: LueckeGruppe
    nicht_schreibbar: LueckeGruppe
    historisch: LueckeGruppe
    # Die Klärungsmuster der ANGEZEIGTEN Auswahl - im Backend gebildet, damit es fuer diese
    # Seite genau eine Stelle gibt, an der Geld summiert und gerundet wird.
    muster: list[LueckeMusterZeile]
    belege: list[LueckeBeleg]


class LueckeMusterZeile(BaseModel):
    """Eine Klärungsmuster-Gruppe der ANGEZEIGTEN Auswahl.

    ⛔ Sie entsteht im Backend, nicht im Frontend. Jede Geldsumme dieser Seite wird an genau
    einer Stelle gebildet; die Oberfläche formatiert nur noch. Sonst gäbe es eine zweite
    Rundungsquelle - `Intl.NumberFormat` rundet die halbe Cent-Grenze nach oben (0,015 zu
    0,02), Pythons `round` zur geraden Ziffer (0,01), und die Musterübersicht widerspräche
    dem kanonischen Aggregat für dieselben Zeilen (Codex-Review 26.08.2026, Runde 3, P2).
    """

    bucket: str
    label: str
    count: int
    netto: Optional[float] = None
    ust: Optional[float] = None
    brutto_ohne_netto: Optional[float] = None
    count_ohne_netto: int = 0


def _muster(belege: list[dict]) -> list[LueckeMusterZeile]:
    """Gruppiert je Klärungsmuster und rundet JE BUCKET - wie `fetch_ausgang_luecke`.

    ⛔ Das ist die einzige Stelle, an der diese Route Geld summiert. Netto UND USt folgen
    derselben Reihenfolge wie das kanonische Aggregat, und `betrag_unbekannt` liefert wie dort
    keine USt: das Aggregat bildet seine USt-Summe ausschliesslich aus den Muster-Buckets.
    Drei Codex-Runden haben dieselbe Klasse an je einer anderen Stelle gefunden - erst je
    Zeile gerundet, dann über alle Rohzeilen, dann nur beim Netto korrigiert. Deshalb steht
    die Regel jetzt EINMAL hier, und `_gruppe` summiert nur noch, was hier entschieden wurde.
    """
    gruppen: dict[str, list[dict]] = {}
    for beleg in belege:
        gruppen.setdefault(beleg['bucket'], []).append(beleg)
    zeilen = []
    for bucket, zeilen_des_buckets in gruppen.items():
        mit_netto = [b['netto'] for b in zeilen_des_buckets if b['netto'] is not None]
        ohne_netto = [b for b in zeilen_des_buckets if b['netto'] is None]
        # `betrag_unbekannt` bleibt bei der USt aussen vor - dieselbe Grenze wie im Aggregat.
        mit_ust = ([b['ust'] for b in zeilen_des_buckets if b['ust'] is not None]
                   if bucket != _BUCKET_BETRAG_UNBEKANNT else [])
        zeilen.append(LueckeMusterZeile(
            bucket=bucket,
            label=zeilen_des_buckets[0]['bucket_label'],
            count=len(zeilen_des_buckets),
            netto=round(sum(mit_netto), 2) if mit_netto else None,
            ust=round(sum(mit_ust), 2) if mit_ust else None,
            brutto_ohne_netto=(
                round(sum(b['brutto'] or 0.0 for b in ohne_netto), 2) if ohne_netto else None
            ),
            count_ohne_netto=len(ohne_netto),
        ))
    zeilen.sort(key=lambda z: z.netto if z.netto is not None else (z.brutto_ohne_netto or 0.0),
                reverse=True)
    return zeilen


def _ust_vollstaendig(belege: list[dict]) -> bool:
    """Deckt die USt-Summe genau die Belege ab, für die sie ausgewiesen wird?

    ⛔ Die Frage bezieht sich auf die SUMMIERTE Menge, nicht auf alle gezählten Belege. Ein
    `betrag_unbekannt`-Beleg mit gesetztem USt-Betrag geht in keine Summe ein - ihn als
    "vollständig erfasst" zu führen, während die Belegzeile daneben 19,00 Euro zeigt, wäre
    genau der Widerspruch, den das Flag ausschliessen soll (Codex-Review 26.08.2026,
    Runde 4, P1).
    """
    return all(
        b['ust'] is not None and b['bucket'] != _BUCKET_BETRAG_UNBEKANNT
        for b in belege
    )


def _gruppe(belege: list[dict]) -> LueckeGruppe:
    """Summiert eine TEILMENGE, die das Aggregat nicht kennt (bearbeitbar / abgestimmt /
    nicht_schreibbar).

    ⛔ Für `gesamt` wird diese Funktion NICHT verwendet - dort gelten die Zahlen des Aggregats,
    Ziffer für Ziffer. `fetch_ausgang_luecke` rundet erst je Bucket und summiert dann die
    gerundeten Bucket-Werte; eine hier gebildete Gesamtsumme über alle Rohzeilen käme bei
    Nachkommabeträgen auf einen anderen Cent, und die USt-Summe schlösse die
    `betrag_unbekannt`-Belege ein, die das Aggregat bewusst draussen lässt (Codex-Review
    26.08.2026, P2). Die Route verspricht den Drilldown zu genau dieser Zahl - also nimmt sie
    die Zahl, statt eine eigene zu bilden.

    Für die Teilmengen gibt es keine Aggregat-Zahl. Sie werden roh summiert und einmal
    gerundet; ihre Summe kann deshalb um Cents von `gesamt` abweichen, und die Summe
    mehrerer Teilmengen-Beträge kann ebenso wenig exakt zu `gesamt` aufsummieren - NUR die
    Anzahl (`count`) tut das (Codex-Review 26.08.2026, Runde 5, Klarstellung). Die Seite
    addiert Geldbeträge über Teilmengen hinweg ohnehin nie - genau das ist der Zweck der
    getrennten Zeilen.
    """
    ohne_netto = [b for b in belege if b['netto'] is None]
    # ⛔ Über die je Bucket gerundeten Werte summieren, nicht über die Rohzeilen. Das Aggregat
    # rundet ebenso; eine einmalige Rundung über alle Zeilen ergäbe bei zwei Belegen à 0,004
    # in verschiedenen Buckets 0,01, während `gesamt` 0,00 meldet - zwei Kennzahlen über
    # dieselben zwei Belege (Codex-Review 26.08.2026, Runde 3, P2).
    zeilen = _muster(belege)
    return LueckeGruppe(
        count=len(belege),
        netto_belege=len(belege) - len(ohne_netto),
        netto_vollstaendig=not ohne_netto,
        netto=round(sum(z.netto for z in zeilen if z.netto is not None), 2),
        # ⛔ Über die je Bucket gerundeten USt-Werte, mit derselben Ausschlussregel - siehe
        # `_muster`. Kein COALESCE auf 0: ein fehlendes ust_amount ist keine ausgewiesene Null.
        #
        # ⛔ Die LEERE Menge ist etwas anderes als "kein Wert bekannt". Ihre Summe ist 0, und
        # zwar sicher - `fetch_ausgang_luecke` liefert für dasselbe Periodenfenster ebenfalls
        # 0. `None` hiesse "nicht erhoben" und bräche die Wertgleichheit genau im Leerpfad
        # (Codex-Review 26.08.2026, Runde 6, P2). `None` gilt nur für eine nicht-leere Menge,
        # aus der sich keine Summe bilden lässt.
        # ⛔ Der WERT folgt immer dem kanonischen Aggregat, auch wenn kein einziger USt-Betrag
        # bekannt ist: `fetch_ausgang_luecke` COALESCEt dort auf 0 und liefert 0.0. Gäbe die
        # Route hier `None` aus, liefen Kopfzahl und Aggregat genau in diesem zulässigen
        # NULL-Pfad auseinander (Codex-Review 26.08.2026, Runde 9, P2). Vor einer
        # Nullbehauptung schützt nicht der fehlende Wert, sondern `ust_vollstaendig` - die
        # Seite gibt die Zahl dann gar nicht erst aus.
        ust=round(sum(z.ust for z in zeilen if z.ust is not None), 2),
        ust_vollstaendig=_ust_vollstaendig(belege),
        count_ohne_netto=len(ohne_netto),
        brutto_ohne_netto=(
            round(sum(z.brutto_ohne_netto for z in zeilen if z.brutto_ohne_netto is not None), 2)
            if ohne_netto else None
        ),
    )


@router.get('/einnahmen-klaerung', response_model=EinnahmenKlaerungResponse)
async def get_einnahmen_klaerung(
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    quarter: Optional[int] = Query(default=None, ge=1, le=4),
    month: Optional[int] = Query(default=None, ge=1, le=12),
    lage: Literal['alle', 'bearbeitbar', 'fibu_abgestimmt', 'nicht_schreibbar'] = Query(
        default='alle'),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> EinnahmenKlaerungResponse:
    """Listet die offenen Ausgangsumsätze, die `fetch_ausgang_luecke` als Zahl meldet.

    Das Periodenfenster wird wie in `tax_report` genau einmal berechnet und identisch an
    Aggregat und Liste durchgereicht - sonst beschriebe die eine Sicht einen anderen Zeitraum
    als die andere.
    """
    try:
        window = period_window(year, quarter, month)
    except PeriodError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if (quarter is not None or month is not None) and year is None:
        raise HTTPException(status_code=422, detail='quarter/month erfordern year.')

    aggregat = await fetch_ausgang_luecke(v2_db, window)
    alle = await fetch_ausgang_luecke_belege(v2_db, window)
    # Ob ein Beleg für die Paketsperre zählt, misst die Liste der Sperre selbst (dasselbe
    # Fenster), keine kopierte Bedingung. Die Ausgangslücke bleibt unverändert, sie speist das
    # UStVA-Gate. Die Kennzeichnung ist Anzeige: gesperrt wird im UVA-Tab mit eigener Abfrage.
    in_sperre = {b['id'] for b in
                 (await fetch_unklassifizierte_ausgangsumsaetze(v2_db, window))['belege']}

    # ⛔ `bearbeitbar` ist NICHT mehr "alles, was kein abgestimmtes Jahr ist" - ein Beleg mit
    # österreichischer Warenherkunft ist ausserhalb der abgestimmten Jahre trotzdem nicht
    # schreibbar (Migration 098, `schreibbar`-Flag in `fetch_ausgang_luecke_belege`). Ohne die
    # dritte Gruppe `nicht_schreibbar` verschwände ein solcher Beleg kommentarlos aus jedem
    # gefilterten `lage`, während die Kennzahl "Bearbeitbar" ihn weiterhin als Arbeit zählte,
    # die tatsächlich aufgenommen werden kann.
    bearbeitbar = [b for b in alle if not b['fibu_abgestimmt'] and b['schreibbar']]
    nicht_schreibbar = [b for b in alle if not b['fibu_abgestimmt'] and not b['schreibbar']]
    abgestimmt = [b for b in alle if b['fibu_abgestimmt']]
    sichtbar = {
        'alle': alle, 'bearbeitbar': bearbeitbar, 'fibu_abgestimmt': abgestimmt,
        'nicht_schreibbar': nicht_schreibbar,
    }[lage]

    # ⛔ ALLE aktuellen Zahlen entstehen aus DERSELBEN Belegliste - auch `gesamt`. Zwei
    # getrennte Abfragen könnten verschiedene SQLite-Snapshots sehen, sobald während des
    # Requests ein Sync oder eine Klassifikation schreibt; `get_v2_db` öffnet für reine SELECTs
    # keine Lesetransaktion. Kopfzahlen und Zeilen stammten dann trotz identischer Filter aus
    # verschiedenen Beständen (Codex-Review 26.08.2026, Runde 5, P2). Aus einer Liste gebildet,
    # ist die Deckungsgleichheit eine Eigenschaft der Konstruktion statt einer Zusage.
    #
    # Dass die Zahlen mit dem kanonischen Aggregat übereinstimmen, ist damit nicht aufgegeben,
    # sondern wandert dorthin, wo es hingehört: `_muster` rundet je Bucket und schliesst
    # `betrag_unbekannt` von der USt aus, genau wie `fetch_ausgang_luecke`, und ein Test hält
    # die Gleichheit beider Sichten fest.
    return EinnahmenKlaerungResponse(
        regime_grenze=aggregat['regime_grenze'],
        fibu_jahre=sorted(FIBU_ABGESTIMMTE_JAHRE),
        gesamt=_gruppe(alle),
        bearbeitbar=_gruppe(bearbeitbar),
        fibu_abgestimmt=_gruppe(abgestimmt),
        nicht_schreibbar=_gruppe(nicht_schreibbar),
        # Aus dem Aggregat übernommen, nicht neu gezählt: die historische Lage hat dort ihre
        # Definition (vor der Regime-Grenze). Sie trägt keine USt-Angabe, und `None` sagt genau
        # das - eine 0.0 behauptete, es sei keine ausgewiesen.
        #
        # ⛔ `netto_vollstaendig=False`: die historische Query summiert `SUM(b.netto)` und
        # zählt Belege ohne Netto mit, ohne ihre Brutto-Materialität zu erheben. Die Zahl
        # beschreibt also nicht sicher alle gezählten Belege. Ohne dieses Feld läse die Seite
        # sie als vollständige Nettosumme (Codex-Review 26.08.2026, P2).
        # ⛔ Die historische Lage bleibt beim Aggregat - sie liegt vor der Regime-Grenze und
        # steht deshalb gar nicht in der Liste. `netto` entfällt, wenn dort kein einziger
        # Betrag bekannt ist: `COALESCE(SUM(b.netto), 0)` lieferte sonst eine 0, und die Seite
        # meldete "N Belege mit 0,00 Euro netto", obwohl überhaupt keiner beziffert ist
        # (Codex-Review 26.08.2026, Runde 5, P2).
        # ⛔ Alle Vollständigkeitsfelder werden gesetzt, keines bleibt auf dem Default. Sonst
        # meldete eine historische Lage mit `count=1, netto_belege=0` gleichzeitig
        # `count_ohne_netto=0` und `ust_vollstaendig=True` - zwei Angaben, die einander
        # widersprechen, und eine nicht erhobene USt, die als vollständig gilt
        # (Codex-Review 26.08.2026, Runde 7, P2).
        historisch=LueckeGruppe(
            count=aggregat['historisch']['count'],
            netto=aggregat['historisch']['netto'],
            netto_belege=aggregat['historisch']['netto_belege'],
            netto_vollstaendig=(
                aggregat['historisch']['netto_belege'] == aggregat['historisch']['count']
            ),
            count_ohne_netto=(
                aggregat['historisch']['count'] - aggregat['historisch']['netto_belege']
            ),
            # Die historische Query erhebt keine USt - `None` mit `ust_vollstaendig=False`
            # sagt genau das, statt eine leere Menge vorzutäuschen.
            ust=None,
            ust_vollstaendig=aggregat['historisch']['count'] == 0,
        ),
        muster=_muster(sichtbar),
        belege=[LueckeBeleg(**b, in_sperre=b['id'] in in_sperre) for b in sichtbar],
    )


class TaxRateOption(BaseModel):
    id: str
    label: str
    rate: float
    treatment: str
    country: Optional[str] = None


class KlassifizierenBody(BaseModel):
    tax_rate_id: str


class KlassifizierenResult(BaseModel):
    id: str
    tax_rate_id: str


async def _lade_bearbeitbaren_beleg(v2_db: aiosqlite.Connection, beleg_id: str) -> dict:
    """404, wenn der Beleg keine offene Ausgangslücke mehr ist; 409, wenn er in einem gegen
    Konto 240 abgestimmten Jahr liegt - unabhängig davon, was das Frontend anzeigt."""
    beleg = await fetch_ausgang_luecke_beleg_fuer_schreiben(v2_db, beleg_id)
    if beleg is None:
        raise HTTPException(
            status_code=404,
            detail='Beleg nicht gefunden, storniert oder bereits klassifiziert.')
    if beleg['jahr'] in FIBU_ABGESTIMMTE_JAHRE:
        raise HTTPException(
            status_code=409,
            detail=f"Jahr {beleg['jahr']} ist gegen Konto 240 abgestimmt - keine Änderung "
                   "ohne ausdrückliche Freigabe durch den Nutzer.")
    return beleg


@router.get('/einnahmen-klaerung/{beleg_id}/tax-rate-optionen', response_model=list[TaxRateOption])
async def get_tax_rate_optionen(
    beleg_id: str, v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> list[TaxRateOption]:
    """Zulässige tax_rate-Kandidaten für genau diesen Beleg - siehe
    `fetch_tax_rate_kandidaten`. Dieselbe Menge, die `klassifiziere_beleg` unten als einzig
    gültige Auswahl akzeptiert."""
    beleg = await _lade_bearbeitbaren_beleg(v2_db, beleg_id)
    kandidaten = await fetch_tax_rate_kandidaten(v2_db, beleg['land'], beleg['datum'])
    return [TaxRateOption(**k) for k in kandidaten]


@router.post('/einnahmen-klaerung/{beleg_id}/klassifizieren', response_model=KlassifizierenResult)
async def klassifiziere_beleg(
    beleg_id: str, body: KlassifizierenBody,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> KlassifizierenResult:
    """Ordnet EINEN bearbeitbaren Beleg einem tax_rate zu - die einzige Schreibaktion dieses
    Moduls. `tax_rate_id` muss aus `fetch_tax_rate_kandidaten` stammen (serverseitig geprüft,
    das Frontend kann die Auswahl nicht erzwingen); jede Änderung geht ins `audit_log`
    (ADR-015, Nachvollziehbarkeit statt Schreibsperre)."""
    beleg = await _lade_bearbeitbaren_beleg(v2_db, beleg_id)
    kandidaten = await fetch_tax_rate_kandidaten(v2_db, beleg['land'], beleg['datum'])
    if body.tax_rate_id not in {k['id'] for k in kandidaten}:
        raise HTTPException(
            status_code=400,
            detail='tax_rate_id ist für diesen Beleg keine zulässige Option.')

    # ⛔ Der Lade-Check oben ist read-then-write - zwischen ihm und diesem UPDATE kann ein
    # WooCommerce-Sync das Jahr, das Kundenland, Beträge oder die Warenherkunft ändern, oder
    # ein zweiter Request denselben Beleg klassifizieren. Alle sicherheitskritischen
    # Bedingungen stehen deshalb IM UPDATE selbst, atomar - `ausgang_luecke_schreibbar_exists_sql`
    # re-deriviert die VOLLE Definition der schreibbaren Ausgangslücke (nicht nur die
    # Basis-Bedingungen) aus dem AKTUELLEN Stand, `tax_rate_kandidat_exists_sql` ebenso die
    # tax_rate_id-Gültigkeit. `rowcount != 1` heisst "der Zustand hat sich zwischen Prüfung
    # und Schreiben geändert" und wird als Konflikt gemeldet statt stillschweigend zu
    # schreiben oder zu schweigen (Codex-Review 26.08.2026, Runde 1-3, P1/P2 - der atomare
    # Guard prüfte zunächst nur Jahr/Idempotenz/Storno/Ledger, dann zusätzlich die
    # tax_rate_id-Gültigkeit gegen Land/Datum, jetzt zusätzlich die volle Betrags-/USt-IdNr.-
    # Materialität und die AT-Herkunft-Sperre - dieselbe Menge wie der Loader, nicht mehr
    # und nicht weniger).
    jahr_ph = ','.join('?' for _ in FIBU_ABGESTIMMTE_JAHRE)
    regime_grenze = await fetch_regime_grenze(v2_db)
    schreibbar_sql, schreibbar_params = ausgang_luecke_schreibbar_exists_sql(regime_grenze)
    kandidat_exists_sql, kandidat_exists_params = tax_rate_kandidat_exists_sql()
    try:
        cur = await v2_db.execute(
            f"""UPDATE belegtransaktion
                   SET tax_rate_id = ?
                 WHERE id = ?
                   AND year NOT IN ({jahr_ph})
                   AND {schreibbar_sql}
                   AND {kandidat_exists_sql}""",
            (body.tax_rate_id, beleg_id, *FIBU_ABGESTIMMTE_JAHRE,
             *schreibbar_params, body.tax_rate_id, *kandidat_exists_params))
    except aiosqlite.IntegrityError:
        # ⛔ Fangnetz für Migration 098 (belegtransaktion_keine_doppelte_steuerwahrheit):
        # der Trigger gilt "auch für Code, den es noch nicht gibt" - der Ausschluss oben und
        # der Loader schliessen shipment_origin='AT' bereits aus, dieser Fang bleibt trotzdem
        # bestehen, statt einen ungefangenen 500er zu riskieren, falls sich die Ausschluss-
        # Bedingung je von der Trigger-Bedingung entfernt (Codex-Review 26.08.2026, Runde 2, P2).
        raise HTTPException(
            status_code=409,
            detail='Beleg widerspricht einer Datenintegritäts-Regel (z.B. doppelte '
                   'Steuerwahrheit) - bitte neu laden.')
    if cur.rowcount != 1:
        raise HTTPException(
            status_code=409,
            detail='Beleg hat sich zwischen Prüfung und Speichern verändert (Jahr, '
                   'Land, Beträge, Klassifikation oder Ledger) - bitte neu laden.')

    await append_audit(
        v2_db,
        entity_type='belegtransaktion',
        entity_id=beleg_id,
        action='update',
        before={'tax_rate_id': None},
        after={'tax_rate_id': body.tax_rate_id},
        reason='Manuelle Einordnung über die Einnahmen-Klärung')
    return KlassifizierenResult(id=beleg_id, tax_rate_id=body.tax_rate_id)
