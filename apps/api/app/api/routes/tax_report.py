from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import List, Optional
import aiosqlite

from app.core.database import get_v2_db
from app.repositories.tax_report_repo import (
    PeriodError,
    period_window,
    fetch_tax_classification,
    fetch_oss_by_country,
    fetch_vorsteuer_kz66,
    fetch_ustva_kennzahlen,
    fetch_ausgang_luecke,
    fetch_vat_ledger_view,
    fetch_belegliste,
    fetch_vorsteuer_belegliste,
)
from app.repositories.datev_abgleich_repo import fetch_datev_abgleich
from app.repositories.tax_package_bundle_repo import prüfe_offene_punkte

router = APIRouter(tags=['tax-report'])


class TreatmentItem(BaseModel):
    treatment: str
    label: str
    count: int
    netto_sum: float
    ust_sum: float


class OpenReasonItem(BaseModel):
    key: str
    label: str
    count: int


class VorsteuerPart(BaseModel):
    count: int
    vst_sum: float


class VorsteuerReview(BaseModel):
    count: int
    ust_sum: float


class VorsteuerDublette(BaseModel):
    count: int


class Vorsteuer(BaseModel):
    inland: VorsteuerPart
    reverse_charge_13b: VorsteuerPart
    review_auslands_ust: VorsteuerReview
    kz66_total: float
    # Unsicherheits-Töpfe aus fetch_vorsteuer_kz66, auf denen die Paketsperre beruht.
    # Deklariert, damit die Antwort sie nicht stillschweigend verwirft.
    land_unbekannt: Optional[VorsteuerPart] = None
    prüfvorbehalt: Optional[VorsteuerReview] = None
    fremdquelle_ust: Optional[VorsteuerReview] = None
    quellen_dublette: Optional[VorsteuerDublette] = None


class UstvaAusgangItem(BaseModel):
    kz_base: Optional[str]
    kz_tax: Optional[str]
    label: str
    kategorie: str
    count: int
    bemessung: float
    steuer: float
    ust_gebucht: float
    in_zahllast: bool


class UstvaOss(BaseModel):
    count: int
    bemessung: float
    ust_bestimmungsland: float
    kz: str


class UstvaSummen(BaseModel):
    ausgangs_ust: float
    vorsteuer_kz66: float
    vorsteuer_kz67: float = 0.0
    igerwerb_vorsteuer_kz61: float
    vorsteuer_total: float
    zahllast: float


class Ustva(BaseModel):
    ausgang: List[UstvaAusgangItem]
    oss: UstvaOss
    summen: UstvaSummen


class AusgangLueckeHistorisch(BaseModel):
    count: int
    netto: float


class AusgangLueckeMuster(BaseModel):
    key: str
    label: str
    count: int
    netto: float
    ust: float


class AusgangLueckeUnbekannt(BaseModel):
    count: int
    brutto: float


class AusgangLueckeAktuell(BaseModel):
    count: int
    netto: float
    ust: float
    by_muster: List[AusgangLueckeMuster]
    betrag_unbekannt: AusgangLueckeUnbekannt


class AusgangLuecke(BaseModel):
    regime_grenze: str
    historisch: AusgangLueckeHistorisch
    aktuell: AusgangLueckeAktuell


class Period(BaseModel):
    """Spiegelt den angewandten Periodenfilter zurueck. scoped=False -> all-time
    (keine Periodenangabe), dann sind year/quarter/month/von/bis None."""
    scoped: bool
    year: Optional[int]
    quarter: Optional[int]
    month: Optional[int]
    von: Optional[str]
    bis: Optional[str]


class SperrGrundAntwort(BaseModel):
    """Ein Grund der Sperre mit festem Schlüssel `art`; `periode` ('JJJJ-MM') nur bei
    Klärungspunkten, `in_einnahmen_klaerung` nur bei Ausgangsgründen."""
    art: str
    text: str
    periode: Optional[str] = None
    in_einnahmen_klaerung: Optional[bool] = None


