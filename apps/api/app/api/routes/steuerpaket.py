from __future__ import annotations

from app.repositories.company_profile_repo import fetch_company_profile

from typing import List

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.database import get_v2_db
from app.repositories.ustva_authority_repo import (
    build_authority_output_overlay,
    fetch_ustva_authority,
    fetch_ustva_authority_periods,
)
from app.repositories.tax_filing_repo import fetch_filings_by_kind
from app.repositories.tax_package_bundle_repo import _apply_ust_fa_to_euer, _fetch_bank_rows_for_period
from app.services.steuerpaket_native.beleg_matcher import build_live_matcher_preview
from app.services.steuerpaket_native.rechner import build_live_steuer_zusammenfassung
from app.services.steuerpaket_native.zeitraum import Zeitraum


router = APIRouter(tags=['steuerpaket'])


class SteuerpaketRechnerCase(BaseModel):
    input: dict
    output: dict


class SteuerpaketCoverage(BaseModel):
    zeitraum: str
    kind: str
    record_count: int
    classified_records: int
    unclassified_records: int
    cancelled_records: int
    coverage_pct: float
    status: str
    confidence: str
    output_gap_count: int
    output_gap_netto: float
    output_gap_ust: float
    foreign_vat_review_count: int
    voided_excluded: dict
    datev_crosscheck: dict
    source: str
    notes: List[str]


class SteuerpaketPeriodOption(BaseModel):
    id: str
    kind: str
    year: int
    month: int | None = None
    quarter: int | None = None
    record_count: int
    matcher_record_count: int = 0
    available: bool
    detail: str
    authority_final: bool = False
    truth_label: str = 'vorlaeufig'
    # Zahllast (KZ 83) nur fuer FINALE Perioden gesetzt - aus ustva_authority.
    # Vorlaeufige Perioden bleiben None: die Rechner-Zahllast pro Periode waere ein
    # voller Engine-Durchlauf (zu teuer fuer die Listen-Query) und fachlich unsicher
    # (offene Ausgangs-Luecken), darum hier bewusst kein geschaetzter Wert.
    zahllast: float | None = None
    zahllast_final: bool = False


class SteuerpaketMatcherRow(BaseModel):
    position: str
    betrag: float
    status: str
    beleg_id: str
    booking_id: str = ''
    booking_date: str = ''
    source: str = ''
    matching_status: str = ''
    reconciliation_status: str = ''
    reconciliation_label: str = ''
    receipt_check: str = ''
    expense_id: str = ''
    receipt_id: str = ''
    receipt_task_id: str = ''
    matching_basis: str = ''
    suggestion_count: int = 0
    is_live: bool = False


class SteuerpaketStatusCount(BaseModel):
    status: str
    count: int


class SteuerpaketMatcherSummary(BaseModel):
    period: str
    source: str
    data_available: bool
    total: int
    fetched_count: int
    truncated: bool
    auto_matched_count: int
    clarification_count: int
    no_receipt_needed_count: int
    missing_receipt_count: int
    unmatched_count: int
    matched_count: int
    ignored_count: int
    note: str


class SteuerpaketAuthority(BaseModel):
    period_label: str
    period_year: int
    period_kind: str
    period_month: int | None = None
    period_quarter: int | None = None
    period_start: str
    period_end: str
    source: str
    finality: str
    source_label: str
    source_file: str
    source_sha256: str
    filed_at: str | None = None
    confidence: str
    owner_verified: bool
    kz81_base: float | None = None
    kz81_tax: float | None = None
    kz37_summe_ust: float | None = None
    kz66_vorsteuer: float | None = None
    kz61: float | None = None
    kz67: float | None = None
    kz83_zahllast: float | None = None
    kz43_base: float | None = None
    kz89_base: float | None = None
    kz89_tax: float | None = None
    kz84_base: float | None = None
    kz84_tax: float | None = None
    kz45_base: float | None = None
    kz60_base: float | None = None
    kz62_vorsteuer: float | None = None
    provenance: dict


