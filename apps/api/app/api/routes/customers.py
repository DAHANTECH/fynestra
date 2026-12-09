from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from typing import Dict, List, Optional
import aiosqlite
import csv
import io

from app.core.config import settings
from app.core.database import get_v2_db
from app.repositories.credential_repo import get_credentials, update_status
from app.repositories.customer_duplicate_repo import (
    dismiss_customer_duplicate,
    fetch_customer_duplicate_candidates,
    merge_customers,
)
from app.repositories.customer_repo import create_customer, fetch_customers, fetch_customer_by_id, import_customers, update_customer
from app.services.woocommerce_customer_sync import (
    herkunft_gruende_aufteilen, prüffall_meldung, sync_woocommerce_customers)
from scripts.sync_testimonials import DEFAULT_ENV_FILE, sync as sync_testimonials

router = APIRouter(tags=['customers'])


class CustomerOrderRow(BaseModel):
    id: str
    external_order_id: Optional[str] = None
    order_number: Optional[str] = None
    date: Optional[str] = None
    status: Optional[str] = None
    paid: bool = False
    products: List[str] = []
    total_brutto: float = 0.0
    currency: str = 'EUR'
    product_version: Optional[str] = None


class CustomerTestimonialAnswerRow(BaseModel):
    question: str
    answer: str
    type: str = 'text'


class CustomerTestimonialRow(BaseModel):
    id: str
    source: str
    external_response_id: str
    form_id: str
    form_title: Optional[str] = None
    submitted_at: Optional[str] = None
    respondent_name: Optional[str] = None
    rating: Optional[float] = None
    summary_text: Optional[str] = None
    answers: List[CustomerTestimonialAnswerRow] = []


class CustomerReviewHistoryEntryRow(BaseModel):
    id: str
    happened_at: str
    kind: str
    action: str
    detail: str
    reason: Optional[str] = None
    source: Optional[str] = None


class CustomerRow(BaseModel):
    id: str
    name: str
    display_name: Optional[str] = None
    email: Optional[str] = None
    merged_into_customer_id: Optional[str] = None
    external_source: Optional[str] = None
    external_id: Optional[str] = None
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    ust_idnr: Optional[str] = None
    strasse: Optional[str] = None
    plz: Optional[str] = None
    ort: Optional[str] = None
    land: Optional[str] = None
    status: str
    testimonial_status: str = 'unknown'
    notes: Optional[str] = None
    url: Optional[str] = None
    first_order_date: Optional[str] = None
    # Live-Aggregat aus belegtransaktion (type='income')
    order_count: int = 0
    revenue_netto: float = 0.0
    revenue_brutto: float = 0.0
    last_order_date: Optional[str] = None
    products: List[str] = []
    product_types: dict[str, str] = {}
    sha_version: Optional[str] = None
    sha_version_auto: Optional[str] = None
    sha_version_override: Optional[str] = None
    order_history: List[CustomerOrderRow] = []
    testimonials: List[CustomerTestimonialRow] = []
    review_history: List[CustomerReviewHistoryEntryRow] = []


class CustomerUpdate(BaseModel):
    name: Optional[str] = None
    display_name: Optional[str] = None
    email: Optional[str] = None
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    ust_idnr: Optional[str] = None
    strasse: Optional[str] = None
    plz: Optional[str] = None
    ort: Optional[str] = None
    land: Optional[str] = None
    status: Optional[str] = None
    testimonial_status: Optional[str] = None
    sha_version_override: Optional[str] = None
    notes: Optional[str] = None
    url: Optional[str] = None
    review_reason: Optional[str] = None


class CustomerCreate(BaseModel):
    name: str
    display_name: Optional[str] = None
    email: Optional[str] = None
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    ust_idnr: Optional[str] = None
    strasse: Optional[str] = None
    plz: Optional[str] = None
    ort: Optional[str] = None
    land: Optional[str] = None
    status: str = 'active'
    testimonial_status: str = 'unknown'
    sha_version_override: Optional[str] = None
    notes: Optional[str] = None
    url: Optional[str] = None