class SperrbefundAntwort(BaseModel):
    """Befund der Paketsperre (prüfe_offene_punkte) für das angefragte Fenster - dieselbe
    Regel, die den Paketbau mit 409 stoppt. None ohne Fenster (all-time). `gruende` trägt
    dieselben Sätze wie `zeilen`, je mit Art für die Behebung."""
    offen: int
    nicht_bestimmt: int
    gesperrt: bool
    zeilen: List[str]
    gruende: List[SperrGrundAntwort] = []


class OssByCountryItem(BaseModel):
    land: str
    bemessung_eur: float
    ust_bestimmungsland_eur: float
    anzahl_belege: int


class TaxClassificationResponse(BaseModel):
    period: Period
    total: int
    classified: int
    unclassified: int
    cancelled: int
    coverage_pct: float
    by_treatment: List[TreatmentItem]
    by_open_reason: List[OpenReasonItem]
    vorsteuer: Vorsteuer
    ustva: Ustva
    ausgang_luecke: AusgangLuecke
    oss_by_country: List[OssByCountryItem] = []
    sperrbefund: Optional[SperrbefundAntwort] = None


class BelegItem(BaseModel):
    id: str
    date: str
    invoice_number: Optional[str]
    customer_name: Optional[str]
    customer_land: Optional[str]
    netto: Optional[float]
    ust_amount: Optional[float]
    brutto: Optional[float]
    treatment: Optional[str]
    kz: Optional[str]
    kategorie: Optional[str]
    in_zahllast: bool
    status: str
    status_label: str
    datev_konto: Optional[str]
    datev_konto_name: Optional[str]
    datev_gegenkonto: Optional[str]
    datev_bu_schluessel: Optional[str]
    datev_kontierungsstatus: str
    ledger_jurisdiction: Optional[str]
    beleg_path: Optional[str]
    external_id: Optional[str]
    source: Optional[str]
    shipment_origin: Optional[str]
    description: Optional[str]


class BeleglisteStatus(BaseModel):
    status: str
    label: str
    count: int
    netto: float
    ust: float


class BeleglisteSummary(BaseModel):
    total: int
    by_status: List[BeleglisteStatus]


class BeleglisteResponse(BaseModel):
    period: Period
    belege: List[BelegItem]
    summary: BeleglisteSummary


@router.get('/tax-report/belegliste', response_model=BeleglisteResponse)
async def get_belegliste(
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
    year: Optional[int] = Query(None, description='Jahr (z.B. 2025). Ohne year: all-time.'),
    quarter: Optional[int] = Query(None, ge=1, le=4, description='Quartal 1-4 (mit year)'),
    month: Optional[int] = Query(None, ge=1, le=12, description='Monat 1-12 (mit year)'),
) -> BeleglisteResponse:
    """Periodengefilterte Einzelbelege der Ausgangsumsaetze (income) mit ehrlicher
    Status-Kennzeichnung (de_ustva/oss/at_ledger/offen). Gleiche Perioden-Wahrheit wie
    /tax-report/classification (period_window) - die KZ je Beleg ist exakt die, die dort
    aggregiert wird. Periode optional: all-time/Jahr ebenso wie Quartal/Monat."""
    try:
        window = period_window(year, quarter, month)
    except PeriodError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if (quarter is not None or month is not None) and year is None:
        raise HTTPException(status_code=422, detail='quarter/month erfordern year.')

    data = await fetch_belegliste(v2_db, window)
    data['period'] = {
        'scoped': window is not None,
        'year': year, 'quarter': quarter, 'month': month,
        'von': window[0] if window else None,
        'bis': window[1] if window else None,
    }
    return BeleglisteResponse(**data)


class VorsteuerBelegItem(BaseModel):
    id: str
    date: str
    invoice_number: Optional[str]
    vendor_name: Optional[str]
    vendor_land: Optional[str]
    netto: Optional[float]
    ust_amount: Optional[float]
    brutto: Optional[float]
    rate: Optional[float]
    biz_share: float
    vorsteuer_gewichtet: float
    vorsteuer_voll: float
    lieferantenland_unbekannt: Optional[bool] = None
    status: str
    status_label: str
    kz: Optional[str]
    datev_konto: Optional[str]
    datev_konto_name: Optional[str]
    datev_gegenkonto: Optional[str]
    datev_bu_schluessel: Optional[str]
    datev_kontierungsstatus: str
    beleg_path: Optional[str]
    external_id: Optional[str]
    source: Optional[str]
    description: Optional[str]