class SteuerpaketPreview(BaseModel):
    zeitraum: str
    engine: str
    fixture_mode: bool
    hinweis: str
    truth_source: str
    truth_status: str
    truth_label: str
    authority: SteuerpaketAuthority | None = None
    live_comparison: dict | None = None
    coverage: SteuerpaketCoverage
    available_periods: List[SteuerpaketPeriodOption]
    rechner_cases: List[SteuerpaketRechnerCase]
    matcher_summary: SteuerpaketMatcherSummary
    matcher_rows: List[SteuerpaketMatcherRow]
    matcher_status_counts: List[SteuerpaketStatusCount]


async def _available_periods(db: aiosqlite.Connection) -> List[SteuerpaketPeriodOption]:
    async with db.execute(
        """
        SELECT year, month, COUNT(*) AS record_count
        FROM belegtransaktion
        WHERE COALESCE(is_cancelled, 0) = 0
          AND year IS NOT NULL
          AND month IS NOT NULL
        GROUP BY year, month
        ORDER BY year DESC, month DESC
        """
    ) as cur:
        rows = await cur.fetchall()
    async with db.execute(
        """
        SELECT year, month, COUNT(*) AS record_count
        FROM bank_transaction
        WHERE (id LIKE 'bt-fyrst-%' OR id LIKE 'bt-bank-%' OR LOWER(source_file) LIKE '%fyrst%')
          AND year IS NOT NULL
          AND month IS NOT NULL
        GROUP BY year, month
        """
    ) as cur:
        matcher_rows = await cur.fetchall()

    periods_by_id: dict[str, SteuerpaketPeriodOption] = {}
    quarter_counts: dict[tuple[int, int], int] = {}
    quarter_matcher_counts: dict[tuple[int, int], int] = {}
    matcher_counts = {
        (int(row[0]), int(row[1])): int(row[2] or 0)
        for row in matcher_rows
    }
    for (year_int, month_int), matcher_count in matcher_counts.items():
        quarter = (month_int - 1) // 3 + 1
        quarter_matcher_counts[(year_int, quarter)] = quarter_matcher_counts.get((year_int, quarter), 0) + matcher_count
    for year, month, record_count in rows:
        year_int = int(year)
        month_int = int(month)
        count = int(record_count)
        matcher_count = matcher_counts.get((year_int, month_int), 0)
        period_id = f'{year_int:04d}-{month_int:02d}'
        periods_by_id[period_id] = SteuerpaketPeriodOption(
                id=period_id,
                kind='month',
                year=year_int,
                month=month_int,
                record_count=count,
                matcher_record_count=matcher_count,
                available=count > 0,
                detail=f'{count} Live-Belege · {matcher_count} Matcher' if matcher_count else f'{count} Live-Belege · keine Matching-Daten',
            )
        quarter = (month_int - 1) // 3 + 1
        quarter_counts[(year_int, quarter)] = quarter_counts.get((year_int, quarter), 0) + count

    for (year, quarter), count in sorted(quarter_counts.items(), reverse=True):
        matcher_count = quarter_matcher_counts.get((year, quarter), 0)
        period_id = f'{year:04d}-Q{quarter}'
        periods_by_id[period_id] = SteuerpaketPeriodOption(
                id=period_id,
                kind='quarter',
                year=year,
                quarter=quarter,
                record_count=count,
                matcher_record_count=matcher_count,
                available=count > 0,
                detail=f'{count} Live-Belege · {matcher_count} Matcher' if matcher_count else f'{count} Live-Belege · keine Matching-Daten',
            )

    for authority in await fetch_ustva_authority_periods(db):
        existing = periods_by_id.get(authority.period_label)
        authority_detail = f'eingereicht/final · {authority.source_file}'
        if existing is None:
            periods_by_id[authority.period_label] = SteuerpaketPeriodOption(
                id=authority.period_label,
                kind=authority.period_kind,
                year=authority.period_year,
                month=authority.period_month,
                quarter=authority.period_quarter,
                record_count=0,
                matcher_record_count=0,
                available=True,
                detail=authority_detail,
                authority_final=True,
                truth_label='eingereicht/final',
                zahllast=authority.kz83_zahllast,
                zahllast_final=authority.kz83_zahllast is not None,
            )
        else:
            existing.authority_final = True
            existing.truth_label = 'eingereicht/final'
            existing.detail = f'{existing.detail} · {authority_detail}'
            existing.zahllast = authority.kz83_zahllast
            existing.zahllast_final = authority.kz83_zahllast is not None

    return sorted(periods_by_id.values(), key=lambda period: (period.year, period.month or period.quarter or 0, period.kind), reverse=True)


