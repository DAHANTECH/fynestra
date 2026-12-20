import re
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from typing import List, Optional
import aiosqlite

from app.core.database import get_v2_db
from app.repositories.invoice_repo import (
    fetch_invoices,
    fetch_invoice_by_id,
    fetch_next_invoice_number,
    fetch_invoice_product_options,
    fetch_woocommerce_revenue_summary,
    create_invoice,
    update_invoice,
    update_payment_status,
    cancel_invoice,
    delete_invoice,
    PositionInput,
    _ALLOWED_STATUSES,
)
from app.repositories.customer_repo import fetch_customer_by_id
from app.repositories.eigene_rechnung_repo import ist_eigene_nummer, ist_eigene_rechnung
from app.services.eigene_rechnung_export import schreibe_export_sicher
from app.repositories.company_profile_repo import fetch_company_profile
from app.services.zugferd import (
    build_zugferd_xml,
    ZugferdInvoice, ZugferdSeller, ZugferdBuyer, ZugferdLine,
)
from app.services.invoice_delivery import (
    build_email_draft,
    build_invoice_pdf,
    build_payment_options,
    default_mail_body,
    default_mail_subject,
    safe_einvoice_filename,
    safe_invoice_filename,
)

router = APIRouter(tags=['invoices'])


# -----------------------------------------------------------------------
# Response-Modelle
# -----------------------------------------------------------------------

class InvoicePositionOut(BaseModel):
    id: str
    position_nr: int
    description: str
    quantity: float
    unit_price_netto: float
    ust_rate: float
    total_netto: float
    total_brutto: float


class InvoiceRowOut(BaseModel):
    id: str
    invoice_number: Optional[str] = None
    customer_id: str
    customer_name: str
    date: str
    month: int
    year: int
    brutto: float
    netto: float
    ust_amount: float
    ust_rate: float
    payment_status: str
    bezahlt_am: Optional[str] = None
    description: Optional[str] = None
    notes: Optional[str] = None
    is_cancelled: bool = False
    created_at: str
    # Eigene Rechnung mit Stornorechnung (Original oder Gegenbeleg); der Beleg selbst bleibt unverändert.
    storno_paar: bool = False
    export_hinweis: Optional[str] = None


class InvoiceDetailOut(InvoiceRowOut):
    positions: List[InvoicePositionOut] = []


class NextNumberOut(BaseModel):
    suggestion: str