class CustomerImportSummary(BaseModel):
    created: int
    updated: int
    skipped: int
    errors: List[str] = []


class WooCommerceCustomerSyncSummary(BaseModel):
    orders_seen: int
    paid_orders: int
    created: int
    updated: int
    snapshots: int
    skipped_without_email: int
    # Neu angelegte Belege, deren Versandherkunft unaufgeloest blieb. Gehoert in die
    # Antwort und nicht nur in den Verbindungsstatus: ein Aufrufer, der nur die Antwort
    # liest, saehe den Zustand sonst nicht (Codex-Review 21.08.2026, P2).
    revenue_ohne_herkunft: int = 0
    # Bereits eingeordnete Belege mit geaendertem Betrag - ihre Pruefung galt fuer eine
    # andere Zahl als die, die jetzt im Ledger steht.
    revenue_steuerdrift: int = 0
    # Bestehende Belege, deren Attributregel der vorhandenen Steuerkennzeichnung
    # widerspricht. Aus demselben Grund in der Antwort wie revenue_ohne_herkunft: der
    # Verbindungsstatus allein erreicht einen Aufrufer nicht, der nur die Antwort liest
    # (Codex-Review 25.08.2026, Runde 6, P2).
    revenue_herkunft_konflikte: int = 0
    # Je Ursache, wie oft ein neu angelegter Beleg ohne Versandherkunft blieb. Gehört in
    # die Antwort, weil die blosse Zahl keine Handlung trägt: ein fehlender Attributwert
    # verlangt Pflege im Shop, eine gemischte Bestellung oder ein FiBu-geschütztes Jahr
    # dagegen nicht (Codex-Review 26.08.2026, P2).
    herkunft_gruende: Dict[str, int] = {}
    # Bestellungen, deren Sendungen eine Aufteilung nach Herkunft zeigen oder der Versandregel
    # widersprechen (Plan Versandherkunft, P2-2), mit `teilbelege` als Teilbelege angelegt (P2-5).
    herkunft_prueffaelle: List[dict] = []
    errors: List[str] = []


class CustomerTestimonialSyncSummary(BaseModel):
    typeform_emails: int
    typeform_snapshots: int
    hubspot_testimonial_emails: int
    combined_testimonial_emails: int
    matched_testimonial_customers: int
    matched_typeform_snapshots: int
    testimonial_updates: int
    errors: dict[str, str] = Field(default_factory=dict)


class CustomerDuplicateSnapshot(BaseModel):
    id: str
    name: str
    display_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    plz: Optional[str] = None
    ort: Optional[str] = None
    land: Optional[str] = None
    status: str
    external_source: Optional[str] = None
    external_id: Optional[str] = None
    first_order_date: Optional[str] = None
    last_order_date: Optional[str] = None
    order_count: int = 0
    revenue_brutto: float = 0.0
    testimonial_status: str = 'unknown'
    merged_into_customer_id: Optional[str] = None


class CustomerDuplicateCandidateRow(BaseModel):
    review_key: str
    left_customer: CustomerDuplicateSnapshot
    right_customer: CustomerDuplicateSnapshot
    suggested_primary_customer_id: str
    confidence: int
    reasons: List[str] = []
    reason_labels: List[str] = []


class CustomerDuplicateDecisionPayload(BaseModel):
    customer_a_id: str
    customer_b_id: str
    reason: Optional[str] = None


class CustomerDuplicateMergePayload(BaseModel):
    primary_customer_id: str
    secondary_customer_id: str
    reason: Optional[str] = None


class CustomerDuplicateActionResponse(BaseModel):
    decision: str
    primary_customer: CustomerRow
    secondary_customer_id: str