@router.get('/steuerpaket/preview', response_model=SteuerpaketPreview)
async def steuerpaket_preview(
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
    zeitraum: str = Query(default='2026-06', pattern=r'^\d{4}-(\d{2}|Q[1-4])$'),
    monat_aus_quartal: bool = Query(default=False),
) -> SteuerpaketPreview:
    """Read-only Preview der nativen Steuerpaket-Slices gegen Live-UVA-Daten.

    monat_aus_quartal (nur UVA-Tab): ein Monat ohne eigene Meldung zeigt die Quartalsmeldung,
    die ihn enthält. Die Steuerpaket-Seite bleibt monatsgenau und setzt das Flag nicht."""
    available_periods = await _available_periods(v2_db)
    # UVA-Tab: ein Monat einer eingereichten Quartalsmeldung ist auch ohne erfasste Belege abrufbar.
    covered_by_quarter = monat_aus_quartal and zeitraum[5:].isdigit() and any(
        period.id == f'{zeitraum[:4]}-Q{(int(zeitraum[5:]) - 1) // 3 + 1}' and period.authority_final
        for period in available_periods
    )
    if not covered_by_quarter and not any(period.id == zeitraum and period.available for period in available_periods):
        raise HTTPException(status_code=404, detail=f'Keine Live-Steuerpaket-Daten für Zeitraum: {zeitraum}')

    live_case = await build_live_steuer_zusammenfassung(v2_db, zeitraum)
    authority = await fetch_ustva_authority(v2_db, zeitraum, include_covering_quarter=monat_aus_quartal)
    # USt-Zahlungen ans Finanzamt nachziehen (§11 EStG) - live_case['output']['gewinn_euer'] kommt
    # beleg-basiert aus rechner.py und kennt reine Bankvorgänge nicht (s. Docstring
    # _apply_ust_fa_to_euer). Dieselbe Korrektur wie im Bundle-Export, sonst zeigt die Preview
    # einen anderen EÜR-Gewinn als die XLSX-Exporte für denselben Zeitraum (zwei Wahrheiten).
    parsed_zeitraum = Zeitraum.parse(zeitraum)
    period_kind = 'quartal' if parsed_zeitraum.ist_quartal else 'monat'
    period_index = (
        (parsed_zeitraum.start.month - 1) // 3 + 1 if parsed_zeitraum.ist_quartal
        else parsed_zeitraum.start.month
    )
    bank_rows_euer = await _fetch_bank_rows_for_period(v2_db, parsed_zeitraum.start.year, period_kind, period_index)
    profile = await fetch_company_profile(v2_db)
    output = _apply_ust_fa_to_euer(live_case['output'], bank_rows_euer, profile=profile)
    live_comparison = None
    truth_source = 'tax_report_repo'
    truth_status = 'preliminary'
    truth_label = 'vorlaeufig - nicht gegen Meldung abgestimmt'
    if authority is not None:
        output, live_comparison = build_authority_output_overlay(output, authority)
        truth_source = 'ustva_authority'
        truth_status = 'final'
        truth_label = 'eingereicht/final'
        if authority.period_label != zeitraum:
            # Monat einer Quartalsmeldung: Quartalswerte mit Hinweis, keine Drittelung. Der
            # Vergleich Quartalsmeldung gegen Monats-Live-Rechnung wäre kein Berichtigungsbefund.
            live_comparison = None
            truth_label = f'eingereicht als Quartal {authority.period_label} (Quartalswerte)'
        if authority.kz37_summe_ust is None:
            # Nur die Zahllast ist bekannt (Kanzlei-Meldung ohne Formular): Hinweis für beide Seiten.
            truth_label = 'eingereicht/final - nur Zahllast bekannt (Formular fehlt)'

    rechner_cases = [
        SteuerpaketRechnerCase(
            input=live_case['input'],
            output=output,
        )
    ]

    matcher_preview = await build_live_matcher_preview(v2_db, zeitraum)
    matcher_rows = [SteuerpaketMatcherRow(**row) for row in matcher_preview['rows']]
    counts: dict[str, int] = matcher_preview['status_counts']

    return SteuerpaketPreview(
        zeitraum=zeitraum,
        engine='native',
        fixture_mode=False,
        hinweis='Read-only Preview: eingereichte UStVA-Perioden nutzen ustva_authority als finale Meldewahrheit; offene Perioden bleiben im bestehenden tax_report_repo-Livepfad. Beleg-Matcher liest den bestehenden tax-package FYRST-Matching-Review. Keine Paket-Erstellung, keine Ablage, keine Ablösung von tax-package.',
        truth_source=truth_source,
        truth_status=truth_status,
        truth_label=truth_label,
        authority=SteuerpaketAuthority(**authority.to_response()) if authority else None,
        live_comparison=live_comparison,
        coverage=SteuerpaketCoverage(**live_case['coverage']),
        available_periods=available_periods,
        rechner_cases=rechner_cases,
        matcher_summary=SteuerpaketMatcherSummary(
            period=matcher_preview['period'],
            source=matcher_preview['source'],
            data_available=matcher_preview['data_available'],
            total=matcher_preview['total'],
            fetched_count=matcher_preview['fetched_count'],
            truncated=matcher_preview['truncated'],
            auto_matched_count=matcher_preview['auto_matched_count'],
            clarification_count=matcher_preview['clarification_count'],
            no_receipt_needed_count=matcher_preview['no_receipt_needed_count'],
            missing_receipt_count=matcher_preview['missing_receipt_count'],
            unmatched_count=matcher_preview['unmatched_count'],
            matched_count=matcher_preview['matched_count'],
            ignored_count=matcher_preview['ignored_count'],
            note=matcher_preview['note'],
        ),
        matcher_rows=matcher_rows,
        matcher_status_counts=[
            SteuerpaketStatusCount(status=status, count=count)
            for status, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ],
    )


