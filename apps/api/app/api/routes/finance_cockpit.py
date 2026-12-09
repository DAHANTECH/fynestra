from typing import Literal, Optional

import aiosqlite
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.core.database import get_v2_db
from app.repositories.finance_cockpit_repo import fetch_finance_cockpit_summary
from app.repositories.tax_payment_repo import fetch_tax_payments, fetch_total_tax_summary


router = APIRouter(tags=['finance-cockpit'])

TaxPaymentKind = Literal['ust', 'oss_ust', 'est', 'gewst', 'soli', 'other_tax']
PaymentDirection = Literal['payment', 'refund']
TotalTaxStatus = Literal['final', 'partial', 'payments_only']


class TaxPaymentItem(BaseModel):
    id: str
    date: str
    booking_year: int
    counterparty: str
    purpose: str
    amount: float
    direction: PaymentDirection
    kind: TaxPaymentKind
    period_year: int
    period_quarter: Optional[int] = None
    period_month: Optional[int] = None
    period_label: str


class TaxPaymentSummaryItem(BaseModel):
    kind: TaxPaymentKind
    paid: float
    refunded: float
    net: float
    count: int


class TaxPaymentsResponse(BaseModel):
    year: int
    payment_source_available: bool
    payments: list[TaxPaymentItem]
    summary: list[TaxPaymentSummaryItem]


class TaxLiabilityItem(BaseModel):
    id: str
    tax_year: int
    kind: TaxPaymentKind
    period_label: str
    period_month: Optional[int] = None
    period_quarter: Optional[int] = None
    due_date: Optional[str] = None
    amount: float
    credited_amount: float
    source_label: str
    source_file: str
    confidence: str
    notes: str


class TotalTaxSummaryItem(BaseModel):
    kind: TaxPaymentKind
    liability: float
    credited: float
    paid: float
    refunded: float
    net_paid: float
    open_amount: Optional[float] = None
    confidence: str
    source_labels: list[str]


class TotalTaxSummaryResponse(BaseModel):
    year: int
    status: TotalTaxStatus
    payment_source_available: bool
    liabilities: list[TaxLiabilityItem]
    summary: list[TotalTaxSummaryItem]
    total_liability: Optional[float] = None
    total_credited: float
    total_paid: float
    total_refunded: float
    total_net_paid: float
    total_open: Optional[float] = None
    data_notes: list[str]


class FinanceCockpitMonthSummary(BaseModel):
    month: int
    bank_inflow: float
    bank_outflow: float
    private_outflow: float
    revenue_brutto: float
    revenue_netto: float
    business_expenses_netto: Optional[float] = None
    preliminary_result: Optional[float] = None


class FinanceAnnualStatement(BaseModel):
    year: int
    statement_type: str
    source_label: str
    source_file: str
    confidence: str
    income_total: float
    business_expenses_total: float
    preliminary_result: float
    notes: str


class FinanceAccountStatus(BaseModel):
    id: str
    label: str
    role: str
    account_number: str
    iban: str
    currency: str
    balance: Optional[float] = None
    balance_as_of: Optional[str] = None
    source_file: str
    status: str
    confidence: str
    note: str


class FinanceEffectiveStatementTotals(BaseModel):
    revenue_netto: Optional[float] = None
    business_expenses_netto: Optional[float] = None
    preliminary_result: Optional[float] = None
    status: str
    source_label: str
    source_file: str
    confidence: str
    note: str


class FinanceDataSource(BaseModel):
    id: str
    source_type: str
    source_label: str
    source_file: str
    drive_file_id: str
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    data_domain: str
    confidence: str
    import_status: str
    notes: str


class FinanceExpenseCoverageMonth(BaseModel):
    month: int
    classified_expense_count: int
    classified_expenses_netto: float
    bank_outflow_count: int
    bank_outflow_total: float
    unmatched_outflow_count: int
    unmatched_outflow_total: float
    coverage_status: str
    note: str