_CSV_HEADER_MAP = {
    'name': 'name',
    'kunde': 'name',
    'kundenname': 'name',
    'firma': 'name',
    'display_name': 'display_name',
    'anzeigename': 'display_name',
    'kontaktperson': 'contact_person',
    'contact_person': 'contact_person',
    'ansprechpartner': 'contact_person',
    'email': 'email',
    'e-mail': 'email',
    'mail': 'email',
    'telefon': 'phone',
    'phone': 'phone',
    'tel': 'phone',
    'ust_idnr': 'ust_idnr',
    'ust-idnr': 'ust_idnr',
    'umsatzsteuer-id': 'ust_idnr',
    'strasse': 'strasse',
    'straße': 'strasse',
    'adresse': 'strasse',
    'plz': 'plz',
    'ort': 'ort',
    'stadt': 'ort',
    'land': 'land',
    'country': 'land',
    'status': 'status',
    'testimonial_status': 'testimonial_status',
    'feedback': 'testimonial_status',
    'sha': 'sha_version_override',
    'sha-version': 'sha_version_override',
    'sha_version': 'sha_version_override',
    'sha_version_override': 'sha_version_override',
    'notizen': 'notes',
    'notes': 'notes',
    'url': 'url',
    'website': 'url',
}


def _normalise_header(value: str) -> str:
    return value.strip().lower().replace('\ufeff', '').replace('_', '-')


def _parse_customer_csv(raw: bytes) -> list[dict[str, str]]:
    if len(raw) > 5 * 1024 * 1024:
        raise ValueError('CSV ist zu groß. Maximal 5 MB.')
    text = raw.decode('utf-8-sig')
    sample = text[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=';,\\t,')
        reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    except csv.Error:
        reader = csv.DictReader(io.StringIO(text), delimiter=';')
    if not reader.fieldnames:
        raise ValueError('CSV enthält keine Kopfzeile.')
    header_map = {
        source: _CSV_HEADER_MAP.get(_normalise_header(source), _normalise_header(source).replace('-', '_'))
        for source in reader.fieldnames
    }
    rows: list[dict[str, str]] = []
    for row in reader:
        mapped = {
            target: value
            for source, value in row.items()
            if source is not None and (target := header_map.get(source))
        }
        if any(str(value or '').strip() for value in mapped.values()):
            rows.append(mapped)
    return rows


def _to_row(r) -> CustomerRow:
    return CustomerRow(
        id=r.id, name=r.name, display_name=r.display_name,
        email=r.email, merged_into_customer_id=r.merged_into_customer_id,
        external_source=r.external_source, external_id=r.external_id,
        contact_person=r.contact_person, phone=r.phone, ust_idnr=r.ust_idnr,
        strasse=r.strasse, plz=r.plz, ort=r.ort, land=r.land,
        status=r.status, testimonial_status=r.testimonial_status,
        notes=r.notes, url=r.url,
        first_order_date=r.first_order_date,
        order_count=r.order_count,
        revenue_netto=r.revenue_netto,
        revenue_brutto=r.revenue_brutto,
        last_order_date=r.last_order_date,
        products=r.products,
        product_types=r.product_types,
        sha_version=r.sha_version,
        sha_version_auto=r.sha_version_auto,
        sha_version_override=r.sha_version_override,
        order_history=[
            CustomerOrderRow(
                id=o.id, external_order_id=o.external_order_id, order_number=o.order_number,
                date=o.date, status=o.status, paid=o.paid, products=o.products,
                total_brutto=o.total_brutto, currency=o.currency, product_version=o.product_version,
            )
            for o in r.order_history
        ],
        testimonials=[
            CustomerTestimonialRow(
                id=t.id, source=t.source, external_response_id=t.external_response_id,
                form_id=t.form_id, form_title=t.form_title, submitted_at=t.submitted_at,
                respondent_name=t.respondent_name, rating=t.rating, summary_text=t.summary_text,
                answers=[
                    CustomerTestimonialAnswerRow(question=a.question, answer=a.answer, type=a.type)
                    for a in t.answers
                ],
            )
            for t in r.testimonials
        ],
        review_history=[
            CustomerReviewHistoryEntryRow(
                id=entry.id,
                happened_at=entry.happened_at,
                kind=entry.kind,
                action=entry.action,
                detail=entry.detail,
                reason=entry.reason,
                source=entry.source,
            )
            for entry in r.review_history
        ],
    )