class ZahlungshistorieEntry(BaseModel):
    period_label: str
    kind: str                       # 'quarter' | 'month'
    zahllast: float | None          # Kz83 (final aus authority) / Live-Rollup (offen)
    status: str                     # 'bezahlt' | 'eingereicht' | 'vorlaeufig'
    truth_label: str
    eingereicht_am: str | None = None
    bezahlt_am: str | None = None


class SteuerpaketZahlungshistorie(BaseModel):
    entries: list[ZahlungshistorieEntry]
    summe_bezahlt: float            # nur quittierte (bezahlt_am gesetzt)
    summe_eingereicht: float        # alle gemeldeten (bezahlt + eingereicht)
    summe_vorlaeufig: float         # offene laufende Perioden (Live-Rollup)


def _period_end_key(label: str) -> int:
    """Sortier-Anker = Jahr*100 + Endmonat der Periode (Quartal -> letzter Monat)."""
    year, part = label.split('-', 1)
    end_month = int(part[1:]) * 3 if part.startswith('Q') else int(part)
    return int(year) * 100 + end_month


@router.get('/steuerpaket/zahlungshistorie', response_model=SteuerpaketZahlungshistorie)
async def steuerpaket_zahlungshistorie(
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
    year: int = Query(default=2026, ge=2000, le=2100),
) -> SteuerpaketZahlungshistorie:
    """Read-only Zahlungshistorie ueber alle UVA-Zeitraeume: eingereichte Quartale aus
    ustva_authority (Zahllast Kz83) angereichert mit dem tax_filing-Zahlstatus, plus die
    offenen laufenden Monate des angefragten Jahres als vorlaeufiger Live-Rollup. EINE
    Wahrheit: dieselbe Periodenliste (_available_periods) und derselbe Live-Rechner wie die
    Einzelansicht; kein zweiter Perioden-/Zahllast-Pfad."""
    periods = await _available_periods(v2_db)
    # Alle DE-UVA-Filings ueber ALLE Jahre - die Historie emittiert auch Quartale ausserhalb
    # eines Jahr-Fensters; ein Jahr-Fenster wuerde deren bezahlt_am verlieren.
    filings = await fetch_filings_by_kind(v2_db, 'DE', 'uva')
    filing_by: dict[tuple[str, int, int], dict] = {
        (f.get('period_kind'), f['period_year'], f['period_index']): f
        for f in filings
    }
    # Quartale, die final eingereicht sind - sie decken ihre Monate ab (keine Doppelzaehlung).
    final_quarters = {(p.year, p.quarter) for p in periods if p.kind == 'quarter' and p.authority_final and p.quarter}

    entries: list[ZahlungshistorieEntry] = []
    for p in periods:
        month_quarter = (p.year, (p.month - 1) // 3 + 1) if p.kind == 'month' and p.month else None
        # Eingereichte Perioden (Quartal ODER Monat) zeigen die gemeldete Kz83, nie den Live-Rollup.
        # Ein Monat in einem eingereichten Quartal steckt dort schon drin (keine Doppelzählung).
        if p.authority_final and month_quarter not in final_quarters:
            if p.kind == 'quarter':
                f = filing_by.get(('quartal', p.year, p.quarter)) or {}
            else:
                f = filing_by.get(('monat', p.year, p.month)) or {}
            status = 'bezahlt' if f.get('bezahlt_am') else 'eingereicht'
            entries.append(ZahlungshistorieEntry(
                period_label=p.id, kind=p.kind, zahllast=p.zahllast, status=status,
                truth_label=p.truth_label, eingereicht_am=f.get('eingereicht_am'),
                bezahlt_am=f.get('bezahlt_am'),
            ))
        elif (p.kind == 'month' and p.available and p.year == year
              and p.month and (p.year, (p.month - 1) // 3 + 1) not in final_quarters):
            live = await build_live_steuer_zusammenfassung(v2_db, p.id)
            zahllast = round(float(live['output']['ust_zahllast']), 2)
            entries.append(ZahlungshistorieEntry(
                period_label=p.id, kind='month', zahllast=zahllast, status='vorlaeufig',
                truth_label='vorlaeufig',
            ))

    entries.sort(key=lambda e: _period_end_key(e.period_label), reverse=True)
    summe_bezahlt = round(sum(e.zahllast or 0 for e in entries if e.status == 'bezahlt'), 2)
    summe_eingereicht = round(sum(e.zahllast or 0 for e in entries if e.status in ('bezahlt', 'eingereicht')), 2)
    summe_vorlaeufig = round(sum(e.zahllast or 0 for e in entries if e.status == 'vorlaeufig'), 2)
    return SteuerpaketZahlungshistorie(
        entries=entries, summe_bezahlt=summe_bezahlt,
        summe_eingereicht=summe_eingereicht, summe_vorlaeufig=summe_vorlaeufig,
    )
