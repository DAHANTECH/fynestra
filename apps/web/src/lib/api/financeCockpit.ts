import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'

export type TaxPaymentKind = 'ust' | 'oss_ust' | 'est' | 'gewst' | 'soli' | 'other_tax'
export type TaxPaymentDirection = 'payment' | 'refund'
export type TotalTaxStatus = 'final' | 'partial' | 'payments_only'

export interface TaxPaymentItem {
  id: string
  date: string
  booking_year: number
  counterparty: string
  purpose: string
  amount: number
  direction: TaxPaymentDirection
  kind: TaxPaymentKind
  period_year: number
  period_quarter: number | null
  period_month: number | null
  period_label: string
}

export interface TaxPaymentSummaryItem {
  kind: TaxPaymentKind
  paid: number
  refunded: number
  net: number
  count: number
}

export interface TaxPaymentsResponse {
  year: number
  payment_source_available: boolean
  payments: TaxPaymentItem[]
  summary: TaxPaymentSummaryItem[]
}

export interface TaxLiabilityItem {
  id: string
  tax_year: number
  kind: TaxPaymentKind
  period_label: string
  period_month: number | null
  period_quarter: number | null
  due_date: string | null
  amount: number
  credited_amount: number
  source_label: string
  source_file: string
  confidence: 'high' | 'medium' | 'low' | string
  notes: string
}

export interface TotalTaxSummaryItem {
  kind: TaxPaymentKind
  liability: number
  credited: number
  paid: number
  refunded: number
  net_paid: number
  open_amount: number | null
  confidence: 'high' | 'medium' | 'low' | string
  source_labels: string[]
}

export interface TotalTaxSummaryResponse {
  year: number
  status: TotalTaxStatus
  payment_source_available: boolean
  liabilities: TaxLiabilityItem[]
  summary: TotalTaxSummaryItem[]
  total_liability: number | null
  total_credited: number
  total_paid: number
  total_refunded: number
  total_net_paid: number
  total_open: number | null
  data_notes: string[]
}

export interface FinanceCockpitMonthSummary {
  month: number
  bank_inflow: number
  bank_outflow: number
  private_outflow: number
  revenue_brutto: number
  revenue_netto: number
  business_expenses_netto: number | null
  preliminary_result: number | null
}

export interface FinanceAnnualStatement {
  year: number
  statement_type: 'euer' | 'bwa'
  source_label: string
  source_file: string
  confidence: 'high' | 'medium' | 'low'
  income_total: number
  business_expenses_total: number
  preliminary_result: number
  notes: string
}

export interface FinanceAccountStatus {
  id: string
  label: string
  role: 'main' | 'tax_reserve' | string
  account_number: string
  iban: string
  currency: string
  balance: number | null
  balance_as_of: string | null
  source_file: string
  status: 'confirmed' | 'derived' | 'user_confirmed' | 'missing' | string
  confidence: 'high' | 'medium' | 'low' | string
  note: string
}

export interface FinanceEffectiveStatementTotals {
  revenue_netto: number | null
  business_expenses_netto: number | null
  preliminary_result: number | null
  status: 'confirmed' | 'provisional' | 'incomplete' | 'missing' | string
  source_label: string
  source_file: string
  confidence: 'high' | 'medium' | 'low' | string
  note: string
}

export interface FinanceDataSource {
  id: string
  source_type: 'drive_pdf' | 'drive_csv' | 'drive_xls' | 'bank_csv' | 'db' | 'manual' | string
  source_label: string
  source_file: string
  drive_file_id: string
  period_start: string | null
  period_end: string | null
  data_domain: string
  confidence: 'high' | 'medium' | 'low' | string
  import_status: 'ready' | 'imported' | 'needs_ocr' | 'needs_review' | 'blocked' | string
  notes: string
}

export interface FinanceExpenseCoverageMonth {
  month: number
  classified_expense_count: number
  classified_expenses_netto: number
  bank_outflow_count: number
  bank_outflow_total: number
  unmatched_outflow_count: number
  unmatched_outflow_total: number
  coverage_status: 'covered' | 'partial_classification' | 'missing_classification' | 'no_bank_data' | string
  note: string
}

export interface FinanceCockpitSummaryResponse {
  year: number
  current_balance_available: boolean
  current_balance: number | null
  current_balance_as_of: string | null
  current_balance_source: string | null
  current_balance_basis: string | null
  account_balances: FinanceAccountStatus[]
  total_bank_inflow: number
  total_bank_outflow: number
  bank_booking_count: number
  bank_covered_months: number[]
  bank_missing_months: number[]
  bank_period_start: string | null
  bank_period_end: string | null
  total_revenue_brutto: number
  total_revenue_netto: number
  total_business_expenses_netto: number | null
  preliminary_result: number | null
  effective_statement_totals: FinanceEffectiveStatementTotals
  annual_statement: FinanceAnnualStatement | null
  data_sources: FinanceDataSource[]
  expense_coverage: FinanceExpenseCoverageMonth[]
  months: FinanceCockpitMonthSummary[]
  data_notes: string[]
}

export function useFinanceCockpitSummaryQuery(year: number) {
  return useQuery({
    queryKey: ['finance-cockpit', 'summary', year],
    queryFn: ({ signal }) =>
      apiClient.get<FinanceCockpitSummaryResponse>(`/finance-cockpit/summary?year=${encodeURIComponent(year)}`, signal),
  })
}

export function useTaxPaymentsQuery(year: number) {
  return useQuery({
    queryKey: ['finance-cockpit', 'tax-payments', year],
    queryFn: ({ signal }) =>
      apiClient.get<TaxPaymentsResponse>(`/finance-cockpit/tax-payments?year=${encodeURIComponent(year)}`, signal),
  })
}

export function useTotalTaxSummaryQuery(year: number) {
  return useQuery({
    queryKey: ['finance-cockpit', 'total-tax-summary', year],
    queryFn: ({ signal }) =>
      apiClient.get<TotalTaxSummaryResponse>(`/finance-cockpit/total-tax-summary?year=${encodeURIComponent(year)}`, signal),
  })
}