@router.get('/customers', response_model=List[CustomerRow])
async def list_customers(
    status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    year:   Optional[int] = Query(default=None, ge=2000, le=2100),
    limit:  int           = Query(default=2000, ge=1, le=5000),
    sort:   str           = Query(default='revenue_brutto'),
    direction: str        = Query(default='desc', pattern='^(asc|desc)$'),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> List[CustomerRow]:
    try:
        results = await fetch_customers(
            db, status=status, search=search, year=year, limit=limit,
            sort=sort, direction=direction,
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return [_to_row(r) for r in results]


@router.get('/customers/review/duplicates', response_model=List[CustomerDuplicateCandidateRow])
async def list_customer_duplicate_review(
    limit: int = Query(default=200, ge=1, le=1000),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> List[CustomerDuplicateCandidateRow]:
    try:
        results = await fetch_customer_duplicate_candidates(db, limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return [
        CustomerDuplicateCandidateRow(
            review_key=result.review_key,
            left_customer=CustomerDuplicateSnapshot(**result.left_customer.__dict__),
            right_customer=CustomerDuplicateSnapshot(**result.right_customer.__dict__),
            suggested_primary_customer_id=result.suggested_primary_customer_id,
            confidence=result.confidence,
            reasons=result.reasons,
            reason_labels=result.reason_labels,
        )
        for result in results
    ]


@router.post('/customers/review/duplicates/dismiss', response_model=CustomerDuplicateActionResponse)
async def dismiss_customer_duplicate_review(
    payload: CustomerDuplicateDecisionPayload,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> CustomerDuplicateActionResponse:
    try:
        result = await dismiss_customer_duplicate(
            db,
            customer_a_id=payload.customer_a_id,
            customer_b_id=payload.customer_b_id,
            reason=payload.reason,
        )
        primary_customer = await fetch_customer_by_id(db, result.primary_customer_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if primary_customer is None:
        raise HTTPException(status_code=404, detail='Kunde nicht gefunden.')
    return CustomerDuplicateActionResponse(
        decision=result.decision,
        primary_customer=_to_row(primary_customer),
        secondary_customer_id=result.secondary_customer_id,
    )


@router.post('/customers/review/duplicates/merge', response_model=CustomerDuplicateActionResponse)
async def merge_customer_duplicate_review(
    payload: CustomerDuplicateMergePayload,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> CustomerDuplicateActionResponse:
    try:
        result = await merge_customers(
            db,
            primary_customer_id=payload.primary_customer_id,
            secondary_customer_id=payload.secondary_customer_id,
            reason=payload.reason,
        )
        primary_customer = await fetch_customer_by_id(db, result.primary_customer_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if primary_customer is None:
        raise HTTPException(status_code=404, detail='Kunde nicht gefunden.')
    return CustomerDuplicateActionResponse(
        decision=result.decision,
        primary_customer=_to_row(primary_customer),
        secondary_customer_id=result.secondary_customer_id,
    )


@router.get('/customers/{customer_id}', response_model=CustomerRow)
async def get_customer(
    customer_id: str,
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> CustomerRow:
    try:
        result = await fetch_customer_by_id(db, customer_id, year=year)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail='Kunde nicht gefunden.')
    return _to_row(result)


@router.post('/customers', response_model=CustomerRow, status_code=201)
async def post_customer(
    payload: CustomerCreate,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> CustomerRow:
    try:
        result = await create_customer(db, payload.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return _to_row(result)


@router.post('/customers/sync-woocommerce', response_model=WooCommerceCustomerSyncSummary)
async def sync_customers_from_woocommerce(
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> WooCommerceCustomerSyncSummary:
    creds = await get_credentials(db, 'woocommerce')
    if not creds:
        await update_status(db, 'woocommerce', 'error', 'Keine WooCommerce-Credentials hinterlegt.')
        raise HTTPException(status_code=422, detail='Keine WooCommerce-Credentials hinterlegt.')
    try:
        summary = await sync_woocommerce_customers(db, creds)
        msg = f'{summary.orders_seen} Bestellungen gelesen, {summary.created} Kunden neu, {summary.updated} aktualisiert.'
        if summary.revenue_ohne_herkunft:
            # Die Gründe kommen aus dem Lauf selbst, nicht aus einer aufgezählten Vermutung -
            # eine unvollständige Liste wäre irreführend (Codex-Review 21.08.2026, Runde 3,
            # P2). ⛔ Seit Migration 099 friert eine fehlende Herkunft NICHT mehr ein: der
            # nächste Sync revalidiert den Zustand und trägt sie nach, sobald die Bestellung
            # sie hergibt.
            # ⛔ Der FiBu-Grund steht getrennt: er heilt nicht durch einen weiteren Lauf,
            # schreibfreigabe() sperrt 2023 bis 2025 dauerhaft (Codex-Review 26.08.2026, P2).
            uebrige, fibu_anzahl, uebrige_gruende = herkunft_gruende_aufteilen(
                summary.revenue_ohne_herkunft, dict(summary.herkunft_gruende))
            if uebrige:
                gruende = ', '.join(f'{g}: {n}' for g, n in sorted(uebrige_gruende.items()))
                msg += (f' {uebrige} neue Belege ohne Versandherkunft'
                        f'{f" ({gruende})" if gruende else ""}.')
            if fibu_anzahl:
                msg += (f' {fibu_anzahl} neue Belege in einem gegen die FiBu abgestimmten'
                        ' Jahr; gesperrt ist dort nur eine automatische österreichische'
                        ' Zuordnung.')
        if summary.revenue_herkunft_konflikte:
            # Bestehender Beleg, dessen Attributregel der vorhandenen Steuerkennzeichnung
            # widerspricht. Bewusst getrennt von der Zeile darüber: die zählt NEU angelegte
            # Belege, und ein Konflikt betrifft einen alten (Codex-Review 25.08.2026,
            # Runde 5, P2).
            msg += (f' {summary.revenue_herkunft_konflikte} bestehende Belege: Attributregel'
                    ' widerspricht der vorhandenen Steuerkennzeichnung, fachlich zu klären.')
        if summary.revenue_steuerdrift:
            # Die steuerliche Einordnung bleibt stehen, der Betrag hat sich geändert - die
            # Prüfung dieser Belege galt damit für eine andere Zahl (Codex-Review, Runde 5).
            msg += (f' {summary.revenue_steuerdrift} bereits eingeordnete Belege haben neue'
                    ' Beträge bekommen und gehören erneut geprüft.')
        for fall in summary.herkunft_prueffaelle:
            # Die Aufteilung aus den Sendungen gehört in die Meldung, nicht nur in die Antwort:
            # der Beleg bleibt offen, und ohne die Teile sähe niemand, worauf er wartet.
            msg += ' ' + prüffall_meldung(fall)
        await update_status(db, 'woocommerce', 'ok', msg)
    except ValueError as exc:
        await update_status(db, 'woocommerce', 'error', str(exc))
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        await update_status(db, 'woocommerce', 'error', 'WooCommerce-Sync fehlgeschlagen.')
        raise HTTPException(status_code=503, detail='WooCommerce-Sync fehlgeschlagen.') from exc
    return WooCommerceCustomerSyncSummary(
        orders_seen=summary.orders_seen,
        paid_orders=summary.paid_orders,
        created=summary.created,
        updated=summary.updated,
        snapshots=summary.snapshots,
        skipped_without_email=summary.skipped_without_email,
        revenue_ohne_herkunft=summary.revenue_ohne_herkunft,
        revenue_steuerdrift=summary.revenue_steuerdrift,
        revenue_herkunft_konflikte=summary.revenue_herkunft_konflikte,
        herkunft_gruende=dict(summary.herkunft_gruende),
        herkunft_prueffaelle=list(summary.herkunft_prueffaelle),
        errors=summary.errors[:20],
    )


@router.post('/customers/sync-testimonials', response_model=CustomerTestimonialSyncSummary)
async def sync_customer_testimonials(
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> CustomerTestimonialSyncSummary:
    try:
        summary = await sync_testimonials(settings.db_path, DEFAULT_ENV_FILE, write=True)
    except Exception as exc:
        await update_status(db, 'typeform', 'error', 'Erfahrungsberichte-Sync fehlgeschlagen.')
        await update_status(db, 'hubspot', 'error', 'Erfahrungsberichte-Sync fehlgeschlagen.')
        raise HTTPException(status_code=503, detail='Erfahrungsberichte-Sync fehlgeschlagen.') from exc

    errors = dict(summary.get('source_errors') or {})
    success_parts = []
    if 'typeform' not in errors:
        success_parts.append(f"{summary.get('typeform_snapshots', 0)} Typeform-Antworten gelesen")
        await update_status(db, 'typeform', 'ok', success_parts[-1])
    elif errors.get('typeform') == 'missing_token':
        await update_status(db, 'typeform', 'error', 'Kein Typeform-Token hinterlegt.')
    else:
        await update_status(db, 'typeform', 'error', f"Typeform-Sync: {errors['typeform']}")

    if 'hubspot' not in errors:
        success_parts.append(f"{summary.get('hubspot_testimonial_emails', 0)} HubSpot-Erfahrungsberichte erkannt")
        await update_status(db, 'hubspot', 'ok', success_parts[-1])
    elif errors.get('hubspot') == 'missing_token':
        await update_status(db, 'hubspot', 'error', 'Kein HubSpot-Token hinterlegt.')
    else:
        await update_status(db, 'hubspot', 'error', f"HubSpot-Sync: {errors['hubspot']}")

    if errors and len(errors) == 2 and all(value == 'missing_token' for value in errors.values()):
        raise HTTPException(status_code=422, detail='Keine Typeform- oder HubSpot-Credentials hinterlegt.')

    return CustomerTestimonialSyncSummary(
        typeform_emails=int(summary.get('typeform_emails') or 0),
        typeform_snapshots=int(summary.get('typeform_snapshots') or 0),
        hubspot_testimonial_emails=int(summary.get('hubspot_testimonial_emails') or 0),
        combined_testimonial_emails=int(summary.get('combined_testimonial_emails') or 0),
        matched_testimonial_customers=int(summary.get('matched_testimonial_customers') or 0),
        matched_typeform_snapshots=int(summary.get('matched_typeform_snapshots') or 0),
        testimonial_updates=int(summary.get('testimonial_updates') or 0),
        errors=errors,
    )


@router.post('/customers/import-csv', response_model=CustomerImportSummary)
async def import_customers_csv(
    file: UploadFile = File(...),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> CustomerImportSummary:
    if not file.filename.lower().endswith(('.csv', '.txt')):
        raise HTTPException(status_code=422, detail='Bitte eine CSV-Datei hochladen.')
    try:
        rows = _parse_customer_csv(await file.read())
        summary = await import_customers(db, rows)
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail='CSV muss UTF-8 kodiert sein.') from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return CustomerImportSummary(
        created=summary.created,
        updated=summary.updated,
        skipped=summary.skipped,
        errors=summary.errors[:20],
    )


@router.patch('/customers/{customer_id}', response_model=CustomerRow)
async def patch_customer(
    customer_id: str,
    payload: CustomerUpdate,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> CustomerRow:
    fields = payload.model_dump(exclude_unset=True)
    review_reason = fields.pop('review_reason', None)
    try:
        result = await update_customer(db, customer_id, fields, review_reason=review_reason)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail='Kunde nicht gefunden.')
    return _to_row(result)