class VorsteuerBeleglisteStatus(BaseModel):
    status: str
    label: str
    count: int
    vorsteuer_gewichtet: float
    vorsteuer_voll: float
    ust_betroffen: float


class VorsteuerBeleglisteSummary(BaseModel):
    total: int
    by_status: List[VorsteuerBeleglisteStatus]
    kz66_total: float
    igerwerb_vorsteuer_kz61: float


class VorsteuerBeleglisteResponse(BaseModel):
    period: Period
    belege: List[VorsteuerBelegItem]
    summary: VorsteuerBeleglisteSummary


@router.get('/tax-report/vorsteuer-belegliste', response_model=VorsteuerBeleglisteResponse)
async def get_vorsteuer_belegliste(
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
    year: Optional[int] = Query(None, description='Jahr (z.B. 2025). Ohne year: all-time.'),
    quarter: Optional[int] = Query(None, ge=1, le=4, description='Quartal 1-4 (mit year)'),
    month: Optional[int] = Query(None, ge=1, le=12, description='Monat 1-12 (mit year)'),
) -> VorsteuerBeleglisteResponse:
    """Periodengefilterte Einzelbelege der abziehbaren Vorsteuer (KZ 66 / KZ 61) mit ehrlicher
    Status-Kennzeichnung (vorsteuer_inland/reverse_charge_13b/igerwerb_kz61/review_auslands_ust/
    privat_ausgeschlossen). Gleiche Perioden-Wahrheit und Toepfe wie fetch_vorsteuer_kz66 -
    summary.kz66_total ist exakt der Vorsteuer-Wert (KZ 66) von /tax-report/classification.
    Periode optional: all-time/Jahr ebenso wie Quartal/Monat."""
    try:
        window = period_window(year, quarter, month)
    except PeriodError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if (quarter is not None or month is not None) and year is None:
        raise HTTPException(status_code=422, detail='quarter/month erfordern year.')

    data = await fetch_vorsteuer_belegliste(v2_db, window)
    data['period'] = {
        'scoped': window is not None,
        'year': year, 'quarter': quarter, 'month': month,
        'von': window[0] if window else None,
        'bis': window[1] if window else None,
    }
    return VorsteuerBeleglisteResponse(**data)


@router.get('/reports/vat-ledger')
async def get_vat_ledger(
    db: aiosqlite.Connection = Depends(get_v2_db),
    year: Optional[int] = Query(None, description='Jahr (z.B. 2025). Ohne year: all-time.'),
    quarter: Optional[int] = Query(None, ge=1, le=4, description='Quartal 1-4 (mit year)'),
    month: Optional[int] = Query(None, ge=1, le=12, description='Monat 1-12 (mit year)'),
):
    # Gleiche Perioden-Wahrheit wie die Klassifikations-Route: Fenster einmal berechnen.
    try:
        window = period_window(year, quarter, month)
    except PeriodError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if (quarter is not None or month is not None) and year is None:
        raise HTTPException(status_code=422, detail='quarter/month erfordern year.')
    return await fetch_vat_ledger_view(db, window)