class PaymentStatusBody(BaseModel):
    status: str = Field(..., description='open | paid | overdue | unknown')
    paid_on: Optional[str] = None

    @field_validator('paid_on')
    @classmethod
    def validate_paid_on(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
            raise ValueError('Zahlungsdatum muss das Format JJJJ-MM-TT haben.')
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            raise ValueError('Ungültiges Zahlungsdatum.') from None
        if parsed > date.today():
            raise ValueError('Zahlungsdatum darf nicht in der Zukunft liegen.')
        return value


class CancelInvoiceBody(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=500)


class PaymentOptionOut(BaseModel):
    kind: str
    label: str
    subtitle: str
    payload: Optional[str] = None
    url: Optional[str] = None
    enabled: bool
    warning: Optional[str] = None


class InvoicePaymentOptionsOut(BaseModel):
    invoice_id: str
    invoice_number: str
    amount: float
    currency: str = 'EUR'
    options: List[PaymentOptionOut]


class InvoiceEmailDraftDefaultsOut(BaseModel):
    to_email: Optional[str] = None
    subject: str
    body: str
    filename: str
    e_invoice_filename: str


class RevenueMonthSummaryOut(BaseModel):
    month: int
    brutto: float
    netto: float
    ust_amount: float
    orders: int
    quantity: float


class RevenueProductSummaryOut(BaseModel):
    label: str
    quantity: float
    brutto: float
    netto: float
    orders: int


class InvoiceProductOptionOut(BaseModel):
    id: str
    name: str
    sku: Optional[str] = None
    unit: str
    default_price_netto: float
    ust_rate: float


class WooCommerceRevenueSummaryOut(BaseModel):
    year: int
    source: str
    total_brutto: float
    total_netto: float
    total_ust_amount: float
    total_orders: int
    total_quantity: float
    months: List[RevenueMonthSummaryOut]
    products: List[RevenueProductSummaryOut]
    monthly_products: dict[int, List[RevenueProductSummaryOut]]


# -----------------------------------------------------------------------
# Request-Modell
# -----------------------------------------------------------------------

class PositionIn(BaseModel):
    description: str = Field(..., min_length=1, max_length=500)
    quantity: float = Field(..., gt=0)
    unit_price_netto: float = Field(..., ge=0)
    ust_rate: float = Field(..., ge=0, le=1)


class InvoiceCreateBody(BaseModel):
    customer_id: str
    date: str              # ISO 8601 YYYY-MM-DD
    invoice_number: Optional[str] = None
    description: Optional[str] = None
    notes: Optional[str] = None
    positions: List[PositionIn] = Field(..., min_length=1, max_length=50)


class InvoiceEmailDraftBody(BaseModel):
    to_email: str = Field(..., min_length=3, max_length=320)
    subject: str = Field(..., min_length=1, max_length=300)
    body: str = Field(..., min_length=1, max_length=12000)


def _zugferd_tax_category(notes: Optional[str], ust_rate: float) -> Optional[str]:
    if ust_rate != 0:
        return None
    normalized = (notes or '').lower()
    if 'reverse-charge' in normalized or 'steuerschuldnerschaft' in normalized:
        return 'AE'
    if 'drittland' in normalized or 'exportvorgang' in normalized or 'ausfuhr' in normalized:
        return 'G'
    return None


def _validate_zugferd_tax_context(tax_category: Optional[str], buyer_ust_idnr: Optional[str]) -> None:
    if tax_category == 'AE' and not (buyer_ust_idnr or '').strip():
        raise HTTPException(
            status_code=422,
            detail='ZUGFeRD Reverse-Charge erfordert eine Käufer-USt-IdNr.',
        )


def _zugferd_invoice_date(raw_date: str) -> str:
    match = re.search(r'\d{4}-\d{2}-\d{2}', raw_date or '')
    if not match:
        raise HTTPException(status_code=422, detail='ZUGFeRD erfordert ein gültiges Rechnungsdatum.')
    return match.group(0)


async def _build_zugferd_xml_for_invoice(
    db: aiosqlite.Connection,
    detail,
) -> bytes:
    if not detail.positions:
        raise HTTPException(status_code=422, detail='ZUGFeRD erfordert mindestens eine Rechnungsposition.')

    try:
        profile_dict = await fetch_company_profile(db)
        buyer = await fetch_customer_by_id(db, detail.customer_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    p = profile_dict or {}
    seller = ZugferdSeller(
        name=p.get('company_name') or 'Unbekannt',
        strasse=p.get('strasse'),
        plz=p.get('plz'),
        ort=p.get('ort'),
        land=p.get('land') or 'DE',
        ust_idnr=p.get('ust_idnr'),
        st_nr_de=p.get('st_nr_de'),
    )
    zugferd_buyer = ZugferdBuyer(
        name=buyer.name if buyer else detail.customer_name,
        strasse=buyer.strasse if buyer else None,
        plz=buyer.plz if buyer else None,
        ort=buyer.ort if buyer else None,
        land=buyer.land if buyer else None,
        ust_idnr=buyer.ust_idnr if buyer else None,
    )
    lines = []
    for pos in detail.positions:
        tax_category = _zugferd_tax_category(detail.notes, pos.ust_rate)
        _validate_zugferd_tax_context(tax_category, buyer.ust_idnr if buyer else None)
        lines.append(ZugferdLine(
            line_id=pos.position_nr,
            description=pos.description,
            quantity=pos.quantity,
            unit_price_netto=pos.unit_price_netto,
            ust_rate=pos.ust_rate,
            total_netto=pos.total_netto,
            tax_category=tax_category,
        ))

    zugferd_invoice = ZugferdInvoice(
        invoice_number=detail.invoice_number or detail.id,
        invoice_date=_zugferd_invoice_date(detail.date),
        currency=detail.currency if hasattr(detail, 'currency') else 'EUR',
        netto=detail.netto,
        ust_amount=detail.ust_amount,
        brutto=detail.brutto,
        seller=seller,
        buyer=zugferd_buyer,
        lines=lines,
        notes=detail.notes,
    )

    try:
        return build_zugferd_xml(zugferd_invoice)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


async def _keine_eigene_rechnung(db: aiosqlite.Connection, invoice_id: str) -> None:
    """Eigene Rechnungen (Nummernkreis FYR) sind unveränderlich; Korrektur nur per Storno."""
    if await ist_eigene_rechnung(db, invoice_id):
        raise HTTPException(
            status_code=409,
            detail='Finalisierte eigene Rechnung: unveränderlich, Korrektur nur als Stornorechnung.',
        )


async def _keine_eigene_ausgabe(db: aiosqlite.Connection, invoice_id: str) -> None:
    """PDF, E-Rechnung und Versand eigener Rechnungen nur aus dem gespeicherten Rechnungsinhalt."""
    if await ist_eigene_rechnung(db, invoice_id):
        raise HTTPException(
            status_code=409,
            detail=f'Eigene Rechnung: Dokumente unter /api/eigene-rechnungen/{invoice_id}/.',
        )


def _keine_eigene_nummer(invoice_number: Optional[str]) -> None:
    if ist_eigene_nummer(invoice_number):
        raise HTTPException(
            status_code=422,
            detail='Nummern FYR-… vergibt nur das Finalisieren eigener Rechnungen.',
        )


# -----------------------------------------------------------------------
# Endpoints
# -----------------------------------------------------------------------

@router.get('/invoices', response_model=List[InvoiceRowOut])
async def list_invoices(
    year:        Optional[int] = Query(default=None, ge=2000, le=2100),
    customer_id: Optional[str] = Query(default=None),
    state:       str           = Query(default='active', description='active | cancelled | all'),
    limit:       int           = Query(default=500, ge=1, le=2000),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> List[InvoiceRowOut]:
    if state not in ('active', 'cancelled', 'all'):
        raise HTTPException(status_code=422, detail='Ungueltiger Filter. Erlaubt: active, cancelled, all.')
    try:
        rows = await fetch_invoices(db, year=year, customer_id=customer_id, state=state, limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return [InvoiceRowOut(**vars(r)) for r in rows]


@router.get('/invoices/next-number', response_model=NextNumberOut)
async def next_invoice_number(
    year: int = Query(..., ge=2000, le=2100),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> NextNumberOut:
    try:
        suggestion = await fetch_next_invoice_number(db, year=year)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return NextNumberOut(suggestion=suggestion)


@router.get('/invoices/woocommerce-summary', response_model=WooCommerceRevenueSummaryOut)
async def get_woocommerce_revenue_summary(
    year: int = Query(..., ge=2000, le=2100),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> WooCommerceRevenueSummaryOut:
    try:
        summary = await fetch_woocommerce_revenue_summary(db, year=year)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return WooCommerceRevenueSummaryOut(
        year=summary.year,
        source=summary.source,
        total_brutto=summary.total_brutto,
        total_netto=summary.total_netto,
        total_ust_amount=summary.total_ust_amount,
        total_orders=summary.total_orders,
        total_quantity=summary.total_quantity,
        months=[RevenueMonthSummaryOut(**vars(row)) for row in summary.months],
        products=[RevenueProductSummaryOut(**vars(row)) for row in summary.products],
        monthly_products={
            month: [RevenueProductSummaryOut(**vars(row)) for row in products]
            for month, products in summary.monthly_products.items()
        },
    )


@router.get('/invoices/products', response_model=List[InvoiceProductOptionOut])
async def list_invoice_products(
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> List[InvoiceProductOptionOut]:
    try:
        products = await fetch_invoice_product_options(db)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return [InvoiceProductOptionOut(**vars(product)) for product in products]


@router.get('/invoices/{invoice_id}', response_model=InvoiceDetailOut)
async def get_invoice(
    invoice_id: str,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> InvoiceDetailOut:
    try:
        detail = await fetch_invoice_by_id(db, invoice_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if detail is None:
        raise HTTPException(status_code=404, detail='Rechnung nicht gefunden.')
    pos_out = [InvoicePositionOut(**vars(p)) for p in detail.positions]
    row_data = {k: v for k, v in vars(detail).items() if k != 'positions'}
    return InvoiceDetailOut(**row_data, positions=pos_out)


async def _delivery_context(db: aiosqlite.Connection, invoice_id: str):
    try:
        detail = await fetch_invoice_by_id(db, invoice_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if detail is None:
        raise HTTPException(status_code=404, detail='Rechnung nicht gefunden.')
    if not detail.positions:
        raise HTTPException(status_code=422, detail='Rechnung erfordert mindestens eine Position.')
    try:
        profile = await fetch_company_profile(db)
        profile = await _profile_with_payment_fallback(db, profile)
        customer = await fetch_customer_by_id(db, detail.customer_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return detail, profile, customer


async def _profile_with_payment_fallback(db: aiosqlite.Connection, profile: dict | None) -> dict | None:
    """Rechnungen verwenden ausschließlich die hinterlegten Zahlungsdaten."""
    return dict(profile or {})


@router.get('/invoices/{invoice_id}/payment-options', response_model=InvoicePaymentOptionsOut)
async def get_invoice_payment_options(
    invoice_id: str,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> InvoicePaymentOptionsOut:
    detail, profile, _customer = await _delivery_context(db, invoice_id)
    options = build_payment_options(profile, detail)
    return InvoicePaymentOptionsOut(
        invoice_id=detail.id,
        invoice_number=detail.invoice_number or detail.id,
        amount=detail.brutto,
        options=[PaymentOptionOut(**vars(o)) for o in options],
    )


@router.get('/invoices/{invoice_id}/email-draft-defaults', response_model=InvoiceEmailDraftDefaultsOut)
async def get_invoice_email_draft_defaults(
    invoice_id: str,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> InvoiceEmailDraftDefaultsOut:
    detail, profile, customer = await _delivery_context(db, invoice_id)
    return InvoiceEmailDraftDefaultsOut(
        to_email=customer.email if customer else None,
        subject=default_mail_subject(detail, profile),
        body=default_mail_body(detail, profile),
        filename=safe_invoice_filename(detail, 'pdf'),
        e_invoice_filename=safe_einvoice_filename(detail),
    )


@router.get('/invoices/{invoice_id}/pdf')
async def get_invoice_pdf(
    invoice_id: str,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> Response:
    await _keine_eigene_ausgabe(db, invoice_id)
    detail, profile, customer = await _delivery_context(db, invoice_id)
    try:
        pdf_bytes = build_invoice_pdf(detail, profile, customer)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    filename = safe_invoice_filename(detail, 'pdf')
    return Response(
        content=pdf_bytes,
        media_type='application/pdf',
        headers={'Content-Disposition': f'inline; filename="{filename}"'},
    )


@router.post('/invoices/{invoice_id}/email-draft.eml')
async def create_invoice_email_draft(
    invoice_id: str,
    body: InvoiceEmailDraftBody,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> Response:
    await _keine_eigene_ausgabe(db, invoice_id)
    detail, profile, customer = await _delivery_context(db, invoice_id)
    if customer and customer.email and body.to_email.strip().lower() != customer.email.strip().lower():
        # Erlaubt bewusst andere Empfaenger, aber validiert einfache Header-Injection-Vektoren unten.
        pass
    if any(ch in body.to_email for ch in '\r\n'):
        raise HTTPException(status_code=422, detail='Ungültige Empfängeradresse.')
    if any(ch in body.subject for ch in '\r\n'):
        raise HTTPException(status_code=422, detail='Ungültiger Betreff.')
    try:
        pdf_bytes = build_invoice_pdf(detail, profile, customer)
        e_invoice_xml_bytes = await _build_zugferd_xml_for_invoice(db, detail)
        eml_bytes = build_email_draft(
            invoice=detail,
            profile=profile,
            customer=customer,
            to_email=body.to_email.strip(),
            subject=body.subject.strip(),
            body=body.body,
            pdf_bytes=pdf_bytes,
            e_invoice_xml_bytes=e_invoice_xml_bytes,
            e_invoice_filename=safe_einvoice_filename(detail),
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    safe_nr = re.sub(r'[^\w.\-]', '_', detail.invoice_number or detail.id)
    filename = f'Rechnung_{safe_nr}.eml'
    return Response(
        content=eml_bytes,
        media_type='message/rfc822',
        headers={'Content-Disposition': f'attachment; filename="{filename}"'},
    )


@router.patch('/invoices/{invoice_id}/payment-status', response_model=InvoiceRowOut)
async def update_invoice_payment_status(
    invoice_id: str,
    body: PaymentStatusBody,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> InvoiceRowOut:
    if body.status not in _ALLOWED_STATUSES:
        raise HTTPException(status_code=422, detail=f'Ungueltiger Status. Erlaubt: {sorted(_ALLOWED_STATUSES)}')
    try:
        found = await update_payment_status(db, invoice_id, body.status, body.paid_on)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not found:
        raise HTTPException(status_code=404, detail='Rechnung nicht gefunden.')
    hinweis = None
    if await ist_eigene_rechnung(db, invoice_id):
        # Zahltag bestimmt bei Ist-Versteuerung den Monat im Generator: Übergabe neu schreiben.
        hinweis = await schreibe_export_sicher(db)
    detail = await fetch_invoice_by_id(db, invoice_id)
    if detail is None:
        raise HTTPException(status_code=404, detail='Rechnung nicht gefunden.')
    return InvoiceRowOut(**{k: v for k, v in vars(detail).items() if k != 'positions'}, export_hinweis=hinweis)


@router.post('/invoices/{invoice_id}/cancel', response_model=InvoiceRowOut)
async def cancel_invoice_endpoint(
    invoice_id: str,
    body: CancelInvoiceBody,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> InvoiceRowOut:
    await _keine_eigene_rechnung(db, invoice_id)
    try:
        found = await cancel_invoice(db, invoice_id, body.reason)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not found:
        raise HTTPException(status_code=404, detail='Rechnung nicht gefunden oder bereits storniert.')
    detail = await fetch_invoice_by_id(db, invoice_id, include_cancelled=True)
    if detail is None:
        raise HTTPException(status_code=404, detail='Rechnung nicht gefunden.')
    return InvoiceRowOut(**{k: v for k, v in vars(detail).items() if k != 'positions'})


@router.delete('/invoices/{invoice_id}', status_code=204)
async def delete_invoice_endpoint(
    invoice_id: str,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> Response:
    await _keine_eigene_rechnung(db, invoice_id)
    try:
        deleted = await delete_invoice(db, invoice_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail='Rechnung nicht gefunden.')
    return Response(status_code=204)


@router.put('/invoices/{invoice_id}', response_model=InvoiceDetailOut)
async def update_invoice_endpoint(
    invoice_id: str,
    body: InvoiceCreateBody,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> InvoiceDetailOut:
    await _keine_eigene_rechnung(db, invoice_id)
    _keine_eigene_nummer(body.invoice_number)
    try:
        parts = body.date.split('-')
        year = int(parts[0])
        month = int(parts[1])
    except (IndexError, ValueError):
        raise HTTPException(status_code=422, detail='Ungültiges Datum (YYYY-MM-DD erwartet).')

    try:
        customer = await fetch_customer_by_id(db, body.customer_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if customer is None:
        raise HTTPException(status_code=422, detail='Kunde nicht gefunden.')

    pos_inputs = [
        PositionInput(
            description=p.description,
            quantity=p.quantity,
            unit_price_netto=p.unit_price_netto,
            ust_rate=p.ust_rate,
        )
        for p in body.positions
    ]

    try:
        detail = await update_invoice(
            db,
            invoice_id=invoice_id,
            customer_id=body.customer_id,
            date=body.date,
            year=year,
            month=month,
            invoice_number=body.invoice_number,
            description=body.description,
            notes=body.notes,
            positions=pos_inputs,
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if detail is None:
        raise HTTPException(status_code=404, detail='Rechnung nicht gefunden.')

    detail.customer_name = customer.name
    pos_out = [InvoicePositionOut(**vars(p)) for p in detail.positions]
    row_data = {k: v for k, v in vars(detail).items() if k != 'positions'}
    return InvoiceDetailOut(**row_data, positions=pos_out)


@router.post('/invoices', response_model=InvoiceDetailOut, status_code=201)
async def create_invoice_endpoint(
    body: InvoiceCreateBody,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> InvoiceDetailOut:
    _keine_eigene_nummer(body.invoice_number)
    # Datum parsen -> month/year ableiten
    try:
        parts = body.date.split('-')
        year = int(parts[0])
        month = int(parts[1])
    except (IndexError, ValueError):
        raise HTTPException(status_code=422, detail='Ungültiges Datum (YYYY-MM-DD erwartet).')

    # Kunden-Existenz prüfen
    try:
        customer = await fetch_customer_by_id(db, body.customer_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if customer is None:
        raise HTTPException(status_code=422, detail='Kunde nicht gefunden.')

    pos_inputs = [
        PositionInput(
            description=p.description,
            quantity=p.quantity,
            unit_price_netto=p.unit_price_netto,
            ust_rate=p.ust_rate,
        )
        for p in body.positions
    ]

    try:
        detail = await create_invoice(
            db,
            customer_id=body.customer_id,
            date=body.date,
            year=year,
            month=month,
            invoice_number=body.invoice_number,
            description=body.description,
            notes=body.notes,
            positions=pos_inputs,
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    # customer_name nachfüllen (create_invoice gibt '' zurück)
    detail.customer_name = customer.name

    pos_out = [InvoicePositionOut(**vars(p)) for p in detail.positions]
    row_data = {k: v for k, v in vars(detail).items() if k != 'positions'}
    if not row_data.get('created_at'):
        row_data['created_at'] = body.date
    return InvoiceDetailOut(**row_data, positions=pos_out)


@router.get('/invoices/{invoice_id}/zugferd.xml')
async def get_invoice_zugferd(
    invoice_id: str,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> Response:
    """
    Erzeugt ZUGFeRD 2.3.1 BASIC XML (EN 16931) fuer eine manuelle Ausgangsrechnung.
    Nur manuelle Rechnungen (source='manual') sind exportierbar.
    Zahlungsziel: Rechnungsdatum + 14 Tage (§286-BGB-Default, kein due_date-Feld im Schema).
    """
    await _keine_eigene_ausgabe(db, invoice_id)
    try:
        detail = await fetch_invoice_by_id(db, invoice_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if detail is None:
        raise HTTPException(status_code=404, detail='Rechnung nicht gefunden.')

    xml_bytes = await _build_zugferd_xml_for_invoice(db, detail)

    # Alle Steuerzeichen + Header-Injection-Vektoren entfernen (CR, LF, Quotes, Backslash, Slash ...)
    filename = safe_einvoice_filename(detail)
    return Response(
        content=xml_bytes,
        media_type='application/xml',
        headers={'Content-Disposition': f'attachment; filename="{filename}"'},
    )