class FinanceCockpitSummaryResponse(BaseModel):
    year: int
    current_balance_available: bool
    current_balance: Optional[float] = None
    current_balance_as_of: Optional[str] = None
    current_balance_source: Optional[str] = None
    current_balance_basis: Optional[str] = None
    account_balances: list[FinanceAccountStatus]
    total_bank_inflow: float
    total_bank_outflow: float
    bank_booking_count: int
    bank_covered_months: list[int]
    bank_missing_months: list[int]
    bank_period_start: Optional[str] = None
    bank_period_end: Optional[str] = None
    total_revenue_brutto: float
    total_revenue_netto: float
    total_business_expenses_netto: Optional[float] = None
    preliminary_result: Optional[float] = None
    effective_statement_totals: FinanceEffectiveStatementTotals
    annual_statement: Optional[FinanceAnnualStatement] = None
    data_sources: list[FinanceDataSource]
    expense_coverage: list[FinanceExpenseCoverageMonth]
    months: list[FinanceCockpitMonthSummary]
    data_notes: list[str]


@router.get('/finance-cockpit/summary', response_model=FinanceCockpitSummaryResponse)
async def get_finance_cockpit_summary(
    year: int = Query(..., ge=2000, le=2100),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> FinanceCockpitSummaryResponse:
    result = await fetch_finance_cockpit_summary(db, year)
    return FinanceCockpitSummaryResponse(
        year=result.year,
        current_balance_available=result.current_balance_available,
        current_balance=result.current_balance,
        current_balance_as_of=result.current_balance_as_of,
        current_balance_source=result.current_balance_source,
        current_balance_basis=result.current_balance_basis,
        account_balances=[FinanceAccountStatus(**item.__dict__) for item in result.account_balances],
        total_bank_inflow=result.total_bank_inflow,
        total_bank_outflow=result.total_bank_outflow,
        bank_booking_count=result.bank_booking_count,
        bank_covered_months=result.bank_covered_months,
        bank_missing_months=result.bank_missing_months,
        bank_period_start=result.bank_period_start,
        bank_period_end=result.bank_period_end,
        total_revenue_brutto=result.total_revenue_brutto,
        total_revenue_netto=result.total_revenue_netto,
        total_business_expenses_netto=result.total_business_expenses_netto,
        preliminary_result=result.preliminary_result,
        effective_statement_totals=FinanceEffectiveStatementTotals(**result.effective_statement_totals.__dict__),
        annual_statement=(
            FinanceAnnualStatement(**result.annual_statement.__dict__)
            if result.annual_statement
            else None
        ),
        data_sources=[FinanceDataSource(**item.__dict__) for item in result.data_sources],
        expense_coverage=[FinanceExpenseCoverageMonth(**item.__dict__) for item in result.expense_coverage],
        months=[FinanceCockpitMonthSummary(**item.__dict__) for item in result.months],
        data_notes=result.data_notes,
    )


@router.get('/finance-cockpit/tax-payments', response_model=TaxPaymentsResponse)
async def list_finance_cockpit_tax_payments(
    year: int = Query(..., ge=2000, le=2100),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> TaxPaymentsResponse:
    result = await fetch_tax_payments(db, year)
    return TaxPaymentsResponse(
        year=result.year,
        payment_source_available=result.payment_source_available,
        payments=[TaxPaymentItem(**item.__dict__) for item in result.payments],
        summary=[TaxPaymentSummaryItem(**item.__dict__) for item in result.summary],
    )


@router.get('/finance-cockpit/total-tax-summary', response_model=TotalTaxSummaryResponse)
async def get_finance_cockpit_total_tax_summary(
    year: int = Query(..., ge=2000, le=2100),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> TotalTaxSummaryResponse:
    result = await fetch_total_tax_summary(db, year)
    return TotalTaxSummaryResponse(
        year=result.year,
        status=result.status,
        payment_source_available=result.payment_source_available,
        liabilities=[TaxLiabilityItem(**item.__dict__) for item in result.liabilities],
        summary=[TotalTaxSummaryItem(**item.__dict__) for item in result.summary],
        total_liability=result.total_liability,
        total_credited=result.total_credited,
        total_paid=result.total_paid,
        total_refunded=result.total_refunded,
        total_net_paid=result.total_net_paid,
        total_open=result.total_open,
        data_notes=result.data_notes,
    )