@router.get('/tax-report/classification', response_model=TaxClassificationResponse)
async def get_tax_classification(
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
    year: Optional[int] = Query(None, description='Jahr (z.B. 2025). Ohne year: all-time.'),
    quarter: Optional[int] = Query(None, ge=1, le=4, description='Quartal 1-4 (mit year)'),
    month: Optional[int] = Query(None, ge=1, le=12, description='Monat 1-12 (mit year)'),
) -> TaxClassificationResponse:
    # DIE EINE Perioden-Wahrheit: Fenster einmal berechnen, identisch durchreichen.
    try:
        window = period_window(year, quarter, month)
    except PeriodError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if (quarter is not None or month is not None) and year is None:
        raise HTTPException(status_code=422, detail='quarter/month erfordern year.')

    data = await fetch_tax_classification(v2_db, window)
    vorsteuer = await fetch_vorsteuer_kz66(v2_db, window)
    data['vorsteuer'] = vorsteuer
    data['ustva'] = await fetch_ustva_kennzahlen(
        v2_db, vorsteuer['kz66_total'], window,
        kz67_total=vorsteuer.get('kz67_total', 0.0))
    data['ausgang_luecke'] = await fetch_ausgang_luecke(v2_db, window)
    data['oss_by_country'] = await fetch_oss_by_country(v2_db, window)
    # Paketsperre für dasselbe Fenster mitliefern: das Cockpit darf nur "einreichbar" zeigen,
    # wenn der Paketbau nicht gesperrt wäre. Ohne Fenster (all-time) gibt es kein Paket.
    if window is not None:
        befund = await prüfe_offene_punkte(v2_db, window)
        data['sperrbefund'] = {
            'offen': befund.offen,
            'nicht_bestimmt': befund.nicht_bestimmt,
            'gesperrt': befund.gesperrt,
            'zeilen': list(befund.zeilen),
            'gruende': [{'art': g.art, 'text': g.text, 'periode': g.periode,
                         'in_einnahmen_klaerung': g.in_einnahmen_klaerung}
                        for g in befund.gruende],
        }
    data['period'] = {
        'scoped': window is not None,
        'year': year, 'quarter': quarter, 'month': month,
        'von': window[0] if window else None,
        'bis': window[1] if window else None,
    }
    return TaxClassificationResponse(**data)


# ---------------------------------------------------------------------------
# DATEV-Soll-Ist-Abgleich (read-only Report) - welche App-Belege fehlen in DATEV?
# ---------------------------------------------------------------------------

class DatevAbgleichSummary(BaseModel):
    in_datev: int
    wahrscheinlich: int
    fehlt: int
    total: int


class DatevAbgleichFehltItem(BaseModel):
    id: str
    invoice_number: Optional[str]
    brutto: Optional[float]
    date: Optional[str]
    classification: str
    source: Optional[str]
    description: Optional[str]
    has_beleg: bool


class DatevAbgleichResponse(BaseModel):
    year: int
    month: int
    summary: DatevAbgleichSummary
    fehlt_items: List[DatevAbgleichFehltItem]
    datev_rows_total: int
    datev_rows_ohne_betrag: int


@router.get('/tax-report/datev-abgleich', response_model=DatevAbgleichResponse)
async def get_datev_abgleich(
    year: int = Query(..., description='Jahr des Steuerpaket-Monats (z.B. 2026)'),
    month: int = Query(..., ge=1, le=12, description='Monat 1-12 des Steuerpaket-Monats'),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DatevAbgleichResponse:
    """Read-only Soll-Ist: belegpflichtige App-Belege (rechnungseingang/-ausgang) des Monats
    gegen die importierte DATEV-Belegliste. Drei Eimer (in_datev / wahrscheinlich / fehlt) -
    nur 'fehlt' ist eine Aktionsliste (Kandidaten, kein Urteil). Keine Persistenz."""
    result = await fetch_datev_abgleich(v2_db, year, month)
    return DatevAbgleichResponse(
        year=year,
        month=month,
        summary=DatevAbgleichSummary(
            in_datev=result.summary.in_datev,
            wahrscheinlich=result.summary.wahrscheinlich,
            fehlt=result.summary.fehlt,
            total=result.summary.total,
        ),
        fehlt_items=[
            DatevAbgleichFehltItem(
                id=it.id,
                invoice_number=it.invoice_number,
                brutto=it.brutto,
                date=it.date,
                classification=it.classification,
                source=it.source,
                description=it.description,
                has_beleg=it.has_beleg,
            )
            for it in result.fehlt_items
        ],
        datev_rows_total=result.datev_rows_total,
        datev_rows_ohne_betrag=result.datev_rows_ohne_betrag,
    )
