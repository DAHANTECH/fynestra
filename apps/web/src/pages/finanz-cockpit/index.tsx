import { appStorage } from '@/lib/storage'
import { StarteHier } from '@/components/erste-schritte/StarteHier'
import { useEffect, useRef, useState, type MouseEvent, type PointerEvent, type ReactNode } from 'react'
import {
  RefreshCw, X, Maximize2, ChevronDown,
} from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { useQueries, useQueryClient } from '@tanstack/react-query'
import { apiClient } from '@/lib/api/client'
import { geschaeftsverlaufDaten, geschaeftsverlaufJahre, type GeschaeftsverlaufDaten } from './geschaeftsverlaufDaten'
import { PageContainer } from '@/components/layout/PageContainer'
import { useTheme } from '@/app/providers/ThemeProvider'
import { useOverviewQuery } from '@/lib/api/overview'
import type { MetricItem } from '@/lib/api/types'
import { useWooCommerceRevenueSummary, type WooCommerceRevenueSummary } from '@/lib/api/invoices'
import { useBudgetItemsQuery, useBudgetSettingQuery, type BudgetItem } from '@/lib/api/budget'
import {
  useDocumentUploadStatusQuery,
  useSyncDocumentSource,
} from '@/lib/api/documents'
import { useIntegrationsQuery, useTestIntegration } from '@/lib/api/integrations'
import { useKontoauszugUpload } from './useKontoauszugUpload'
import { useTaxClassificationQuery, type TaxClassificationResponse } from '@/lib/api/taxReport'
import { calcKvPv, calcESt, calcGewSt, calcSoli } from '@/lib/tax/estimate2026'
import {
  useFinanceCockpitSummaryQuery,
  useTaxPaymentsQuery,
  useTotalTaxSummaryQuery,
  type FinanceAccountStatus,
  type FinanceCockpitSummaryResponse,
  type TaxPaymentKind,
  type TaxPaymentItem,
  type TaxPaymentsResponse,
  type TotalTaxSummaryResponse,
} from '@/lib/api/financeCockpit'

type Year = 2023 | 2024 | 2025 | 2026
type ChartView = 'gv' | 'st'
type PeriodMode = 'month' | 'year' | 'custom'
type ProductScope = 'month' | 'year'
type PeriodState = {
  mode: PeriodMode
  year: Year
  month: number
  from: string
  to: string
}
type SyncProgress = {
  percent: number
  label: string
  detail: string
  sources: string[]
}
type TileId =
  | 'finanzen'
  | 'fixkosten'
  | 'geschaeftsverlauf'
  | 'steuer-ruecklage'
  | 'euer'
  | 'einnahmen'
  | 'umsatzsteuer'
  | 'gesamtsteuer'
  | 'aufgaben'
  | 'einnahmen-kpi'
  | 'ausgaben-kpi'
  | 'ruecklagen-kpi'

type CockpitLayout = Record<TileId, { x: number; y: number; w: number; h: number }>
type SavedCockpitLayout = { layout: CockpitLayout; hidden: TileId[] }
type ExpenseQuality = {
  status: 'confirmed' | 'provisional' | 'incomplete' | 'missing'
  label: string
  detail: string
  amountReliable: boolean
  resultReliable: boolean
}
type PeriodSummaryTotals = {
  bankInflow: number
  bankOutflow: number
  bankDelta: number
  privateOutflow: number
  revenueBrutto: number
  revenueNetto: number
  businessExpensesNetto: number | null
  preliminaryResult: number | null
}
type VatQuality = {
  status: 'confirmed' | 'incomplete' | 'missing'
  label: string
  detail: string
  gapTax: number
  gapNetto: number
  gapCount: number
  coveragePct: number
  amountReliable: boolean
}
type VatMonthDisplayMeta = {
  value: number | null
  chartValue: number
  loaded: boolean
  hasVatData: boolean
  status: 'loading' | 'source_error' | 'missing' | 'available'
  label: string
  quality: VatQuality
}
type SourceQuality = {
  status: 'confirmed' | 'review' | 'ready' | 'missing'
  label: string
  detail: string
  count: number
}
type SavingsPotentialResult = {
  potentialBase: number | null
  taxReserve: number | null
  savings: number | null
}
type TotalTaxDisplayMeta = {
  liabilityValue: number | null
  liabilityLabel: string
  liabilitySubLabel: string
  statusNote: string | null
  confidence: string | null
  isPartial: boolean
  isPaymentsOnly: boolean
}
type MonthlyTaxReserveMeta = {
  revenueNetto: number | null
  businessExpensesNetto: number | null
  profitBasis: number | null
  profitLabel: string
  incomeTaxReserve: number | null
  incomeTaxRate: number
  incomeTaxDetail: string
  reserveQuality: 'confirmed' | 'conservative' | 'revenue_cap' | 'missing'
  vatCollected: number | null
  inputVat: number | null
  vatDue: number | null
  vatReserve: number | null
  vatIncomplete: boolean
  vatDetail: string
}
type RevenueDisplayMeta = {
  status: 'loaded' | 'missing' | 'future'
  hasData: boolean
  periodBrutto: number | null
  periodCount: number | null
  periodQuantity: number | null
  detail: string
  coveredMonths: number[]
  futureMonths: number[]
}
type FixedCostsDisplayMeta = {
  companyMonthly: number | null
  companyPeriod: number | null
  companyReliable: boolean
  privateMonthly: number | null
  privatePeriod: number | null
  privateReliable: boolean
  totalMonthly: number | null
  totalPeriod: number | null
  totalReliable: boolean
  privateSource: string
}
type AccountBalanceDisplayMeta = {
  value: number | null
  label: string
  hasValue: boolean
  isMuted: boolean
  isReview: boolean
}
type ChartThemePayload = {
  accent: string
  accentHover: string
  accentBg: string
  bg: string
  card: string
  border: string
  soft: string
  text: string
  muted: string
  faint: string
  chartGrid: string
  chartAxis: string
  chartHalo: string
  chartPoint: string
}

const CHART_BASE = `${import.meta.env.BASE_URL}tools/finanz-cockpit-beispiel`
const LAYOUT_STORAGE_KEY = 'fynestra-finanzcockpit-live-layout'
const HIDDEN_STORAGE_KEY = 'fynestra-finanzcockpit-hidden-tiles'
const SAVED_LAYOUTS_STORAGE_KEY = 'fynestra-finanzcockpit-saved-layouts'

const YEARS: Year[] = [2023, 2024, 2025, 2026]
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']
const MONTH_OPTIONS = MONTHS.map((label, index) => ({ label, value: index + 1 }))
const INCOME_TAX_RESERVE_RATE = 0.42
const TILE_LABELS: Record<TileId, string> = {
  finanzen: 'Saldo',
  fixkosten: 'Fixkosten',
  geschaeftsverlauf: 'Geschäftsverlauf',
  'steuer-ruecklage': 'Steuer-Rücklage',
  euer: 'Überschuss',
  einnahmen: 'Einnahmen',
  umsatzsteuer: 'Umsatzsteuer',
  gesamtsteuer: 'Gesamtsteuer',
  aufgaben: 'Aufgaben',
  'einnahmen-kpi': 'Einnahmen KPI',
  'ausgaben-kpi': 'Ausgaben KPI',
  'ruecklagen-kpi': 'Rücklagen KPI',
}

const TILE_ORDER: TileId[] = [
  'finanzen',
  'fixkosten',
  'geschaeftsverlauf',
  'steuer-ruecklage',
  'einnahmen',
  'gesamtsteuer',
  'umsatzsteuer',
  'euer',
  'ruecklagen-kpi',
  'aufgaben',
  'einnahmen-kpi',
  'ausgaben-kpi',
]

const DEFAULT_LAYOUT: CockpitLayout = {
  finanzen: { x: 0, y: 0, w: 6, h: 7 },
  fixkosten: { x: 0, y: 7, w: 3, h: 3 },
  geschaeftsverlauf: { x: 6, y: 0, w: 6, h: 7 },
  'steuer-ruecklage': { x: 3, y: 7, w: 3, h: 3 },
  einnahmen: { x: 0, y: 10, w: 4, h: 8 },
  gesamtsteuer: { x: 4, y: 10, w: 4, h: 8 },
  umsatzsteuer: { x: 8, y: 10, w: 4, h: 8 },
  euer: { x: 0, y: 14, w: 3, h: 2 },
  'ruecklagen-kpi': { x: 3, y: 14, w: 3, h: 2 },
  aufgaben: { x: 6, y: 14, w: 3, h: 3 },
  'einnahmen-kpi': { x: 9, y: 14, w: 3, h: 2 },
  'ausgaben-kpi': { x: 9, y: 16, w: 3, h: 2 },
}

const DEFAULT_HIDDEN_TILES: TileId[] = ['euer', 'ruecklagen-kpi', 'aufgaben', 'einnahmen-kpi', 'ausgaben-kpi']

const MIN_TILE_SIZE: Partial<Record<TileId, { w: number; h: number }>> = {}

function eur(value: number) {
  return Math.round(value).toLocaleString('de-DE')
}

function money(value: number) {
  return `${eur(value)} EUR`
}

function qty(value: number) {
  return Number.isInteger(value)
    ? value.toLocaleString('de-DE')
    : value.toLocaleString('de-DE', { maximumFractionDigits: 1 })
}

function compactAmount(value: number) {
  const rounded = Math.round(value)
  const sign = rounded < 0 ? '-' : ''
  const abs = Math.abs(rounded)
  if (abs >= 1000) return `${sign}${Math.round(abs / 1000)}k`
  return `${sign}${abs.toLocaleString('de-DE')}`
}

function signedMoney(value: number) {
  return `${value < 0 ? '-' : ''}${money(Math.abs(value))}`
}

function isYear(value: number): value is Year {
  return YEARS.includes(value as Year)
}

function dateForYear(year: Year, month: number, day: number) {
  return `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
}

function monthEndDate(year: Year, month: number) {
  return dateForYear(year, month, new Date(year, month, 0).getDate())
}

function monthDayCount(year: Year, month: number) {
  return new Date(year, month, 0).getDate()
}

function dayFromDate(value: string, fallback: number) {
  const parsed = Number(value.slice(8, 10))
  return Number.isFinite(parsed) && parsed >= 1 && parsed <= 31 ? parsed : fallback
}

function shiftDateByYears(value: string, delta: number, fallbackYear: Year) {
  const sourceYear = yearFromDate(value, fallbackYear)
  const targetYearRaw = sourceYear + delta
  if (!isYear(targetYearRaw)) return null
  const month = monthFromDate(value, 1)
  const rawDay = Number(value.slice(8, 10))
  const maxDay = new Date(targetYearRaw, month, 0).getDate()
  const day = Number.isFinite(rawDay) ? Math.min(Math.max(1, rawDay), maxDay) : 1
  return dateForYear(targetYearRaw, month, day)
}

function createPeriod(year: Year = 2026): PeriodState {
  const now = new Date()
  const currentMonth = now.getFullYear() === year ? now.getMonth() + 1 : 12
  return {
    mode: 'year',
    year,
    month: currentMonth,
    from: dateForYear(year, 1, 1),
    to: dateForYear(year, 12, 31),
  }
}

export function currentDashboardYear(today = new Date()): Year {
  const year = today.getFullYear()
  return isYear(year) ? year : YEARS[YEARS.length - 1]
}

function monthFromDate(value: string, fallback: number) {
  const month = Number(value.slice(5, 7))
  return Number.isFinite(month) && month >= 1 && month <= 12 ? month : fallback
}

function yearFromDate(value: string, fallback: Year) {
  const parsed = Number(value.slice(0, 4))
  return isYear(parsed) ? parsed : fallback
}

function calendarYearFromDate(value: string, fallback: number) {
  const parsed = Number(value.slice(0, 4))
  return Number.isFinite(parsed) && parsed >= 1900 && parsed <= 2100 ? parsed : fallback
}

export function periodMonths(period: PeriodState) {
  if (period.mode === 'year') return MONTH_OPTIONS.map(item => item.value)
  if (period.mode === 'month') return [period.month]
  const start = period.from <= period.to ? period.from : period.to
  const end = period.from <= period.to ? period.to : period.from
  const yearStart = dateForYear(period.year, 1, 1)
  const yearEnd = dateForYear(period.year, 12, 31)
  if (end < yearStart || start > yearEnd) return []
  const startYear = calendarYearFromDate(start, period.year)
  const endYear = calendarYearFromDate(end, period.year)
  if (startYear !== period.year && endYear !== period.year) return MONTH_OPTIONS.map(item => item.value)
  const firstMonth = startYear === period.year ? monthFromDate(start, 1) : 1
  const lastMonth = endYear === period.year ? monthFromDate(end, 12) : 12
  return MONTH_OPTIONS.map(item => item.value).filter(month => month >= firstMonth && month <= lastMonth)
}

export function periodIsExactFullYear(period: PeriodState) {
  if (period.mode === 'year') return true
  if (period.mode !== 'custom') return false
  const start = period.from <= period.to ? period.from : period.to
  const end = period.from <= period.to ? period.to : period.from
  return start === dateForYear(period.year, 1, 1) && end === dateForYear(period.year, 12, 31)
}

export function periodUsesMonthlyAggregates(period: PeriodState) {
  if (period.mode !== 'custom') return true
  if (periodIsExactFullYear(period)) return true

  const months = periodMonths(period)
  if (!months.length) return false

  const start = period.from <= period.to ? period.from : period.to
  const end = period.from <= period.to ? period.to : period.from
  const yearStart = dateForYear(period.year, 1, 1)
  const yearEnd = dateForYear(period.year, 12, 31)
  const clippedStart = start < yearStart ? yearStart : start
  const clippedEnd = end > yearEnd ? yearEnd : end
  const firstMonth = months[0]
  const lastMonth = months[months.length - 1]

  return clippedStart === dateForYear(period.year, firstMonth, 1)
    && clippedEnd === monthEndDate(period.year, lastMonth)
}

function periodLabel(period: PeriodState) {
  if (period.mode === 'year') return `Jahr ${period.year}`
  if (period.mode === 'month') return `${MONTHS[period.month - 1]} ${period.year}`
  return `${period.from.split('-').reverse().join('.')} - ${period.to.split('-').reverse().join('.')}`
}

export function balanceCardSubtitle(period: PeriodState, statementLabel: string | null) {
  const sourceSuffix = statementLabel ? ` · ${statementLabel}` : ''
  return `Aktueller Kontostand · Ergebniswerte: ${periodLabel(period)}${sourceSuffix}`
}

export function periodFactor(period: PeriodState) {
  if (period.mode === 'year') return 12
  if (period.mode === 'month') return 1
  const start = period.from <= period.to ? period.from : period.to
  const end = period.from <= period.to ? period.to : period.from
  const yearStart = dateForYear(period.year, 1, 1)
  const yearEnd = dateForYear(period.year, 12, 31)
  if (end < yearStart || start > yearEnd) return 0

  return periodMonths(period).reduce((factor, month) => {
    const monthStart = dateForYear(period.year, month, 1)
    const monthEnd = monthEndDate(period.year, month)
    const overlapStart = start > monthStart ? start : monthStart
    const overlapEnd = end < monthEnd ? end : monthEnd
    const overlapDays = dayFromDate(overlapEnd, monthDayCount(period.year, month)) - dayFromDate(overlapStart, 1) + 1
    return factor + Math.max(0, overlapDays) / monthDayCount(period.year, month)
  }, 0)
}

export function periodSummaryTotals(summary: FinanceCockpitSummaryResponse | undefined, period: PeriodState): PeriodSummaryTotals {
  const activeMonths = new Set(periodMonths(period))
  const canUseMonthlyRows = periodUsesMonthlyAggregates(period)
  const rows = canUseMonthlyRows ? (summary?.months ?? []).filter(row => activeMonths.has(row.month)) : []
  const useAnnualSource = periodIsExactFullYear(period)
  const annual = useAnnualSource ? summary?.annual_statement : null
  const effective = useAnnualSource ? summary?.effective_statement_totals : null
  const coverage = canUseMonthlyRows ? (summary?.expense_coverage ?? []).filter(item => activeMonths.has(item.month)) : []
  const openCoverage = coverage.filter(item => item.coverage_status === 'missing_classification' || item.coverage_status === 'partial_classification')
  const monthlyRevenueBrutto = rows.reduce((sum, row) => sum + row.revenue_brutto, 0)
  const monthlyRevenueNetto = rows.reduce((sum, row) => sum + row.revenue_netto, 0)
  const monthlyBusinessExpensesNetto = rows.reduce((sum, row) => sum + (row.business_expenses_netto ?? 0), 0)
  const monthlyPreliminaryResult = rows.reduce((sum, row) => sum + (row.preliminary_result ?? 0), 0)
  const hasEffective = Boolean(effective)
  const hasCoverage = coverage.length > 0
  const hasCoveredExpensePeriod = coverage.some(item => item.coverage_status === 'covered')
  const hasPartialExpenseEvidence = coverage.some(item => item.classified_expense_count > 0)
  const effectiveRevenueNetto = effective?.revenue_netto ?? annual?.income_total
  const effectiveBusinessExpenses = effective?.business_expenses_netto ?? annual?.business_expenses_total
  const effectivePreliminaryResult = effective?.preliminary_result ?? annual?.preliminary_result
  const effectiveIsOpen = effective?.status === 'incomplete' || effective?.status === 'missing'
  const businessExpensesNetto = hasEffective && !effectiveIsOpen
    ? effectiveBusinessExpenses ?? null
    : !hasCoverage
      ? null
      : openCoverage.length > 0
        ? monthlyBusinessExpensesNetto > 0 ? monthlyBusinessExpensesNetto : null
        : hasCoveredExpensePeriod || hasPartialExpenseEvidence
          ? monthlyBusinessExpensesNetto
          : null
  const preliminaryResult = hasEffective
    ? effectivePreliminaryResult ?? null
    : !hasCoverage || openCoverage.length > 0 || !hasCoveredExpensePeriod
      ? null
      : monthlyPreliminaryResult
  return {
    bankInflow: rows.reduce((sum, row) => sum + row.bank_inflow, 0),
    bankOutflow: rows.reduce((sum, row) => sum + row.bank_outflow, 0),
    bankDelta: rows.reduce((sum, row) => sum + row.bank_inflow - row.bank_outflow, 0),
    privateOutflow: rows.reduce((sum, row) => sum + (row.private_outflow ?? 0), 0),
    revenueBrutto: monthlyRevenueBrutto,
    revenueNetto: effectiveRevenueNetto ?? monthlyRevenueNetto,
    businessExpensesNetto,
    preliminaryResult,
  }
}

function annualStatementLabel(summary: FinanceCockpitSummaryResponse | undefined, period: PeriodState) {
  if (!periodIsExactFullYear(period) || !summary?.annual_statement) return null
  const statement = summary.annual_statement
  return `${statement.source_label} · Sicherheit ${statement.confidence}`
}

function sourceOverlapsPeriod(source: FinanceCockpitSummaryResponse['data_sources'][number], period?: PeriodState) {
  if (!period) return true
  if (source.data_domain === 'annual_statement' && !periodIsExactFullYear(period)) return false
  if (!source.period_start && !source.period_end) return true
  const start = period.from <= period.to ? period.from : period.to
  const end = period.from <= period.to ? period.to : period.from
  const sourceStart = source.period_start ?? '0000-01-01'
  const sourceEnd = source.period_end ?? '9999-12-31'
  return sourceStart <= end && sourceEnd >= start
}

function sourcesForDomain(summary: FinanceCockpitSummaryResponse | undefined, domains: string | string[], period?: PeriodState) {
  const wanted = Array.isArray(domains) ? domains : [domains]
  return (summary?.data_sources ?? [])
    .filter(source => wanted.includes(source.data_domain))
    .filter(source => sourceOverlapsPeriod(source, period))
}

export function sourceStatus(summary: FinanceCockpitSummaryResponse | undefined, domains: string | string[], period?: PeriodState) {
  const sources = sourcesForDomain(summary, domains, period)
  if (!sources.length) return { className: 'missing', label: 'Quelle fehlt' }
  const needsWork = sources.filter(source => source.import_status === 'needs_ocr' || source.import_status === 'needs_review' || source.import_status === 'blocked')
  const imported = sources.filter(source => source.import_status === 'imported')
  const ready = sources.filter(source => source.import_status === 'ready')
  const other = sources.filter(source => !['imported', 'ready', 'needs_ocr', 'needs_review', 'blocked'].includes(source.import_status))
  if (needsWork.length) {
    const confirmed = imported.length ? `${imported.length} bestätigt · ` : ''
    return { className: 'review', label: `${confirmed}${needsWork.length} prüfen` }
  }
  if (imported.length && (ready.length || other.length)) {
    const pending = ready.length + other.length
    return { className: 'ready', label: `${imported.length} bestätigt · ${pending} bereit` }
  }
  if (imported.length) return { className: 'ok', label: `${imported.length} Quelle${imported.length === 1 ? '' : 'n'} bestätigt` }
  return { className: 'ready', label: `${sources.length} Quelle${sources.length === 1 ? '' : 'n'} bereit` }
}

function SourceStatus({ summary, domains, period }: { summary: FinanceCockpitSummaryResponse | undefined; domains: string | string[]; period?: PeriodState }) {
  const status = sourceStatus(summary, domains, period)
  const sources = sourcesForDomain(summary, domains, period)
  const title = sources.length
    ? sources.map(source => `${source.source_label}: ${source.import_status}, ${source.confidence}`).join('\n')
    : 'Keine Quelle im Cockpit-Quellenregister hinterlegt.'
  return <span className={`fc-source-status ${status.className}`} title={title}>{status.label}</span>
}

const DATA_STATUS_PATTERNS = [
  /quellenregister/i,
  /ohne quellenregister/i,
  /bankbewegungsquelle fehlt/i,
  /abgleichsquellen/i,
  /pr[uü]fquellen/i,
  /quelle(?:n)? .*fehl/i,
  /fehlt/i,
  /unvollst[aä]ndig/i,
  /klassifizierung/i,
  /ocr/i,
  /review/i,
  /kein .*verkn[uü]pft/i,
  /nicht verkn[uü]pft/i,
]

function dataStatusPriority(note: string) {
  if (/klassifizierung/i.test(note)) return 0
  if (/ohne quellenregister|bankbewegungsquelle fehlt/i.test(note)) return 1
  if (/quelle(?:n)? .*fehl|fehlt|kein .*verkn[uü]pft|nicht verkn[uü]pft/i.test(note)) return 1
  if (/quellenregister/i.test(note)) return 4
  if (/pr[uü]fquellen|ocr|review/i.test(note)) return 2
  if (/abgleichsquellen/i.test(note)) return 3
  if (/unvollst[aä]ndig/i.test(note)) return 5
  return 5
}

export function dashboardDataStatusNotes(summary: FinanceCockpitSummaryResponse | undefined): string[] {
  const notes = summary?.data_notes ?? []
  const relevant = notes.filter(note => DATA_STATUS_PATTERNS.some(pattern => pattern.test(note)))
  return Array.from(new Set(relevant))
    .map((note, index) => ({ note, index }))
    .sort((left, right) => dataStatusPriority(left.note) - dataStatusPriority(right.note) || left.index - right.index)
    .slice(0, 4)
    .map(item => item.note)
}

export function obscureFinancialText(value: string, visible: boolean): string {
  if (visible) return value
  return value
    .replace(/€\s?(?:\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)\b/g, '€ ••••')
    .replace(/\b(?:\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)\s?(EUR|€)\b/g, '•••• $1')
}

export function dataStatusNoteText(note: string, visible: boolean): string {
  return obscureFinancialText(note, visible)
}

export function sourceQuality(summary: FinanceCockpitSummaryResponse | undefined, domains: string | string[], period?: PeriodState): SourceQuality {
  const sources = sourcesForDomain(summary, domains, period)
  if (!sources.length) {
    return {
      status: 'missing',
      label: 'Quelle fehlt',
      detail: 'Keine Quelle im Cockpit-Quellenregister hinterlegt.',
      count: 0,
    }
  }
  const imported = sources.filter(source => source.import_status === 'imported')
  const ready = sources.filter(source => source.import_status === 'ready')
  const other = sources.filter(source => !['imported', 'ready', 'needs_ocr', 'needs_review', 'blocked'].includes(source.import_status))
  const needsOcr = sources.filter(source => source.import_status === 'needs_ocr')
  const needsReview = sources.filter(source => source.import_status === 'needs_review' || source.import_status === 'blocked')
  const needsWork = [...needsOcr, ...needsReview]
  if (needsWork.length && imported.length) {
    return {
      status: 'review',
      label: `${imported.length} bestätigt · ${needsWork.length} prüfen`,
      detail: sources.map(source => `${source.source_label}: ${source.import_status}, ${source.confidence}`).join(' · '),
      count: sources.length,
    }
  }
  if (needsWork.length && (ready.length || other.length)) {
    return {
      status: 'review',
      label: `${ready.length + other.length} bereit · ${needsWork.length} prüfen`,
      detail: sources.map(source => `${source.source_label}: ${source.import_status}, ${source.confidence}`).join(' · '),
      count: sources.length,
    }
  }
  if (needsOcr.length) {
    return {
      status: 'review',
      label: 'OCR offen',
      detail: needsOcr.map(source => `${source.source_label}: ${source.notes || source.source_file}`).join(' · '),
      count: needsOcr.length,
    }
  }
  if (needsReview.length) {
    return {
      status: 'review',
      label: 'Quelle prüfen',
      detail: needsReview.map(source => `${source.source_label}: ${source.notes || source.source_file}`).join(' · '),
      count: needsReview.length,
    }
  }
  if (imported.length && (ready.length || other.length)) {
    return {
      status: 'ready',
      label: `${imported.length} bestätigt · ${ready.length + other.length} bereit`,
      detail: sources.map(source => `${source.source_label}: ${source.import_status}, ${source.confidence}`).join(' · '),
      count: sources.length,
    }
  }
  if (imported.length) {
    return {
      status: 'confirmed',
      label: 'Quelle bestätigt',
      detail: imported.map(source => `${source.source_label}: ${source.confidence}`).join(' · '),
      count: imported.length,
    }
  }
  return {
    status: 'ready',
    label: 'Quelle bereit',
    detail: sources.map(source => `${source.source_label}: ${source.import_status}`).join(' · '),
    count: sources.length,
  }
}

export function accountBalanceDisplayMeta(account: FinanceAccountStatus | undefined): AccountBalanceDisplayMeta {
  if (!account) {
    return { value: null, label: 'Quelle fehlt', hasValue: false, isMuted: true, isReview: false }
  }
  if (account.status === 'closed') {
    return { value: null, label: 'geschlossen', hasValue: false, isMuted: true, isReview: false }
  }
  if (account.status === 'stale') {
    return { value: null, label: 'Alter Stand', hasValue: false, isMuted: true, isReview: false }
  }
  if (account.balance === null || account.status === 'missing') {
    return { value: null, label: 'Quelle fehlt', hasValue: false, isMuted: true, isReview: false }
  }
  return {
    value: account.balance,
    label: money(account.balance),
    hasValue: true,
    isMuted: false,
    isReview: account.status === 'source_gap' || account.confidence === 'low',
  }
}

export function totalAccountBalanceDisplayValue(
  accounts: FinanceAccountStatus[] | undefined,
  fallbackBalance: number | null | undefined,
): number | null {
  const visibleBalances = (accounts ?? [])
    .map(accountBalanceDisplayMeta)
    .filter(display => display.hasValue && display.value !== null)
    .map(display => display.value as number)

  if (visibleBalances.length) {
    return visibleBalances.reduce((sum, value) => sum + value, 0)
  }

  return accounts && accounts.length > 0 ? null : fallbackBalance ?? null
}

function expenseCoverageLabel(summary: FinanceCockpitSummaryResponse | undefined, period: PeriodState) {
  if (!periodUsesMonthlyAggregates(period)) return null
  const activeMonths = new Set(periodMonths(period))
  const open = (summary?.expense_coverage ?? [])
    .filter(item => activeMonths.has(item.month))
    .filter(item => item.coverage_status === 'missing_classification' || item.coverage_status === 'partial_classification')
  if (!open.length) return null
  const count = open.reduce((sum, item) => sum + item.unmatched_outflow_count, 0)
  const amount = open.reduce((sum, item) => sum + item.unmatched_outflow_total, 0)
  return `${count} Bankabflüsse offen · ${money(amount)} unklassifiziert`
}

export function expenseQuality(summary: FinanceCockpitSummaryResponse | undefined, period: PeriodState): ExpenseQuality {
  const useAnnualSource = periodIsExactFullYear(period)
  const effective = useAnnualSource ? summary?.effective_statement_totals : null
  if (effective) {
    if (effective.status === 'incomplete' || effective.status === 'missing') {
      return {
        status: effective.status === 'missing' ? 'missing' : 'incomplete',
        label: effective.status === 'missing' ? 'Kostenquelle fehlt' : 'Kosten unvollständig',
        detail: effective.note,
        amountReliable: false,
        resultReliable: false,
      }
    }
    const provisional = effective.status === 'provisional' || effective.confidence !== 'high'
    return {
      status: provisional ? 'provisional' : 'confirmed',
      label: provisional ? 'Jahreswert vorläufig' : 'Jahreswert bestätigt',
      detail: effective.source_label,
      amountReliable: true,
      resultReliable: true,
    }
  }

  const annual = useAnnualSource ? summary?.annual_statement : null
  if (annual) {
    const provisional = annual.statement_type === 'bwa' || annual.confidence !== 'high'
    return {
      status: provisional ? 'provisional' : 'confirmed',
      label: provisional ? 'Jahreswert vorläufig' : 'Jahreswert bestätigt',
      detail: annual.source_label,
      amountReliable: true,
      resultReliable: true,
    }
  }

  if (!periodUsesMonthlyAggregates(period)) {
    return {
      status: 'missing',
      label: 'Tagesdaten fehlen',
      detail: 'Eigener Zeitraum umfasst Teilmonate; EÜR- und Bankdaten liegen hier nur als Monatsaggregate vor.',
      amountReliable: false,
      resultReliable: false,
    }
  }

  const activeMonths = new Set(periodMonths(period))
  const coverage = (summary?.expense_coverage ?? []).filter(item => activeMonths.has(item.month))
  if (!coverage.length) {
    return {
      status: 'missing',
      label: 'Kostenquelle fehlt',
      detail: 'Keine Kostenabdeckung für diesen Zeitraum gefunden.',
      amountReliable: false,
      resultReliable: false,
    }
  }

  const open = coverage.filter(item => item.coverage_status === 'missing_classification' || item.coverage_status === 'partial_classification')
  if (open.length) {
    const count = open.reduce((sum, item) => sum + item.unmatched_outflow_count, 0)
    const amount = open.reduce((sum, item) => sum + item.unmatched_outflow_total, 0)
    return {
      status: 'incomplete',
      label: 'Kosten unvollständig',
      detail: `${count} Bankabflüsse / ${money(amount)} noch nicht klassifiziert.`,
      amountReliable: false,
      resultReliable: false,
    }
  }

  const covered = coverage.some(item => item.coverage_status === 'covered')
  if (covered) {
    return {
      status: 'confirmed',
      label: 'Monatskosten bestätigt',
      detail: 'Klassifizierte Betriebsausgaben für den Zeitraum vorhanden.',
      amountReliable: true,
      resultReliable: true,
    }
  }

  return {
    status: 'missing',
    label: 'Monatskosten fehlen',
    detail: summary?.annual_statement
      ? 'Es liegt nur ein Jahresabschluss vor; keine belastbare Monatsverteilung.'
      : 'Keine Bank- oder Belegkosten für diesen Zeitraum importiert.',
    amountReliable: false,
    resultReliable: false,
  }
}

export function vatClassificationQuality(data: TaxClassificationResponse | undefined): VatQuality {
  if (!data) {
    return {
      status: 'missing',
      label: 'USt-Quelle fehlt',
      detail: 'Keine USt-Klassifizierung geladen.',
      gapTax: 0,
      gapNetto: 0,
      gapCount: 0,
      coveragePct: 0,
      amountReliable: false,
    }
  }
  if (data.total === 0) {
    return {
      status: 'missing',
      label: 'Keine USt-Daten',
      detail: 'Keine USt-relevanten Belege für diesen Zeitraum geladen.',
      gapTax: 0,
      gapNetto: 0,
      gapCount: 0,
      coveragePct: 0,
      amountReliable: false,
    }
  }
  const gapTax = data.ausgang_luecke.aktuell.ust
  const gapNetto = data.ausgang_luecke.aktuell.netto
  const gapCount = data.ausgang_luecke.aktuell.count + data.ausgang_luecke.aktuell.betrag_unbekannt.count
  const incomplete = data.unclassified > 0 || gapCount > 0 || data.coverage_pct < 100
  if (incomplete) {
    const gapPhrase = gapTax > 0
      ? `${money(gapTax)} mögliche USt-Lücke`
      : 'USt-Lücke noch nicht bezifferbar'
    return {
      status: 'incomplete',
      label: 'USt unvollständig',
      detail: `${data.unclassified} Belege offen, ${gapPhrase}.`,
      gapTax,
      gapNetto,
      gapCount,
      coveragePct: data.coverage_pct,
      amountReliable: false,
    }
  }
  return {
    status: 'confirmed',
    label: 'USt bestätigt',
    detail: 'Alle Ausgangsumsätze sind klassifiziert.',
    gapTax: 0,
    gapNetto: 0,
    gapCount: 0,
    coveragePct: data.coverage_pct,
    amountReliable: true,
  }
}

export function vatMonthDisplayMeta(
  data: TaxClassificationResponse | undefined,
  isLoading = false,
  isError = false,
): VatMonthDisplayMeta {
  const quality = vatClassificationQuality(data)
  if (isLoading) {
    return {
      value: null,
      chartValue: 0,
      loaded: false,
      hasVatData: false,
      status: 'loading',
      label: 'lädt',
      quality,
    }
  }
  if (isError) {
    return {
      value: null,
      chartValue: 0,
      loaded: false,
      hasVatData: false,
      status: 'source_error',
      label: 'Quelle nicht geladen',
      quality,
    }
  }
  if (!data || quality.status === 'missing') {
    return {
      value: null,
      chartValue: 0,
      loaded: Boolean(data),
      hasVatData: false,
      status: 'missing',
      label: data ? 'keine USt-Daten' : 'Quelle fehlt',
      quality,
    }
  }
  const value = data.ustva.summen.zahllast
  return {
    value,
    chartValue: value,
    loaded: true,
    hasVatData: true,
    status: 'available',
    label: quality.status === 'incomplete'
      ? `unvollständig (${quality.coveragePct}% klassifiziert)`
      : value < 0
        ? 'Erstattung'
        : value > 0
          ? 'offen'
          : 'keine Zahllast',
    quality,
  }
}

export function vatPaidDisplayValue({
  hasVatRows,
  paidTotal,
  hasPaymentEvidence,
  paymentsLoaded,
}: {
  hasVatRows: boolean
  paidTotal: number
  hasPaymentEvidence: boolean
  paymentsLoaded: boolean
}): number | null {
  if (!paymentsLoaded) return null
  if (hasVatRows || hasPaymentEvidence) return paidTotal
  return null
}

export function vatOpenDisplayValue({
  hasVatRows,
  dueTotal,
  paidTotal,
  periodIncomplete,
  paymentsLoaded,
}: {
  hasVatRows: boolean
  dueTotal: number
  paidTotal: number
  periodIncomplete: boolean
  paymentsLoaded: boolean
}): number | null {
  if (!hasVatRows || periodIncomplete || !paymentsLoaded) return null
  return Math.max(0, dueTotal - paidTotal)
}

// ⚠️ Bewusst gegenlaeufig zu taxPaymentPeriodMonth (s.u.): COVERS = "in welchen Monatszeilen darf eine
// Quartalszahlung erscheinen" (Quartal deckt ALLE 3 Monate, Start = (q-1)*3+1) - fuer die UVA-Mehrfach-
// zuordnung. taxPaymentPeriodMonth liefert dagegen GENAU EINEN Balken-Monat (Quartal -> Endmonat q*3) fuer
// das Jahres-Chart. Beide korrekt fuer ihren Zweck - NICHT "harmonisieren".
export function taxPaymentCoversMonth(
  payment: Pick<TaxPaymentItem, 'period_month' | 'period_quarter'>,
  month: number,
) {
  if (payment.period_month === month) return true
  if (payment.period_quarter != null) {
    const start = (payment.period_quarter - 1) * 3 + 1
    return month >= start && month <= start + 2
  }
  return payment.period_month == null && payment.period_quarter == null
}

export function taxPaymentIsExactMonth(
  payment: Pick<TaxPaymentItem, 'period_month' | 'period_quarter'>,
  month: number,
) {
  return payment.period_month === month && payment.period_quarter == null
}

export function taxPaymentQuarterLabel(payment: Pick<TaxPaymentItem, 'period_quarter' | 'period_label'>) {
  if (payment.period_quarter == null) return null
  return payment.period_label || `Q${payment.period_quarter}`
}

// Repraesentativer EINZEL-Monat einer Steuerzahlung auf der Steuerjahr-Achse (nicht Buchungsdatum):
// exakter Periodenmonat -> dieser; nur Quartal -> Quartals-Endmonat (3/6/9/12, = VZ-Faelligkeit);
// nur Jahresbezug -> Dezember. So landen ueber den Jahreswechsel gebuchte Zahlungen (z.B. 2024-VZ
// im April 2026) korrekt im Steuerjahr-Chart statt am Buchungsmonat.
// ⚠️ Quartal -> Endmonat (q*3) ist bewusst die GEGEN-Konvention zu taxPaymentCoversMonth (Start, (q-1)*3+1);
// dort braucht es alle 3 Monate, hier genau einen Balken. Siehe Hinweis bei taxPaymentCoversMonth.
export function taxPaymentPeriodMonth(payment: Pick<TaxPaymentItem, 'period_month' | 'period_quarter'>): number {
  if (payment.period_month != null) return payment.period_month
  if (payment.period_quarter != null) return payment.period_quarter * 3
  return 12
}

// Karten-Drilldown-Link (fc-cardlink). Kapselt die Navigations- + a11y-Verdrahtung (Enter/Space) an EINER
// Stelle, statt das 5-Attribut-Markup je Karte zu kopieren.
function CardLink({ to, children }: { to: string; children: ReactNode }) {
  const navigate = useNavigate()
  const go = () => navigate(to)
  return (
    <a
      className="fc-cardlink"
      role="link"
      tabIndex={0}
      style={{ cursor: 'pointer' }}
      onClick={go}
      onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go() } }}
    >{children}</a>
  )
}

export function paymentAmountDisplayValue(amount: number, paymentsLoaded: boolean): number | null {
  return paymentsLoaded ? amount : null
}

export function totalTaxRecognizedPaymentDisplayValue({
  amount,
  isWholeYear,
  paymentsLoaded,
  totalTaxLoaded,
}: {
  amount: number
  isWholeYear: boolean
  paymentsLoaded: boolean
  totalTaxLoaded: boolean
}): number | null {
  if (!paymentsLoaded) return null
  if (isWholeYear && !totalTaxLoaded) return null
  return amount
}

export function taxPaymentSourceLoaded(data: TaxPaymentsResponse | undefined, isLoading: boolean, isError: boolean): boolean {
  return Boolean(data?.payment_source_available) && !isLoading && !isError
}

function ExpenseAmount({ value, loading, quality }: { value: number | null; loading: boolean; quality: ExpenseQuality }) {
  if (loading) return <>-</>
  if (value === null) return <span className="fc-muted">{quality.label}</span>
  if (!quality.amountReliable && value === 0) return <span className="fc-muted">{quality.label}</span>
  return (
    <>
      <Amount>{money(value)}</Amount>
      {quality.status === 'incomplete' && <em className="warn">min.</em>}
      {quality.status === 'provisional' && <em className="warn">vorl.</em>}
    </>
  )
}

function ResultAmount({
  value,
  loading,
  quality,
  change,
}: {
  value: number | null
  loading: boolean
  quality: ExpenseQuality
  change?: number | null
}) {
  if (loading) return <>-</>
  if (!quality.resultReliable) return <span className="fc-muted">unklar</span>
  if (value === null) return <span className="fc-muted">unklar</span>
  return (
    <>
      <Amount>{money(value)}</Amount>
      {change !== undefined && change !== null && <em className={change >= 0 ? 'up' : 'down'}>{change >= 0 ? '↑' : '↓'}{Math.abs(change)}%</em>}
      {quality.status === 'provisional' && <em className="warn">vorl.</em>}
    </>
  )
}

function privateCostsForPeriod(
  period: PeriodState,
  items: BudgetItem[] | undefined,
  manualIncome: number | null | undefined,
) {
  const plannedMonthly = privateFixedMonthly(items, manualIncome)
  const factor = periodFactor(period)
  if (plannedMonthly !== null && factor > 0) return plannedMonthly * factor
  return null
}

export function calculateSavingsPotential(
  preliminaryResult: number | null,
  companyCosts: number | null,
  privateCosts: number | null,
  resultReliable: boolean,
): SavingsPotentialResult {
  if (!resultReliable || preliminaryResult === null || companyCosts === null || privateCosts === null) {
    return { potentialBase: null, taxReserve: null, savings: null }
  }
  const taxReserve = Math.max(0, preliminaryResult * INCOME_TAX_RESERVE_RATE)
  return {
    potentialBase: preliminaryResult,
    taxReserve,
    savings: preliminaryResult - taxReserve - companyCosts - privateCosts,
  }
}

export function comparableSavingsPotentialValue(
  value: number | null | undefined,
  period: PeriodState,
  comparePeriod: PeriodState | null,
): number | null {
  if (!comparePeriod) return null
  if (comparePeriod.year !== period.year) return null
  return value ?? null
}

export function comparisonPeriod(period: PeriodState): PeriodState | null {
  if (period.mode === 'month') {
    if (period.month > 1) {
      const month = period.month - 1
      return { ...period, month, from: dateForYear(period.year, month, 1), to: monthEndDate(period.year, month) }
    }
    const index = YEARS.indexOf(period.year)
    if (index <= 0) return null
    const year = YEARS[index - 1]
    return { mode: 'month', year, month: 12, from: dateForYear(year, 12, 1), to: monthEndDate(year, 12) }
  }
  if (period.mode === 'custom') {
    const from = shiftDateByYears(period.from, -1, period.year)
    const to = shiftDateByYears(period.to, -1, period.year)
    if (from === null || to === null) return null
    const year = yearFromDate(from, period.year)
    return { ...period, year, from, to }
  }
  const index = YEARS.indexOf(period.year)
  if (index <= 0) return null
  const year = YEARS[index - 1]
  return { ...period, year, from: dateForYear(year, 1, 1), to: dateForYear(year, 12, 31) }
}

function comparisonLabel(period: PeriodState) {
  return period.mode === 'month' ? 'Vormonat' : 'Vorjahr'
}

function pctChange(current: number | null, previous: number | null | undefined) {
  if (current === null) return null
  if (!previous) return null
  return Math.round((current - previous) / Math.abs(previous) * 1000) / 10
}

export function kpiDisplayMeta(value: number | null, previous: number | null | undefined, previousLabel = 'Vorperiode') {
  if (value === null) {
    return {
      hasValue: false,
      change: null,
      detail: 'Quelle unvollständig',
    }
  }
  const change = previous && previous !== 0
    ? Math.round((value - previous) / Math.abs(previous) * 1000) / 10
    : null
  return {
    hasValue: true,
    change,
    detail: change === null ? `Kein ${previousLabel}` : previousLabel,
  }
}

export function revenueKpiValue(
  summary: FinanceCockpitSummaryResponse | undefined,
  value: number,
  period?: PeriodState,
  asOf = new Date(),
): number | null {
  if (!summary) return null
  const hasImportedRevenueSource = sourcesForDomain(summary, 'revenue')
    .some(source => source.import_status === 'imported')
  if (!hasImportedRevenueSource) return null
  const activeMonths = period ? periodMonths(period) : []
  if (
    period
    && (
      activeMonths.length === 0
      || !periodUsesMonthlyAggregates(period)
      || (!periodIsExactFullYear(period) && activeMonths.some(month => !revenueMonthIsCovered(period.year, month, asOf)))
    )
  ) {
    return null
  }
  return value
}

export function expenseKpiValue(value: number | null | undefined, quality: ExpenseQuality | null | undefined): number | null {
  if (!quality?.amountReliable) return null
  return value ?? null
}

export function expenseResultValue(value: number | null | undefined, quality: ExpenseQuality | null | undefined): number | null {
  if (!quality?.resultReliable) return null
  return value ?? null
}

export function revenueNettoDisplayValue(
  summary: FinanceCockpitSummaryResponse | undefined,
  period: PeriodState,
  value: number,
): number | null {
  if (!summary) return null
  if (period.mode === 'custom' && periodMonths(period).length === 0) return null
  if (!periodUsesMonthlyAggregates(period)) return null
  const useAnnualSource = periodIsExactFullYear(period)
  if (useAnnualSource && summary.annual_statement) return value
  if (
    useAnnualSource
    && summary.effective_statement_totals.revenue_netto !== null
    && summary.effective_statement_totals.status !== 'missing'
  ) {
    return value
  }
  const hasImportedRevenueSource = sourcesForDomain(summary, 'revenue')
    .some(source => source.import_status === 'imported')
  return hasImportedRevenueSource ? value : null
}

export function totalTaxDisplayMeta(
  data: TotalTaxSummaryResponse | undefined,
  isWholeYear: boolean,
  year: number,
): TotalTaxDisplayMeta {
  const status = isWholeYear ? data?.status ?? 'payments_only' : 'payments_only'
  const isPartial = isWholeYear && status === 'partial'
  const isPaymentsOnly = isWholeYear && status === 'payments_only'
  const hasLiabilitySource = isWholeYear && Boolean(data) && !isPaymentsOnly && (data?.liabilities.length ?? 0) > 0
  const confidences = data?.liabilities.map(item => item.confidence) ?? []
  const confidence = confidences.includes('low')
    ? 'low'
    : confidences.includes('medium')
      ? 'medium'
      : confidences.length
        ? 'high'
        : null
  const statusNote = isPartial
    ? data?.data_notes.find(note => note.includes('fehlt')) ?? 'Finaler ESt/Soli/GewSt-Bescheid fehlt.'
    : isPaymentsOnly
      ? `Kein Steuerbescheid für ${year} hinterlegt; sichtbar sind nur die bereits geleisteten Bankzahlungen.`
      : null
  return {
    liabilityValue: hasLiabilitySource ? data?.total_liability ?? null : null,
    liabilityLabel: isPartial ? 'Teil-/Vorauszahlung' : isPaymentsOnly ? 'Steuerlastquelle' : 'Steuerlast',
    liabilitySubLabel: isPartial ? 'Teilquelle, nicht final' : isPaymentsOnly ? 'Bescheid noch offen' : 'finale Quelle',
    statusNote,
    confidence,
    isPartial,
    isPaymentsOnly,
  }
}

export function monthlyTaxReserveMeta(
  summary: FinanceCockpitSummaryResponse | undefined,
  vatData: TaxClassificationResponse | undefined,
  month: number,
): MonthlyTaxReserveMeta {
  const row = summary?.months.find(item => item.month === month)
  const revenueNetto = row?.revenue_netto ?? null
  const businessExpensesNetto = row?.business_expenses_netto ?? null
  const confirmedProfit = row?.preliminary_result ?? null
  const conservativeProfit = revenueNetto !== null && businessExpensesNetto !== null
    ? revenueNetto - businessExpensesNetto
    : null
  const revenueCapProfit = revenueNetto !== null && revenueNetto > 0 ? revenueNetto : null
  const profitBasis = confirmedProfit !== null
    ? confirmedProfit
    : conservativeProfit !== null
      ? conservativeProfit
      : revenueCapProfit
  const reserveQuality: MonthlyTaxReserveMeta['reserveQuality'] = confirmedProfit !== null
    ? 'confirmed'
    : conservativeProfit !== null
      ? 'conservative'
      : revenueCapProfit !== null
        ? 'revenue_cap'
        : 'missing'
  const incomeTaxDetail = reserveQuality === 'confirmed'
    ? 'auf vorläufigem Ergebnis'
    : reserveQuality === 'conservative'
      ? 'konservativ: nur bekannte Ausgaben abgezogen'
      : reserveQuality === 'revenue_cap'
        ? 'sehr konservativ: Ausgaben fehlen'
        : 'Gewinnbasis fehlt'
  const vatMeta = vatMonthDisplayMeta(vatData)
  const hasVat = vatMeta.hasVatData && Boolean(vatData)
  const vatCollected = hasVat ? vatData?.ustva.summen.ausgangs_ust ?? null : null
  const inputVat = hasVat ? vatData?.ustva.summen.vorsteuer_total ?? null : null
  const vatDue = hasVat ? vatData?.ustva.summen.zahllast ?? null : null
  return {
    revenueNetto,
    businessExpensesNetto,
    profitBasis,
    profitLabel: reserveQuality === 'confirmed' ? 'Gewinn' : reserveQuality === 'missing' ? 'Gewinn' : 'max. Gewinn',
    incomeTaxReserve: profitBasis !== null ? Math.max(0, profitBasis * INCOME_TAX_RESERVE_RATE) : null,
    incomeTaxRate: INCOME_TAX_RESERVE_RATE,
    incomeTaxDetail,
    reserveQuality,
    vatCollected,
    inputVat,
    vatDue,
    vatReserve: vatDue !== null ? Math.max(0, vatDue) : null,
    vatIncomplete: vatMeta.quality.status === 'incomplete',
    vatDetail: hasVat ? vatMeta.quality.detail : vatMeta.label,
  }
}

export function revenueDisplayMeta(
  data: WooCommerceRevenueSummary | undefined,
  period: PeriodState,
  asOf = new Date(),
): RevenueDisplayMeta {
  if (!data) {
    return {
      status: 'missing',
      hasData: false,
      periodBrutto: null,
      periodCount: null,
      periodQuantity: null,
      detail: 'WooCommerce-Quelle nicht geladen.',
      coveredMonths: [],
      futureMonths: [],
    }
  }
  const activeMonths = periodMonths(period)
  if (activeMonths.length === 0) {
    return {
      status: 'missing',
      hasData: false,
      periodBrutto: null,
      periodCount: null,
      periodQuantity: null,
      detail: `Zeitraum liegt nicht im geladenen Jahr ${period.year}.`,
      coveredMonths: [],
      futureMonths: [],
    }
  }
  const coveredMonths = activeMonths.filter(month => revenueMonthIsCovered(data.year, month, asOf))
  const futureMonths = activeMonths.filter(month => !revenueMonthIsCovered(data.year, month, asOf))
  if (!periodUsesMonthlyAggregates(period)) {
    return {
      status: 'missing',
      hasData: false,
      periodBrutto: null,
      periodCount: null,
      periodQuantity: null,
      detail: 'Eigener Zeitraum umfasst Teilmonate; WooCommerce-Daten liegen hier nur als Monatsaggregate vor.',
      coveredMonths,
      futureMonths,
    }
  }
  if (coveredMonths.length === 0) {
    return {
      status: 'future',
      hasData: false,
      periodBrutto: null,
      periodCount: null,
      periodQuantity: null,
      detail: 'Zeitraum liegt noch in der Zukunft.',
      coveredMonths,
      futureMonths,
    }
  }
  if (periodIsExactFullYear(period)) {
    return {
      status: 'loaded',
      hasData: true,
      periodBrutto: data.total_brutto,
      periodCount: data.total_orders,
      periodQuantity: data.total_quantity,
      detail: futureMonths.length > 0
        ? 'WooCommerce-Jahresdaten bis zum aktuellen Monat geladen.'
        : 'WooCommerce-Jahresdaten geladen.',
      coveredMonths,
      futureMonths,
    }
  }
  const periodRows = data.months.filter(row => coveredMonths.includes(row.month))
  return {
    status: 'loaded',
    hasData: true,
    periodBrutto: periodRows.reduce((sum, row) => sum + row.brutto, 0),
    periodCount: periodRows.reduce((sum, row) => sum + row.orders, 0),
    periodQuantity: periodRows.reduce((sum, row) => sum + row.quantity, 0),
    detail: futureMonths.length > 0
      ? 'WooCommerce-Periodendaten ohne zukünftige Monate geladen.'
      : 'WooCommerce-Periodendaten geladen.',
    coveredMonths,
    futureMonths,
  }
}

export function revenueUnavailableLabel(meta: RevenueDisplayMeta) {
  if (meta.status === 'future') return 'Zeitraum offen'
  if (meta.detail.includes('Teilmonate')) return 'Tagesdaten fehlen'
  return 'Quelle fehlt'
}

export function revenueUnavailableMessage(meta: RevenueDisplayMeta) {
  if (meta.status === 'future') return 'Zeitraum liegt noch in der Zukunft.'
  return meta.detail
}

function revenueMonthIsCovered(year: number, month: number, asOf: Date) {
  const currentYear = asOf.getFullYear()
  const currentMonth = asOf.getMonth() + 1
  if (year < currentYear) return true
  if (year > currentYear) return false
  return month <= currentMonth
}

export function revenueProductListState({
  data,
  revenueMeta,
  productScope,
  selectedMonthAvailable,
  selectedLabel,
  selectedQuantity,
  year,
}: {
  data: WooCommerceRevenueSummary | undefined
  revenueMeta: RevenueDisplayMeta
  productScope: ProductScope
  selectedMonthAvailable: boolean
  selectedLabel: string
  selectedQuantity: number
  year: Year
}) {
  if (!data) {
    return {
      available: false,
      totalLabel: 'Quelle fehlt',
      emptyMessage: 'WooCommerce-Quelle nicht geladen.',
    }
  }
  if (productScope === 'year') {
    return {
      available: true,
      totalLabel: `${qty(data.total_quantity)} Stk im Jahr`,
      emptyMessage: `Keine WooCommerce-Positionen für ${year} gefunden.`,
    }
  }
  if (!selectedMonthAvailable) {
    return {
      available: false,
      totalLabel: revenueMeta.status === 'future' ? 'noch nicht verfügbar' : 'unklar',
      emptyMessage: revenueMeta.status === 'future'
        ? `Zeitraum ${selectedLabel} ${year} liegt noch in der Zukunft.`
        : `Keine WooCommerce-Periodendaten für ${selectedLabel} ${year} geladen.`,
    }
  }
  return {
    available: true,
    totalLabel: `${qty(selectedQuantity)} Stk im Monat`,
    emptyMessage: `Keine WooCommerce-Positionen für ${selectedLabel} ${year} gefunden.`,
  }
}

function estimateKvPvMonthly(manualIncome: number | null | undefined) {
  if (!manualIncome || manualIncome <= 0) return null
  return Math.round(calcKvPv(manualIncome * 12, 0, false).gesMon)
}

function privateFixedMonthly(items: BudgetItem[] | undefined, manualIncome: number | null | undefined) {
  if (!items) return null
  const rows = items ?? []
  const editableItems = rows
    .filter(item => !/kv|pv|kranken|pflege|barmer/i.test(item.label))
  const editableItemTotal = editableItems
    .reduce((sum, item) => sum + item.amount, 0)
  if (!editableItems.some(item => item.amount > 0)) return null
  const kvPvMonthly = estimateKvPvMonthly(manualIncome)
  if (kvPvMonthly === null) return null
  return editableItemTotal + kvPvMonthly
}

function metricValue(metrics: MetricItem[] | undefined, key: string) {
  return metrics?.find(metric => metric.key === key)?.value ?? null
}

export function fixedCostsDisplayMeta({
  companyMonthly,
  period,
  summary,
  items,
  manualIncome,
}: {
  companyMonthly: number | null
  period: PeriodState
  summary: FinanceCockpitSummaryResponse | undefined
  items: BudgetItem[] | undefined
  manualIncome: number | null | undefined
}): FixedCostsDisplayMeta {
  const factor = periodFactor(period)
  const plannedPrivate = privateFixedMonthly(items, manualIncome)
  const detectedPrivate = periodSummaryTotals(summary, period).privateOutflow
  const companyReliable = companyMonthly !== null
  const privateReliable = plannedPrivate !== null
  const privatePeriod = plannedPrivate !== null && factor > 0
    ? plannedPrivate * factor
    : detectedPrivate > 0 && factor > 0
      ? detectedPrivate
      : null
  const privateMonthly = plannedPrivate !== null
    ? plannedPrivate
    : privatePeriod !== null && factor > 0
      ? privatePeriod / factor
      : null
  const companyPeriod = companyMonthly !== null && factor > 0 ? companyMonthly * factor : null
  const totalReliable = companyReliable && privateReliable
  return {
    companyMonthly,
    companyPeriod,
    companyReliable,
    privateMonthly,
    privatePeriod,
    privateReliable,
    totalMonthly: companyMonthly !== null && privateMonthly !== null ? companyMonthly + privateMonthly : null,
    totalPeriod: companyPeriod !== null && privatePeriod !== null ? companyPeriod + privatePeriod : null,
    totalReliable,
    privateSource: plannedPrivate !== null
      ? 'Finanzrechner-Planbasis'
      : detectedPrivate > 0
        ? 'Bank-Ist-Abgleich, keine Fixkostenbasis'
        : 'Quelle fehlt',
  }
}

function Amount({ children, className }: { children: ReactNode; className?: string }) {
  return <span className={className ? `fc-money ${className}` : 'fc-money'}>{children}</span>
}

function fmtDate(value: string | null | undefined) {
  if (!value) return 'Noch nie'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleDateString('de-DE')
}

function clampTile(id: TileId, tile: CockpitLayout[TileId]): CockpitLayout[TileId] {
  const min = MIN_TILE_SIZE[id] ?? { w: 1, h: 1 }
  const w = Math.min(12, Math.max(min.w, Math.round(tile.w)))
  const h = Math.max(min.h, Math.round(tile.h))
  return {
    x: Math.min(12 - w, Math.max(0, Math.round(tile.x))),
    y: Math.max(0, Math.round(tile.y)),
    w,
    h,
  }
}

export function tilesOverlap(a: CockpitLayout[TileId], b: CockpitLayout[TileId]) {
  return a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y
}

export function layoutHasVisibleOverlap(layout: CockpitLayout, visibleIds: TileId[] = TILE_ORDER) {
  return visibleIds.some((id, index) => (
    visibleIds.slice(index + 1).some(otherId => tilesOverlap(layout[id], layout[otherId]))
  ))
}

export function resolveLayoutCollisions(
  baseLayout: CockpitLayout,
  activeId: TileId,
  activeTile: CockpitLayout[TileId],
  visibleIds: TileId[] = TILE_ORDER,
) {
  const result = { ...baseLayout }
  result[activeId] = clampTile(activeId, activeTile)
  const visibleSet = new Set(visibleIds)
  const orderedIds = TILE_ORDER
    .filter(id => id !== activeId && visibleSet.has(id))
    .sort((a, b) => baseLayout[a].y - baseLayout[b].y || baseLayout[a].x - baseLayout[b].x || TILE_ORDER.indexOf(a) - TILE_ORDER.indexOf(b))
  const placedIds: TileId[] = visibleSet.has(activeId) ? [activeId] : []

  for (const id of orderedIds) {
    let nextTile = clampTile(id, baseLayout[id])
    let changed = true
    while (changed) {
      changed = false
      for (const placedId of placedIds) {
        const blocker = result[placedId]
        if (!tilesOverlap(nextTile, blocker)) continue
        nextTile = clampTile(id, { ...nextTile, y: blocker.y + blocker.h })
        changed = true
      }
    }
    result[id] = nextTile
    placedIds.push(id)
  }

  return result
}

export function resolveVisibleLayout(layout: CockpitLayout, visibleIds: TileId[] = TILE_ORDER) {
  return visibleIds.reduce(
    (current, id) => resolveLayoutCollisions(current, id, current[id], visibleIds),
    layout,
  )
}

function normalizeLayout(value: unknown): CockpitLayout {
  if (!value || typeof value !== 'object') return DEFAULT_LAYOUT
  const input = value as Partial<Record<TileId, Partial<CockpitLayout[TileId]>>>
  return TILE_ORDER.reduce((layout, id) => {
    const tile = input[id]
    layout[id] = clampTile(id, {
      x: Number.isFinite(tile?.x) ? Number(tile?.x) : DEFAULT_LAYOUT[id].x,
      y: Number.isFinite(tile?.y) ? Number(tile?.y) : DEFAULT_LAYOUT[id].y,
      w: Number.isFinite(tile?.w) ? Number(tile?.w) : DEFAULT_LAYOUT[id].w,
      h: Number.isFinite(tile?.h) ? Number(tile?.h) : DEFAULT_LAYOUT[id].h,
    })
    return layout
  }, {} as CockpitLayout)
}

function readJsonStorage<T>(key: string, fallback: T): T {
  if (typeof window === 'undefined') return fallback
  try {
    const raw = appStorage.getItem(key)
    return raw ? JSON.parse(raw) as T : fallback
  } catch {
    return fallback
  }
}

function MiniYear({ value, onChange }: { value: Year; onChange: (year: Year) => void }) {
  const index = YEARS.indexOf(value)
  return (
    <span className="fc-mini-year">
      <button type="button" disabled={index <= 0} onClick={() => onChange(YEARS[index - 1])}>‹</button>
      <span>{value}</span>
      <button type="button" disabled={index >= YEARS.length - 1} onClick={() => onChange(YEARS[index + 1])}>›</button>
    </span>
  )
}

function PeriodControls({
  period,
  onChange,
}: {
  period: PeriodState
  onChange: (period: PeriodState) => void
}) {
  const setMode = (mode: PeriodMode) => onChange({
    ...period,
    mode,
    from: mode === 'year' ? dateForYear(period.year, 1, 1) : period.from,
    to: mode === 'year' ? dateForYear(period.year, 12, 31) : period.to,
  })
  const setYear = (nextYear: Year) => onChange({
    ...period,
    year: nextYear,
    from: dateForYear(nextYear, 1, 1),
    to: dateForYear(nextYear, 12, 31),
  })
  const setMonth = (month: number) => onChange({
    ...period,
    mode: 'month',
    month,
    from: dateForYear(period.year, month, 1),
    to: monthEndDate(period.year, month),
  })
  const setRange = (key: 'from' | 'to', value: string) => {
    const nextYear = yearFromDate(value, period.year)
    onChange({
      ...period,
      mode: 'custom',
      year: nextYear,
      [key]: value,
    })
  }

  return (
    <div className="fc-periodbar" aria-label="Zeitraum auswählen">
      <div>
        <span>Zeitraum</span>
        <b>{periodLabel(period)}</b>
      </div>
      <div className="fc-period-actions">
        <div className="fc-seg">
          <button className={period.mode === 'month' ? 'on' : ''} type="button" onClick={() => setMode('month')}>Monatlich</button>
          <button className={period.mode === 'year' ? 'on' : ''} type="button" onClick={() => setMode('year')}>Jährlich</button>
          <button className={period.mode === 'custom' ? 'on' : ''} type="button" onClick={() => setMode('custom')}>Eigener Zeitraum</button>
        </div>
        <MiniYear value={period.year} onChange={setYear} />
        {period.mode === 'month' && (
          <select value={period.month} onChange={event => setMonth(Number(event.target.value))}>
            {MONTH_OPTIONS.map(month => <option key={month.value} value={month.value}>{month.label}</option>)}
          </select>
        )}
        {period.mode === 'custom' && (
          <div className="fc-date-range">
            <input type="date" value={period.from} onChange={event => setRange('from', event.target.value)} />
            <span>bis</span>
            <input type="date" value={period.to} onChange={event => setRange('to', event.target.value)} />
          </div>
        )}
      </div>
    </div>
  )
}

export function chartFrameSource(view: ChartView, modal = false) {
  return view === 'gv'
    ? `${CHART_BASE}/_Geschaeftsverlauf_Standalone.html#${modal ? 'embednofs' : 'embed'}`
    : `${CHART_BASE}/_Cockpit_Steuerquote_final_v2.html#embed`
}

export function chartBridgePayload(year: Year, theme: ChartThemePayload, daten?: GeschaeftsverlaufDaten) {
  return { cwYear: year, cwTheme: theme, ...(daten ? { cwData: daten } : {}) }
}

function ChartFrame({
  view,
  year,
  modal = false,
}: {
  view: ChartView
  year: Year
  modal?: boolean
}) {
  const frameRef = useRef<HTMLIFrameElement | null>(null)
  const { accent, isDark } = useTheme()
  const [frameHeight, setFrameHeight] = useState(view === 'gv' ? 620 : 560)
  const src = chartFrameSource(view, modal)
  const chartYears = geschaeftsverlaufJahre(YEARS, year)
  const chartData = useQueries({
    queries: view === 'gv' ? chartYears.map(chartYear => ({
      queryKey: ['finance-cockpit', 'summary', chartYear],
      queryFn: ({ signal }: { signal: AbortSignal }) => apiClient.get<FinanceCockpitSummaryResponse>(
        `/finance-cockpit/summary?year=${encodeURIComponent(chartYear)}`, signal),
    })) : [],
    combine: results => geschaeftsverlaufDaten(chartYears,
      Object.fromEntries(results.map((result, index) => [chartYears[index], result.data]))),
  })

  useEffect(() => {
    setFrameHeight(view === 'gv' ? 620 : 560)
  }, [view])

  useEffect(() => {
    const frame = frameRef.current
    if (!frame) return
    const timers: number[] = []
    const animationFrames: number[] = []
    const sync = () => {
      const rootStyle = getComputedStyle(document.documentElement)
      const token = (name: string) => rootStyle.getPropertyValue(name).trim()
      const theme = {
        accent: token('--color-primary-500'),
        accentHover: token('--color-primary-600'),
        accentBg: `color-mix(in srgb, ${token('--color-primary-500')} 12%, transparent)`,
        bg: token('--color-surface-raised'),
        card: token('--color-surface'),
        border: token('--color-border'),
        soft: token('--color-surface-raised'),
        text: token('--color-text-primary'),
        muted: token('--color-text-muted'),
        faint: token('--color-text-placeholder'),
        chartGrid: token('--color-border'),
        chartAxis: token('--color-text-muted'),
        chartHalo: token('--color-surface'),
        chartPoint: token('--color-surface'),
      }
      frame.contentWindow?.postMessage(chartBridgePayload(year, theme, view === 'gv' ? chartData : undefined), window.location.origin)
    }
    const scheduleSync = () => {
      sync()
      animationFrames.push(requestAnimationFrame(() => {
        sync()
        animationFrames.push(requestAnimationFrame(sync))
      }))
      timers.push(window.setTimeout(sync, 75), window.setTimeout(sync, 250))
    }
    const observer = new MutationObserver(scheduleSync)
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'style'] })
    scheduleSync()
    frame.addEventListener('load', scheduleSync)
    return () => {
      frame.removeEventListener('load', scheduleSync)
      observer.disconnect()
      timers.forEach(window.clearTimeout)
      animationFrames.forEach(cancelAnimationFrame)
    }
  }, [accent, isDark, year, src, view, chartData])

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (event.source !== frameRef.current?.contentWindow || event.origin !== window.location.origin) return
      const nextHeight = Number(event.data?.cwChartHeight)
      if (!Number.isFinite(nextHeight) || nextHeight <= 0 || modal) return
      setFrameHeight(Math.max(360, Math.ceil(nextHeight)))
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [modal])

  return (
    <iframe
      ref={frameRef}
      className={modal ? 'fc-chart-iframe modal' : 'fc-chart-iframe'}
      src={src}
      style={modal ? undefined : { height: frameHeight }}
      title={view === 'gv' ? 'Geschäftsverlauf' : 'Steuersatz'}
    />
  )
}

function FixedCostsCard({ period, onYearChange }: { period: PeriodState; onYearChange: (year: Year) => void }) {
  const overview = useOverviewQuery(period.year)
  const summary = useFinanceCockpitSummaryQuery(period.year)
  const budget = useBudgetItemsQuery()
  const budgetSetting = useBudgetSettingQuery()
  const costs = fixedCostsDisplayMeta({
    companyMonthly: metricValue(overview.data?.plan_metrics, 'plan_monthly_biz'),
    period,
    summary: summary.data,
    items: budget.data?.items,
    manualIncome: budgetSetting.data?.manual_income,
  })
  const loading = overview.isLoading || summary.isLoading || budget.isLoading || budgetSetting.isLoading

  return (
    <div className="fc-card fc-fixed">
      <h3>
        <span>Fixkosten</span>
        <span className="fc-card-head-actions">
          <SourceStatus summary={summary.data} domains={['fixed_costs', 'private_fixed_costs']} period={period} />
          <MiniYear value={period.year} onChange={onYearChange} />
        </span>
      </h3>
      <div className="fc-sub">{periodLabel(period)} · Firma & privat</div>
      <div className="fc-fixed-grid">
        <div>
          <span>Firma</span>
          <b>{overview.isLoading ? '-' : costs.companyMonthly !== null ? <Amount>{money(costs.companyMonthly)}</Amount> : <span className="fc-muted">Quelle fehlt</span>}</b>
          <small>{costs.companyMonthly !== null ? 'Vendor-Plan, betrieblich gewichtet' : 'Firmenfixkosten-Plan nicht geladen'}</small>
        </div>
        <div>
          <span>Privat</span>
          <b>{summary.isLoading || budget.isLoading || budgetSetting.isLoading ? '-' : costs.privateMonthly !== null ? <Amount>{money(costs.privateMonthly)}</Amount> : <span className="fc-muted">Quelle fehlt</span>}</b>
          <small>{costs.privateSource}</small>
        </div>
      </div>
      <div className="fc-result-row"><span>Monatliche Basis</span><b>{loading ? '-' : costs.totalReliable && costs.totalMonthly !== null ? <Amount>{money(costs.totalMonthly)}</Amount> : <span className="fc-muted">unklar</span>}</b></div>
      <div className="fc-result-row sum"><span>Aktuelle Periode</span><b>{loading ? '-' : costs.totalReliable && costs.totalPeriod !== null ? <Amount>{money(costs.totalPeriod)}</Amount> : <span className="fc-muted">unklar</span>}</b></div>
    </div>
  )
}

function FinanceAccountsCard({ period, onYearChange }: { period: PeriodState; onYearChange: (year: Year) => void }) {
  const year = period.year
  const balanceYear = currentDashboardYear()
  const summary = useFinanceCockpitSummaryQuery(year)
  const balanceSummary = useFinanceCockpitSummaryQuery(balanceYear)
  const comparePeriod = comparisonPeriod(period)
  const previousSummary = useFinanceCockpitSummaryQuery(comparePeriod?.year ?? year)
  const uploadStatus = useDocumentUploadStatusQuery()
  const fyrstStatus = uploadStatus.data?.sources.find(source => source.source === 'fyrst_csv')
  const totals = periodSummaryTotals(summary.data, period)
  const previousTotals = comparePeriod ? periodSummaryTotals(previousSummary.data, comparePeriod) : null
  const revenueValue = revenueNettoDisplayValue(summary.data, period, totals.revenueNetto)
  const previousRevenueValue = comparePeriod && previousTotals
    ? revenueNettoDisplayValue(previousSummary.data, comparePeriod, previousTotals.revenueNetto)
    : null
  const revenueChange = pctChange(revenueValue, previousRevenueValue)
  // Teiljahres-Ehrlichkeit: bei laufendem (unvollstaendigem) Jahr ist der %-Vergleich Teiljahr-vs-Volljahr
  // und damit irrefuehrend (z.B. 6 Monate 2026 vs. volles 2025 = scheinbar -71%). Dann %-Pfeil unterdruecken.
  const revenuePeriodHasFutureMonths = periodMonths(period).some(month => !revenueMonthIsCovered(period.year, month, new Date()))
  const costsQuality = expenseQuality(summary.data, period)
  const previousCostsQuality = comparePeriod ? expenseQuality(previousSummary.data, comparePeriod) : null
  const reliableExpense = expenseKpiValue(totals.businessExpensesNetto, costsQuality)
  const previousReliableExpense = previousTotals
    ? expenseKpiValue(previousTotals.businessExpensesNetto, previousCostsQuality)
    : null
  const reliableResult = expenseResultValue(totals.preliminaryResult, costsQuality)
  const previousReliableResult = previousTotals
    ? expenseResultValue(previousTotals.preliminaryResult, previousCostsQuality)
    : null
  const expenseChange = pctChange(reliableExpense, previousReliableExpense)
  const gainChange = pctChange(reliableResult, previousReliableResult)
  const statementLabel = annualStatementLabel(summary.data, period)
  const balanceData = balanceSummary.data
  const mainAccount = balanceData?.account_balances.find(account => account.role === 'main')
  const reserveAccount = balanceData?.account_balances.find(account => account.role === 'tax_reserve')
  const totalAccountBalance = totalAccountBalanceDisplayValue(
    balanceData?.account_balances,
    balanceData?.current_balance,
  )
  const balanceHint = mainAccount?.status === 'user_confirmed'
    ? 'Nutzerbestätigt · fortgeschrieben aus Kontoauszug und Bankbewegungen'
    : mainAccount?.status === 'source_gap'
      ? 'Fortgeschrieben · Bankquelle im Register prüfen'
    : balanceData?.current_balance_basis ?? (balanceData?.current_balance_available ? 'Aus Bankdaten übernommen' : 'Noch kein Kontoauszug mit Endsaldo importiert.')
  const bankPeriod = balanceData?.bank_period_start && balanceData?.bank_period_end
    ? `${fmtDate(balanceData.bank_period_start)} - ${fmtDate(balanceData.bank_period_end)}`
    : null
  const accountAmount = (account: typeof mainAccount) => {
    const display = accountBalanceDisplayMeta(account)
    return display.hasValue && display.value !== null ? <Amount>{display.label}</Amount> : display.label
  }
  const accountNote = (account: typeof mainAccount, fallback: string) => {
    if (!account) return fallback
    if (account.status === 'user_confirmed') return 'Nutzerbestätigt · fortgeschrieben'
    if (account.status === 'source_gap') return 'Fortgeschrieben · Bankquelle fehlt'
    if (account.status === 'derived') return 'Fortgeschrieben · Quelle prüfen'
    if (account.status === 'closed') return account.note || 'Unterkonto geschlossen'
    if (account.status === 'stale') return account.note || 'Alter Stand · aktuelle Quelle fehlt'
    return account.note || fallback
  }
  const accountMutedClass = (account: typeof mainAccount) => (
    accountBalanceDisplayMeta(account).isMuted
      ? 'muted missing'
      : accountBalanceDisplayMeta(account).isReview
        ? 'review'
        : ''
  )

  return (
    <div className="fc-card fc-finances">
      <h3>
        <span>Saldo</span>
        <span className="fc-card-head-actions">
          <SourceStatus summary={balanceSummary.data} domains={['account_balance', 'bank_transactions']} />
          <MiniYear value={year} onChange={onYearChange} />
        </span>
      </h3>
      <div className="fc-sub">{balanceCardSubtitle(period, statementLabel)}</div>
      <div className="fc-status-layout">
        <div className="fc-status-balance">
          <span>Gesamtsaldo</span>
          <b>{balanceSummary.isLoading ? '-' : totalAccountBalance !== null ? <Amount>{money(totalAccountBalance)}</Amount> : 'Saldo nicht importiert'}</b>
          <small>{balanceHint}</small>
        </div>
        <div className="fc-status-accounts">
          <div className={`fc-account compact ${accountMutedClass(mainAccount)}`}>
            <span>FY</span>
            <div>
              <b>{mainAccount?.label ?? 'FYRST Hauptkonto'}</b>
              <small>{accountNote(mainAccount, bankPeriod ? `Bankdaten: ${bankPeriod}` : fyrstStatus ? `Letzter Auszug: ${fmtDate(fyrstStatus.last_upload_at)} · ${fyrstStatus.item_count} Zeilen` : 'Noch kein Kontoauszug importiert')}</small>
            </div>
            <strong>{balanceSummary.isLoading ? '-' : accountAmount(mainAccount)}</strong>
          </div>
          <div className={`fc-account compact ${accountMutedClass(reserveAccount)}`}>
            <span>RL</span>
            <div>
              <b>{reserveAccount?.label ?? 'Steuer-Rücklagenkonto'}</b>
              <small>{reserveAccount?.note ?? 'Noch nicht mit Bankdaten verknüpft'}</small>
            </div>
            <strong>{balanceSummary.isLoading ? '-' : accountAmount(reserveAccount)}</strong>
          </div>
        </div>
      </div>
      <div className="fc-status-summary">
        <div>
          <span>Einnahmen</span>
          <b className="pos">{summary.isLoading ? '-' : revenueValue !== null ? <><Amount>{money(revenueValue)}</Amount> {revenueChange !== null && !revenuePeriodHasFutureMonths && <em className={revenueChange >= 0 ? 'up' : 'down'}>{revenueChange >= 0 ? '↑' : '↓'}{Math.abs(revenueChange)}%</em>}</> : <span className="fc-muted">Quelle fehlt</span>}</b>
          <small>{revenueValue !== null ? (revenuePeriodHasFutureMonths ? `${comparisonLabel(period)} · Teiljahr` : comparisonLabel(period)) : 'Einnahmenquelle nicht geladen'}</small>
        </div>
        <div>
          <span>Ausgaben</span>
          <b className="neg"><ExpenseAmount value={totals.businessExpensesNetto} loading={summary.isLoading} quality={costsQuality} /></b>
          <small>{costsQuality.amountReliable && expenseChange !== null ? `${comparisonLabel(period)} ${expenseChange <= 0 ? '↓' : '↑'}${Math.abs(expenseChange)}%` : costsQuality.detail}</small>
        </div>
        <div>
          <span>Gewinn (vorläufig)</span>
          <b className={reliableResult !== null && reliableResult >= 0 ? 'pos' : reliableResult !== null ? 'neg' : ''}>
            <ResultAmount value={totals.preliminaryResult} loading={summary.isLoading} quality={costsQuality} change={gainChange} />
          </b>
          <small>{costsQuality.resultReliable ? `Einnahmen minus Betriebsausgaben · ${comparisonLabel(period)}` : costsQuality.detail}</small>
        </div>
      </div>
    </div>
  )
}

function RevenueSalesCard({ period, onYearChange }: { period: PeriodState; onYearChange: (year: Year) => void }) {
  const year = period.year
  const initialMonth = period.mode === 'month' ? period.month : new Date().getFullYear() === year ? new Date().getMonth() + 1 : 12
  const [selectedMonth, setSelectedMonth] = useState(initialMonth)
  const [userSelectedMonth, setUserSelectedMonth] = useState(false)
  const [productScope, setProductScope] = useState<ProductScope>('month')
  useEffect(() => {
    const now = new Date()
    setSelectedMonth(period.mode === 'month' ? period.month : now.getFullYear() === year ? now.getMonth() + 1 : 12)
    setUserSelectedMonth(false)
  }, [period.mode, period.month, year])
  const revenue = useWooCommerceRevenueSummary(year)
  const sourceSummary = useFinanceCockpitSummaryQuery(year)
  const activeMonths = periodMonths(period)
  const revenueAsOf = new Date()
  const rows = MONTHS.map((label, index) => {
    const month = index + 1
    const row = revenue.data?.months.find(item => item.month === month)
    const covered = revenue.data ? revenueMonthIsCovered(year, month, revenueAsOf) : false
    return {
      month,
      label,
      covered,
      count: row?.orders ?? 0,
      quantity: row?.quantity ?? 0,
      brutto: row?.brutto ?? 0,
      netto: row?.netto ?? 0,
    }
  })
  const latestMonthWithSales = [...rows].reverse().find(row => row.covered && (row.count > 0 || row.quantity > 0))?.month ?? initialMonth
  useEffect(() => {
    if (!revenue.data || userSelectedMonth) return
    setSelectedMonth(latestMonthWithSales)
  }, [latestMonthWithSales, revenue.data, userSelectedMonth])
  const selectMonth = (month: number) => {
    setUserSelectedMonth(true)
    setSelectedMonth(month)
  }
  const revenueMeta = revenueDisplayMeta(revenue.data, period, revenueAsOf)
  const selected = rows[selectedMonth - 1] ?? rows[0]
  const max = Math.max(1, ...rows.map(row => row.brutto))
  const yearProducts = revenue.data?.products ?? []
  const monthProducts = revenue.data?.monthly_products?.[String(selected.month)] ?? []
  const selectedMonthAvailable = revenueMeta.hasData && selected.covered
  const productState = revenueProductListState({
    data: revenue.data,
    revenueMeta,
    productScope,
    selectedMonthAvailable,
    selectedLabel: selected.label,
    selectedQuantity: selected.quantity,
    year,
  })
  const shownProducts = productState.available
    ? productScope === 'year' ? yearProducts : monthProducts
    : []
  const productHeading = productScope === 'year' ? `Top-Produkte ${year}` : `Produkte ${selected.label} ${year}`
  const productTotalLabel = productState.totalLabel

  return (
    <div className="fc-card fc-revenue-card">
      <h3>
        <span>Einnahmen</span>
        <span className="fc-card-head-actions">
          <SourceStatus summary={sourceSummary.data} domains={['revenue', 'receipts']} period={period} />
          <MiniYear value={year} onChange={onYearChange} />
        </span>
      </h3>
      <div className="fc-sub">{periodLabel(period)} · WooCommerce</div>
      <div className="fc-uva-summary">
        <div><span>Umsatz</span><b>{revenue.isLoading ? '-' : revenueMeta.hasData && revenueMeta.periodBrutto !== null ? <Amount>{money(revenueMeta.periodBrutto)}</Amount> : <span className="fc-muted">Quelle fehlt</span>}</b></div>
        <div><span>Verkäufe</span><b>{revenue.isLoading ? '-' : revenueMeta.hasData && revenueMeta.periodCount !== null ? revenueMeta.periodCount.toLocaleString('de-DE') : <span className="fc-muted">unklar</span>}</b></div>
        <div><span>Produkte</span><b className="pos">{revenue.isLoading ? '-' : revenueMeta.hasData && revenueMeta.periodQuantity !== null ? qty(revenueMeta.periodQuantity) : <span className="fc-muted">unklar</span>}</b></div>
      </div>
      {!revenue.isLoading && !revenueMeta.hasData && (
        <div className="fc-ust-gap">
          <span>Einnahmen-Quelle</span>
          <b>{revenueUnavailableLabel(revenueMeta)}</b>
          <small>{revenue.isError ? 'WooCommerce-Summary konnte nicht geladen werden.' : revenueMeta.detail}</small>
        </div>
      )}
      <div className="fc-ust-chart fc-revenue-chart" aria-label={`Einnahmen ${year}`}>
        {rows.map(row => (
          <button
            type="button"
            className={`fc-ust-bar ${row.month === selectedMonth ? 'selected' : ''} ${activeMonths.includes(row.month) ? 'in-period' : ''} ${revenue.data && !row.covered ? 'future' : ''}`}
            key={row.month}
            title={!revenue.data
              ? `${row.label}: keine WooCommerce-Daten geladen`
              : row.covered
                ? `${row.label}: ${money(row.brutto)}, ${row.count} Verkäufe, ${qty(row.quantity)} Produkte`
                : `${row.label}: Zeitraum liegt noch in der Zukunft`}
            onClick={() => selectMonth(row.month)}
            onMouseEnter={() => selectMonth(row.month)}
            onFocus={() => selectMonth(row.month)}
          >
            <div className={revenue.data && !row.covered ? 'nodata' : undefined} style={{ height: row.brutto > 0 && row.covered ? `${Math.max(4, row.brutto / max * 54)}px` : 4 }} />
            <span>{row.label}</span>
            <small>{revenue.data && row.covered ? <Amount>{compactAmount(row.brutto)}</Amount> : '-'}</small>
          </button>
        ))}
      </div>
      <div className="fc-uvarow">
        <div>
          <b>{selected.label} {year}</b>
          <span>{!revenue.data
            ? 'keine WooCommerce-Daten geladen'
            : selected.covered
              ? <>{selected.count} Verkäufe · {qty(selected.quantity)} Produkte · netto <Amount>{money(selected.netto)}</Amount></>
              : 'Zeitraum liegt noch in der Zukunft'}</span>
        </div>
        <strong>{revenue.data && selected.covered ? <Amount>{money(selected.brutto)}</Amount> : <span className="fc-muted">unklar</span>}</strong>
      </div>
      <div className="fc-product-list">
        <div className="fc-product-head">
          <span>{productHeading}</span>
          <b>{productTotalLabel}</b>
        </div>
        <div className="fc-product-toggle" aria-label="Produktansicht">
          <button className={productScope === 'month' ? 'on' : ''} type="button" onClick={() => setProductScope('month')}>Monat</button>
          <button className={productScope === 'year' ? 'on' : ''} type="button" onClick={() => setProductScope('year')}>Jahr</button>
        </div>
        {revenue.isLoading && <div className="fc-product-empty">Lade WooCommerce-Produkte...</div>}
        {!revenue.isLoading && !revenueMeta.hasData && (
          <div className="fc-product-empty">{revenueUnavailableMessage(revenueMeta)}</div>
        )}
        {!revenue.isLoading && productState.available && shownProducts.length === 0 && (
          <div className="fc-product-empty">{productState.emptyMessage}</div>
        )}
        {!revenue.isLoading && shownProducts.slice(0, 4).map(product => (
          <div className="fc-product-row" key={product.label}>
            <span>{product.label}</span>
            <b>{qty(product.quantity)} Stk · <Amount>{money(product.brutto)}</Amount></b>
          </div>
        ))}
      </div>
      <CardLink to="/revenue">Zu WooCommerce-Umsätzen →</CardLink>
    </div>
  )
}

function TotalTaxCard({ period, onYearChange }: { period: PeriodState; onYearChange: (year: Year) => void }) {
  const year = period.year
  const taxPayments = useTaxPaymentsQuery(year)
  const totalTax = useTotalTaxSummaryQuery(year)
  const sourceSummary = useFinanceCockpitSummaryQuery(year)
  const relevantKinds: TaxPaymentKind[] = ['est', 'gewst', 'soli']
  const taxPaymentsLoaded = taxPaymentSourceLoaded(taxPayments.data, taxPayments.isLoading, taxPayments.isError)
  const payments = taxPaymentsLoaded
    ? (taxPayments.data?.payments ?? []).filter(payment => relevantKinds.includes(payment.kind))
    : []
  const taxSummaryByKind = new Map((totalTax.data?.summary ?? []).map(item => [item.kind, item]))
  // Monats-Rollup nur noch fuer die Top-Summe bei Teilperioden (Monat/Custom); Ganzjahr nutzt totalTax.data.
  const rows = MONTH_OPTIONS.map(month => {
    const monthPayments = payments.filter(payment => taxPaymentPeriodMonth(payment) === month.value)
    const paid = monthPayments.filter(payment => payment.direction === 'payment').reduce((sum, payment) => sum + payment.amount, 0)
    const refunded = monthPayments.filter(payment => payment.direction === 'refund').reduce((sum, payment) => sum + payment.amount, 0)
    return { month: month.value, paid, refunded }
  })
  const activeMonths = periodMonths(period)
  const periodRows = rows.filter(row => activeMonths.includes(row.month))
  const isWholeYear = periodIsExactFullYear(period)
  const totalTaxLoaded = Boolean(totalTax.data) && !totalTax.isLoading && !totalTax.isError
  const totalPaid = isWholeYear ? totalTax.data?.total_paid ?? periodRows.reduce((sum, row) => sum + row.paid, 0) : periodRows.reduce((sum, row) => sum + row.paid, 0)
  const totalRefunded = isWholeYear ? totalTax.data?.total_refunded ?? periodRows.reduce((sum, row) => sum + row.refunded, 0) : periodRows.reduce((sum, row) => sum + row.refunded, 0)
  const netPaid = isWholeYear ? totalTax.data?.total_net_paid ?? totalPaid - totalRefunded : totalPaid - totalRefunded
  const totalCredited = isWholeYear ? totalTax.data?.total_credited ?? 0 : 0
  const totalRecognizedPaid = isWholeYear ? totalCredited + netPaid : totalPaid
  const totalRecognizedPaidDisplay = totalTaxRecognizedPaymentDisplayValue({
    amount: totalRecognizedPaid,
    isWholeYear,
    paymentsLoaded: taxPaymentsLoaded,
    totalTaxLoaded,
  })
  const totalOpen = isWholeYear ? totalTax.data?.total_open : null
  const taxDisplay = totalTaxDisplayMeta(totalTax.data, isWholeYear, year)
  const totalLiability = taxDisplay.liabilityValue
  const taxIsPartial = taxDisplay.isPartial
  const taxIsPaymentsOnly = taxDisplay.isPaymentsOnly
  const { liabilitySubLabel, taxStatusNote, liabilityConfidence } = {
    liabilitySubLabel: taxDisplay.liabilitySubLabel,
    taxStatusNote: taxDisplay.statusNote,
    liabilityConfidence: taxDisplay.confidence,
  }

  // Voraussichtliche Gesamtsteuer (Schaetzung) - NUR wenn kein finaler Bescheid existiert (payments_only/partial)
  // und eine Gewinnbasis vorliegt. Reuse der Finanzrechner-Engine (calcESt/calcGewSt/calcSoli) - keine neue
  // Steuerlogik. Annahmen im Label offengelegt: zvE = vorl. Gewinn (ohne KV/PV-Abzug -> leicht konservativ-hoch),
  // GewSt-Hebesatz Berlin 410%, ledig, kein KiSt. Bewusst KEINE Jahres-Hochrechnung (Basis = erfasster Gewinn).
  const forecastProfit = isWholeYear && (taxIsPaymentsOnly || taxIsPartial) ? sourceSummary.data?.preliminary_result ?? null : null
  const forecastEst = forecastProfit != null && forecastProfit > 0 ? calcESt(forecastProfit) : null
  const forecastGewSt = forecastProfit != null && forecastProfit > 0 ? calcGewSt(forecastProfit, 410, true) : null
  const forecastSoli = forecastEst != null ? calcSoli(forecastEst, true) : null
  const forecastTotal = forecastEst != null ? forecastEst + (forecastGewSt ?? 0) + (forecastSoli ?? 0) : null

  // V4-Mischform: Festgesetzt je Steuerart (echte Bescheidwerte, sonst null = offen), Steuerquote + Delta.
  // Keine neue Steuerlogik - Festgesetzt = item.liability (gleiche Quelle wie die Steuerart-Tabelle unten).
  const festLiability = (kind: 'est' | 'gewst' | 'soli') => {
    const item = taxSummaryByKind.get(kind)
    return item && item.source_labels.length > 0 ? item.liability : null
  }
  const festEst = festLiability('est')
  const festGewSt = festLiability('gewst')
  const festSoli = festLiability('soli')
  const festCount = [festEst, festGewSt, festSoli].filter(v => v != null).length
  const festTotal = (festEst ?? 0) + (festGewSt ?? 0) + (festSoli ?? 0)
  const taxQuote = forecastTotal != null && forecastProfit != null && forecastProfit > 0
    ? Math.round((forecastTotal / forecastProfit) * 1000) / 10
    : null
  const nochOffen = forecastTotal != null ? forecastTotal - festTotal : null
  // Soli-Basis spiegelt calcSoli (min(5,5% ESt, 11,9% ueber Freigrenze 20.350) -> Milderungszone).
  const soliBasis = forecastEst == null || forecastEst === 0
    ? 'unter Freigrenze'
    : (forecastEst - 20350) * 0.119 < forecastEst * 0.055
      ? 'Milderungszone, 11,9% über 20.350 € ESt'
      : '5,5% der Einkommensteuer'

  // Leitzahl der Kappe (gross, Saldo-Stil): festgesetzte Steuerlast, sonst Schaetzung, sonst bisher bezahlt.
  const taxLoading = taxPayments.isLoading || totalTax.isLoading
  const headline = totalLiability !== null
    ? { value: totalLiability, label: taxIsPartial ? 'Festgesetzt (teilweise)' : 'Festgesetzt' }
    : forecastTotal != null
      ? { value: forecastTotal, label: 'Voraussichtlich (Schätzung)' }
      : totalRecognizedPaidDisplay != null && totalRecognizedPaidDisplay > 0
        ? { value: totalRecognizedPaidDisplay, label: 'Bisher bezahlt' }
        : null
  const headlineHint = headline == null
    ? 'Bescheid noch nicht veranlagt'
    : totalLiability !== null
      ? (totalOpen == null ? `${headline.label} · offen unklar` : totalOpen > 0 ? `${headline.label} · offen ${money(totalOpen)}` : `${headline.label} · vollständig bezahlt`)
      : headline.label

  return (
    <div className="fc-card fc-total-tax">
      <h3>
        <span>Gesamtsteuer</span>
        <span className="fc-card-head-actions">
          <SourceStatus summary={sourceSummary.data} domains="total_tax" period={period} />
          <MiniYear value={year} onChange={onYearChange} />
        </span>
      </h3>
      <div className="fc-sub">
        {periodLabel(period)} · {isWholeYear && taxIsPartial
          ? 'ESt/Soli/GewSt noch nicht final'
          : isWholeYear && taxIsPaymentsOnly
            ? 'Nur Bankzahlungen, keine Steuerlastquelle'
          : isWholeYear && totalTax.data?.liabilities.length
            ? 'Steuerlast + Bankzahlungen'
            : 'ESt, GewSt & Soli aus Bankzahlungen'}
      </div>
      {forecastTotal != null ? (
        <>
          {/* V4-Mischform: Voraussichtlich-Hero + Steuerquote, darunter Herleitungs-Ledger mit Festgesetzt-Spalte. */}
          <div className="fc-tt-hero">
            <div>
              <span className="fc-tt-lbl">Voraussichtlich {year}</span>
              <b className="fc-tt-big"><Amount>{money(forecastTotal)}</Amount></b>
              <small>{taxQuote != null ? `${taxQuote.toLocaleString('de-DE', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}% des zu versteuernden Gewinns - ` : ''}Schätzung, kein Bescheid</small>
            </div>
            <div className="fc-tt-anchor">
              <span className="fc-tt-lbl">aus Gewinn</span>
              <b className="fc-tt-mid"><Amount>{money(forecastProfit ?? 0)}</Amount></b>
            </div>
          </div>
          <div className="fc-tt-ledger">
            <div className="fc-tt-colhead"><span /><span>Voraussichtlich</span><span>Festgesetzt</span></div>
            <div className="fc-tt-gewinn"><span>Zu versteuernder Gewinn</span><b><Amount>{money(forecastProfit ?? 0)}</Amount></b></div>
            {([
              ['Einkommensteuer', '§ 32a EStG, ledig', forecastEst, festEst],
              ['Gewerbesteuer', 'Hebesatz 410%, Freibetrag 24.500', forecastGewSt, festGewSt],
              ['Solidaritätszuschlag', soliBasis, forecastSoli, festSoli],
            ] as const).map(([k, sub, v, fix]) => (
              <div className="fc-tt-step" key={k}>
                <span className="k">{k}<em>{sub}</em></span>
                <b className="v"><Amount>{money(v ?? 0)}</Amount></b>
                <b className="f">{fix == null ? <span className="fc-muted">offen</span> : <Amount>{money(fix)}</Amount>}</b>
              </div>
            ))}
            <div className="fc-tt-total">
              <span>= Gesamtsteuer</span>
              <b className="v"><Amount>{money(forecastTotal)}</Amount></b>
              <b className="f">{festCount === 3 ? <Amount>{money(festTotal)}</Amount> : festCount === 0 ? <span className="fc-muted">offen</span> : 'teilw.'}</b>
            </div>
            <div className="fc-tt-delta"><span>Noch nicht festgesetzt</span><b>ca. <Amount>{money(nochOffen ?? 0)}</Amount></b></div>
          </div>
          <p className="fc-tt-note">"Festgesetzt" = bereits vom Finanzamt veranlagt. "Voraussichtlich" = Schätzung aus dem Gewinn (Finanzrechner), ledig, ohne KiSt. ESt und GewSt additiv, ohne Anrechnung der GewSt auf die ESt (§ 35 EStG). Sobald ein Bescheid kommt, ersetzt er die Schätzung der Zeile.</p>
        </>
      ) : (
        <>
          <div className="fc-status-balance">
            <span>Gesamtsteuer {year}</span>
            <b>{taxLoading ? '-' : headline ? <Amount>{money(headline.value)}</Amount> : <span className="fc-muted">offen</span>}</b>
            <small>{headlineHint}</small>
          </div>
          {taxIsPartial && (
            <div className="fc-ust-gap">
              <span>Steuerstatus</span>
              <b>vorläufig</b>
              <small>{taxStatusNote}</small>
            </div>
          )}
          {taxIsPaymentsOnly && (
            <div className="fc-ust-gap">
              <span>Steuerstatus</span>
              <b>Bescheid offen</b>
              <small>{taxStatusNote}</small>
            </div>
          )}
        </>
      )}
      <div className="fc-tax-kinds">
        <div className="fc-tax-kinds-head"><span>Steuerart</span><span>Bescheid</span><span>Bezahlt</span><span>Offen</span></div>
        {([['est', 'ESt'], ['gewst', 'GewSt'], ['soli', 'Soli']] as const).map(([kind, label]) => {
          const item = taxSummaryByKind.get(kind)
          const recognized = item ? Math.round((item.credited + item.net_paid) * 100) / 100 : 0
          return (
            <div className="fc-tax-kinds-row" key={kind}>
              <span>{label}</span>
              <b>{totalTax.isLoading ? '-' : item && item.source_labels.length > 0 ? <Amount>{money(item.liability)}</Amount> : <span className="fc-muted">offen</span>}</b>
              <b>{taxPayments.isLoading || totalTax.isLoading ? '-' : !taxPaymentsLoaded ? <span className="fc-muted">-</span> : recognized > 0 ? <><Amount>{money(recognized)}</Amount>{item && item.credited > 0 && <em title="Vorauszahlung auf den Bescheid angerechnet">VZ</em>}</> : <span className="fc-muted">-</span>}</b>
              <b className={item && item.open_amount != null && item.open_amount > 0 ? 'neg' : item && item.open_amount === 0 ? 'pos' : ''}>{totalTax.isLoading ? '-' : item && item.open_amount != null ? <Amount>{money(item.open_amount)}</Amount> : <span className="fc-muted">unklar</span>}</b>
            </div>
          )
        })}
      </div>
      <div className="fc-tax-payments">
        <div className="fc-tax-payments-head"><span>Zahlungen {year}</span><span>{totalTax.data?.liabilities.length ? `Quelle: ${liabilityConfidence} · ${liabilitySubLabel}` : 'Bescheid noch nicht veranlagt'}</span></div>
        {!taxPaymentsLoaded ? (
          <div className="fc-tax-payments-empty">Steuerzahlungen nicht geladen</div>
        ) : payments.length === 0 ? (
          <div className="fc-tax-payments-empty">Keine ESt/GewSt/Soli-Zahlung erfasst</div>
        ) : payments.map(payment => (
          <div className="fc-tax-payments-row" key={payment.id}>
            <span>{fmtDate(payment.date)}</span>
            <span>{payment.kind.toUpperCase()}</span>
            <span>{payment.period_label}</span>
            <b className={payment.direction === 'refund' ? 'pos' : ''}>{payment.direction === 'refund' ? 'Erstattung ' : ''}<Amount>{money(payment.amount)}</Amount></b>
          </div>
        ))}
      </div>
    </div>
  )
}

function KpiCard({
  className,
  title,
  label,
  value,
  previous,
  previousLabel = 'Vorperiode',
  tone = 'neutral',
  sourceStatus,
}: {
  className: string
  title: string
  label: string
  value: number | null
  previous?: number | null
  previousLabel?: string
  tone?: 'positive' | 'negative' | 'neutral'
  sourceStatus?: ReactNode
}) {
  const meta = kpiDisplayMeta(value, previous, previousLabel)
  const { change } = meta
  const changeClass = change === null ? '' : change >= 0 ? 'pos' : 'neg'

  return (
    <div className={`fc-card fc-kpi ${className}`}>
      <h3>
        <span>{title}</span>
        {sourceStatus && <span className="fc-card-head-actions">{sourceStatus}</span>}
      </h3>
      <div className="fc-sub">{label}</div>
      <b className={tone === 'positive' ? 'pos' : tone === 'negative' ? 'neg' : ''}>
        {meta.hasValue ? <Amount>{compactAmount(value ?? 0)}</Amount> : <span className="fc-muted">unklar</span>}
      </b>
      <small>
        {!meta.hasValue ? meta.detail : change === null ? meta.detail : <>{previousLabel} <Amount>{compactAmount(previous ?? 0)}</Amount> <span className={changeClass}>{change >= 0 ? '+' : ''}{change}%</span></>}
      </small>
    </div>
  )
}

function SavingsPotentialCard({ period, onYearChange }: { period: PeriodState; onYearChange: (year: Year) => void }) {
  const summary = useFinanceCockpitSummaryQuery(period.year)
  const budget = useBudgetItemsQuery()
  const budgetSetting = useBudgetSettingQuery()
  const overview = useOverviewQuery(period.year)
  const totals = periodSummaryTotals(summary.data, period)
  const costsQuality = expenseQuality(summary.data, period)
  const fixedCosts = fixedCostsDisplayMeta({
    companyMonthly: metricValue(overview.data?.plan_metrics, 'plan_monthly_biz'),
    period,
    summary: summary.data,
    items: budget.data?.items,
    manualIncome: budgetSetting.data?.manual_income,
  })
  const potential = calculateSavingsPotential(
    totals.preliminaryResult,
    fixedCosts.companyReliable ? fixedCosts.companyPeriod : null,
    fixedCosts.privateReliable ? fixedCosts.privatePeriod : null,
    costsQuality.resultReliable,
  )
  const { potentialBase, taxReserve } = potential
  const availableAfterKnownObligations = potential.savings
  const coverPct = potentialBase !== null && availableAfterKnownObligations !== null && potentialBase > 0
    ? Math.max(0, Math.min(100, Math.round(availableAfterKnownObligations / potentialBase * 100)))
    : 0
  const loading = summary.isLoading || budget.isLoading || budgetSetting.isLoading || overview.isLoading
  const canShowPotential = !loading && availableAfterKnownObligations !== null

  return (
    <div className="fc-card fc-reserve">
      <h3>
        <span>Sparpotenzial</span>
        <span className="fc-card-head-actions">
          <SourceStatus summary={summary.data} domains={['annual_statement', 'receipts', 'fixed_costs', 'private_fixed_costs']} period={period} />
          <MiniYear value={period.year} onChange={onYearChange} />
        </span>
      </h3>
      <div className="fc-sub">{periodLabel(period)} · privat sparbar nach 42% Steuer & Fixkosten</div>
      <div className="fc-res-top">
        <b className={canShowPotential && availableAfterKnownObligations >= 0 ? 'pos' : canShowPotential ? 'neg' : ''}>
          {loading ? '-' : canShowPotential ? <Amount>{signedMoney(availableAfterKnownObligations)}</Amount> : <span className="fc-muted">unklar</span>}
        </b>
        <span>netto sparbar</span>
      </div>
      <div className="fc-track"><div style={{ width: `${canShowPotential ? coverPct : 0}%`, background: availableAfterKnownObligations !== null && availableAfterKnownObligations >= 0 ? 'var(--fc-green)' : 'var(--fc-red)' }} /></div>
      <div className="fc-vlist">
        <div><span>Gewinn (vorläufig)</span><b><ResultAmount value={totals.preliminaryResult} loading={summary.isLoading} quality={costsQuality} /></b></div>
        <div><span>42% Einkommensteuer</span><b>{summary.isLoading ? '-' : canShowPotential && taxReserve !== null ? <Amount>{money(taxReserve)}</Amount> : <span className="fc-muted">unklar</span>}</b></div>
        <div><span>Firma Fixkosten</span><b>{overview.isLoading ? '-' : fixedCosts.companyPeriod !== null ? <Amount>{money(fixedCosts.companyPeriod)}</Amount> : <span className="fc-muted">unklar</span>}</b></div>
        <div><span>Privat Fixkosten</span><b>{budget.isLoading || budgetSetting.isLoading ? '-' : fixedCosts.privateReliable && fixedCosts.privatePeriod !== null ? <Amount>{money(fixedCosts.privatePeriod)}</Amount> : <span className="fc-muted">unklar</span>}</b></div>
        <div className="sum"><span>Privat sparbar</span><b className={canShowPotential && availableAfterKnownObligations >= 0 ? 'pos' : canShowPotential ? 'neg' : ''}>{loading ? '-' : canShowPotential ? <Amount>{signedMoney(availableAfterKnownObligations)}</Amount> : <span className="fc-muted">unklar</span>}</b></div>
      </div>
      <p>{costsQuality.resultReliable && fixedCosts.totalReliable ? 'Planwert: 42% Steuerpauschale plus aktuelle Fixkostenbasis. Echte Steuerzahlungen bleiben in der Gesamtsteuer sichtbar.' : `Sparpotenzial pausiert: ${!costsQuality.resultReliable ? costsQuality.detail : 'Fixkostenquelle unvollständig.'}`}</p>
      <CardLink to="/calculator">Zum Finanzrechner →</CardLink>
    </div>
  )
}

function UstDashboardCard({ period, onYearChange }: { period: PeriodState; onYearChange: (year: Year) => void }) {
  const year = period.year
  const initialMonth = period.mode === 'month' ? period.month : new Date().getFullYear() === year ? new Date().getMonth() + 1 : 12
  const [selectedMonth, setSelectedMonth] = useState(initialMonth)
  useEffect(() => {
    const now = new Date()
    setSelectedMonth(period.mode === 'month' ? period.month : now.getFullYear() === year ? now.getMonth() + 1 : 12)
  }, [period.mode, period.month, year])

  const taxPayments = useTaxPaymentsQuery(year)
  const sourceSummary = useFinanceCockpitSummaryQuery(year)
  const vatSources = sourceQuality(sourceSummary.data, 'vat', period)
  const taxPaymentsLoaded = taxPaymentSourceLoaded(taxPayments.data, taxPayments.isLoading, taxPayments.isError)
  const ustPayments = taxPaymentsLoaded
    ? (taxPayments.data?.payments ?? []).filter(payment => payment.kind === 'ust' || payment.kind === 'oss_ust')
    : []
  const paymentCoversMonth = (payment: (typeof ustPayments)[number], month: number) => taxPaymentCoversMonth(payment, month)
  const bankPaidForMonth = (month: number) =>
    ustPayments
      .filter(payment => payment.direction === 'payment' && taxPaymentIsExactMonth(payment, month))
      .reduce((sum, payment) => sum + payment.amount, 0)
  const bankRefundForMonth = (month: number) =>
    ustPayments
      .filter(payment => payment.direction === 'refund' && taxPaymentIsExactMonth(payment, month))
      .reduce((sum, payment) => sum + payment.amount, 0)
  const coveredPaymentsForMonth = (month: number) =>
    ustPayments.filter(payment => payment.direction === 'payment' && paymentCoversMonth(payment, month))
  const quarterPaymentsForMonth = (month: number) =>
    coveredPaymentsForMonth(month).filter(payment => payment.period_quarter != null && payment.period_month == null)

  const m1  = useTaxClassificationQuery({ year, month: 1 })
  const m2  = useTaxClassificationQuery({ year, month: 2 })
  const m3  = useTaxClassificationQuery({ year, month: 3 })
  const m4  = useTaxClassificationQuery({ year, month: 4 })
  const m5  = useTaxClassificationQuery({ year, month: 5 })
  const m6  = useTaxClassificationQuery({ year, month: 6 })
  const m7  = useTaxClassificationQuery({ year, month: 7 })
  const m8  = useTaxClassificationQuery({ year, month: 8 })
  const m9  = useTaxClassificationQuery({ year, month: 9 })
  const m10 = useTaxClassificationQuery({ year, month: 10 })
  const m11 = useTaxClassificationQuery({ year, month: 11 })
  const m12 = useTaxClassificationQuery({ year, month: 12 })
  const queries = [m1, m2, m3, m4, m5, m6, m7, m8, m9, m10, m11, m12]
  const rows = queries.map((q, i) => {
    const month = i + 1
    const meta = vatMonthDisplayMeta(q.data, q.isLoading, q.isError)
    const value = meta.value
    const chartValue = meta.chartValue
    const quality = meta.quality
    const hasVatData = meta.hasVatData
    const bankPaid = bankPaidForMonth(month)
    const bankRefund = bankRefundForMonth(month)
    const quarterPayments = quarterPaymentsForMonth(month)
    const paid = bankPaid > 0 || quarterPayments.length > 0
    const state = !hasVatData ? 'nodata' : quality.status === 'incomplete' ? 'incomplete' : (value ?? 0) < 0 ? 'refund' : paid ? 'paid' : (value ?? 0) > 0 ? 'open' : 'zero'
    return {
      month,
      label: MONTHS[i],
      value,
      chartValue,
      quality,
      unclassified: q.data?.unclassified ?? 0,
      paid,
      bankPaid,
      bankRefund,
      quarterPayments,
      loaded: meta.loaded,
      hasVatData,
      displayStatus: meta.status,
      displayLabel: meta.label,
      state,
    }
  })
  const loadedRows = rows.filter(r => r.hasVatData)
  const activeMonths = periodMonths(period)
  const paymentInActivePeriod = (payment: (typeof ustPayments)[number]) => {
    if (payment.period_month != null) return activeMonths.includes(payment.period_month)
    if (payment.period_quarter != null) {
      const start = (payment.period_quarter - 1) * 3 + 1
      return [start, start + 1, start + 2].some(month => activeMonths.includes(month))
    }
    return periodIsExactFullYear(period)
  }
  const periodRows = loadedRows.filter(row => activeMonths.includes(row.month))
  const totalDue = periodRows.reduce((sum, row) => sum + (row.value ?? 0), 0)
  const totalGapTax = periodRows.reduce((sum, row) => sum + row.quality.gapTax, 0)
  const totalGapCount = periodRows.reduce((sum, row) => sum + row.quality.gapCount, 0)
  const totalGapNetto = periodRows.reduce((sum, row) => sum + row.quality.gapNetto, 0)
  const totalUnclassified = periodRows.reduce((sum, row) => sum + (row.quality.status === 'incomplete' ? row.unclassified : 0), 0)
  const periodIncomplete = periodRows.some(row => row.quality.status === 'incomplete')
  const paidTotal = ustPayments
    .filter(payment => payment.direction === 'payment' && paymentInActivePeriod(payment))
    .reduce((sum, payment) => sum + payment.amount, 0)
  const refundTotal = ustPayments
    .filter(payment => payment.direction === 'refund' && paymentInActivePeriod(payment))
    .reduce((sum, payment) => sum + payment.amount, 0)
  const hasPaymentEvidence = paidTotal > 0 || refundTotal > 0
  const paidDisplayValue = vatPaidDisplayValue({
    hasVatRows: periodRows.length > 0,
    paidTotal,
    hasPaymentEvidence,
    paymentsLoaded: taxPaymentsLoaded,
  })
  const openDisplayValue = vatOpenDisplayValue({
    hasVatRows: periodRows.length > 0,
    dueTotal: periodRows.reduce((sum, row) => sum + Math.max(0, row.value ?? 0), 0),
    paidTotal,
    periodIncomplete,
    paymentsLoaded: taxPaymentsLoaded,
  })
  const selected = rows[selectedMonth - 1] ?? rows[0]
  const maxAbs = Math.max(1, ...rows.map(row => Math.abs(row.chartValue)))
  const q1Amount = ustPayments
    .filter(payment => payment.direction === 'payment' && payment.period_quarter === 1)
    .reduce((sum, payment) => sum + payment.amount, 0)
  const q1Paid = q1Amount > 0 && [1, 2, 3].some(month => activeMonths.includes(month))
  const selectedStatus = !selected?.loaded
    ? selected?.displayLabel ?? 'Quelle fehlt'
    : !selected.hasVatData
      ? selected.displayLabel
    : selected.quality.status === 'incomplete'
      ? `unvollständig (${selected.quality.coveragePct}% klassifiziert)`
      : (selected.value ?? 0) < 0
      ? 'Erstattung'
      : selected.paid
        ? 'per Bankzahlung bezahlt'
        : (selected.value ?? 0) > 0
          ? 'offen'
          : 'keine Zahllast'

  return (
    <div className="fc-card fc-uva">
      <h3>
        <span>Umsatzsteuer</span>
        <span className="fc-card-head-actions">
          <SourceStatus summary={sourceSummary.data} domains="vat" period={period} />
          <MiniYear value={year} onChange={onYearChange} />
        </span>
      </h3>
      <div className="fc-sub">{periodLabel(period)} · Monate & Zahlungsstatus</div>
      <div className="fc-uva-summary">
        <div><span>Klassifiziert</span><b>{periodRows.length ? <><Amount>{signedMoney(totalDue)}</Amount>{periodIncomplete && <em className="warn">min.</em>}</> : '-'}</b></div>
        <div><span>Bezahlt</span><b className={paidTotal > 0 ? 'pos' : ''}>{paidDisplayValue !== null ? <Amount>{money(paidDisplayValue)}</Amount> : '-'}</b></div>
        <div><span>Offen</span><b className={periodIncomplete || !taxPaymentsLoaded || hasPaymentEvidence && !periodRows.length ? 'warn' : openDisplayValue !== null && openDisplayValue > 0 ? 'neg' : 'pos'}>{periodRows.length ? openDisplayValue !== null ? <Amount>{money(openDisplayValue)}</Amount> : <span>unklar</span> : hasPaymentEvidence ? <span>unklar</span> : '-'}</b></div>
      </div>
      {periodIncomplete && (
        <div className="fc-ust-gap">
          <span>{totalGapTax > 0 ? 'USt-Lücke' : 'Klassifizierung'}</span>
          <b>{totalGapTax > 0 ? <Amount>{money(totalGapTax)}</Amount> : 'offen'}</b>
          <small>
            {totalUnclassified} unklassifizierte Belege
            {totalGapCount > 0 ? ` · ${totalGapCount} offene Ausgangsumsätze` : ''}
            {totalGapTax > 0 ? ` · ${money(totalGapNetto)} netto noch nicht in der Zahllast enthalten` : ' · Lücke noch nicht bezifferbar'}
          </small>
        </div>
      )}
      {vatSources.status === 'review' && (
        <div className="fc-ust-gap">
          <span>USt-Quelle</span>
          <b>{vatSources.label}</b>
          <small>{vatSources.detail}</small>
        </div>
      )}
      {q1Paid && (
        <div className="fc-ust-quarter">
          <span>Q1 Bankzahlung</span>
          <b><Amount>{money(q1Amount)}</Amount></b>
          <small>Jan-März per Bankdaten erkannt</small>
        </div>
      )}
      <div className="fc-ust-chart" aria-label={`Umsatzsteuer-Zahllast ${year}`}>
        {rows.map(row => (
          <button
            type="button"
            className={`fc-ust-bar ${row.month === selectedMonth ? 'selected' : ''} ${activeMonths.includes(row.month) ? 'in-period' : ''} ${row.state}`}
            key={row.month}
            title={`${row.label}: ${row.hasVatData && row.value !== null ? signedMoney(row.value) : row.displayLabel} - ${row.state === 'incomplete' ? row.quality.detail : row.state === 'paid' ? 'bezahlt' : row.state === 'open' ? 'offen' : row.state === 'refund' ? 'Erstattung' : row.state === 'zero' ? 'keine Zahllast' : row.displayLabel}`}
            onClick={() => setSelectedMonth(row.month)}
            onMouseEnter={() => setSelectedMonth(row.month)}
            onFocus={() => setSelectedMonth(row.month)}
          >
            <div
              className={row.state}
              style={{ height: row.hasVatData ? `${Math.max(4, Math.abs(row.chartValue) / maxAbs * 54)}px` : 4 }}
            />
            <span>{row.label}</span>
            <small>{row.hasVatData && row.value !== null ? row.quality.status === 'incomplete' ? 'offen' : <Amount>{compactAmount(row.value)}</Amount> : '-'}</small>
          </button>
        ))}
      </div>
      <div className="fc-ust-legend" aria-hidden="true">
        <span><i className="paid" />Bezahlt</span>
        <span><i className="open" />Offen</span>
        <span><i className="incomplete" />Unvollständig</span>
        <span><i className="refund" />Erstattung</span>
        <span><i className="nodata" />Keine Daten</span>
      </div>
      <div className="fc-uvarow">
        <div>
          <b>{selected ? `${selected.label} ${year}` : 'Kein Monat ausgewählt'}</b>
          <span>
            {selectedStatus}
            {selected?.quality.status === 'incomplete'
              ? selected.quality.gapTax > 0
                ? <> · USt-Lücke <Amount>{money(selected.quality.gapTax)}</Amount></>
                : <> · Klassifizierung offen</>
              : null}
            {selected?.bankPaid ? <> · Monatszahlung <Amount>{money(selected.bankPaid)}</Amount></> : null}
            {!selected?.bankPaid && selected?.quarterPayments.length
              ? <> · {taxPaymentQuarterLabel(selected.quarterPayments[0]) ?? 'Quartal'} Sammelzahlung</>
              : null}
            {selected?.bankRefund ? <> · Erstattung <Amount>{money(selected.bankRefund)}</Amount></> : null}
            {!selected?.bankPaid && !selected?.bankRefund && !selected?.quarterPayments.length ? ' · keine Bankzahlung verknüpft' : null}
            {refundTotal > 0 ? <> · Erstattungen im Zeitraum <Amount>{money(refundTotal)}</Amount></> : null}
          </span>
        </div>
        <strong>{selected?.hasVatData && selected.value !== null ? selected.quality.status === 'incomplete' ? <span className="warn">offen</span> : <Amount>{signedMoney(selected.value)}</Amount> : '-'}</strong>
      </div>
      <CardLink to="/umsatzsteuer-voranmeldung">Zur Voranmeldung →</CardLink>
    </div>
  )
}

function CockpitTile({
  id,
  tile,
  editing,
  children,
  onHide,
}: {
  id: TileId
  tile: CockpitLayout[TileId]
  editing: boolean
  children: ReactNode
  onHide: (id: TileId) => void
}) {
  return (
    <div
      className={`fc-tile ${editing ? 'editing' : ''}`}
      data-tile={id}
      style={{
        gridColumn: `${tile.x + 1} / span ${tile.w}`,
        gridRow: `${tile.y + 1} / span ${tile.h}`,
      }}
    >
      {editing && (
        <div className="fc-tile-controls">
          <button
            type="button"
            className="fc-tile-drag"
            data-layout-action="move"
            data-tile-id={id}
            title={`${TILE_LABELS[id]} verschieben`}
          >
            Verschieben
          </button>
          <button type="button" onClick={() => onHide(id)} title={`${TILE_LABELS[id]} ausblenden`}>Löschen</button>
        </div>
      )}
      {children}
      {editing && (
        <button
          className="fc-resize-handle"
          type="button"
          data-layout-action="resize"
          data-tile-id={id}
          title={`${TILE_LABELS[id]} Größe ändern`}
        />
      )}
    </div>
  )
}

export default function FinanzCockpitPage() {
  const queryClient = useQueryClient()
  const gridRef = useRef<HTMLDivElement | null>(null)
  const [period, setPeriod] = useState<PeriodState>(() => createPeriod(2026))
  const [chartView, setChartView] = useState<ChartView>('gv')
  const [modal, setModal] = useState<ChartView | null>(null)
  const [isSyncing, setIsSyncing] = useState(false)
  const [syncProgress, setSyncProgress] = useState<SyncProgress | null>(null)
  const [syncNote, setSyncNote] = useState<string | null>(null)
  const [layoutMode, setLayoutMode] = useState(false)
  const [layout, setLayout] = useState<CockpitLayout>(() => normalizeLayout(readJsonStorage<unknown>(LAYOUT_STORAGE_KEY, DEFAULT_LAYOUT)))
  const [hiddenTiles, setHiddenTiles] = useState<TileId[]>(() => {
    const stored = readJsonStorage<TileId[]>(HIDDEN_STORAGE_KEY, DEFAULT_HIDDEN_TILES)
    return stored.filter(id => TILE_ORDER.includes(id))
  })
  const [savedLayouts, setSavedLayouts] = useState<Record<string, SavedCockpitLayout>>(() => readJsonStorage<Record<string, SavedCockpitLayout>>(SAVED_LAYOUTS_STORAGE_KEY, {}))
  const [layoutName, setLayoutName] = useState('')
  const [selectedSavedLayout, setSelectedSavedLayout] = useState('')
  const [amountsVisible, setAmountsVisible] = useState(() => {
    if (typeof window === 'undefined') return true
    return appStorage.getItem('fynestra-finanzcockpit-amounts') !== 'hidden'
  })
  // Netto/Brutto-Modus: Brutto (Default) = USt sichtbar inkl. USt-Kachel; Netto = USt-Kachel ausgeblendet.
  const [bruttoMode, setBruttoMode] = useState(() => {
    if (typeof window === 'undefined') return true
    return appStorage.getItem('fynestra-finanzcockpit-mode') !== 'netto'
  })
  const integrations = useIntegrationsQuery()
  const testIntegration = useTestIntegration()
  const syncSource = useSyncDocumentSource()
  // Aktualisieren-Popover: zeigt je Datenquelle Stand + Aktion. Kontoauszug-Upload via geteiltem
  // Hook (gleiche Logik wie die Saldo-Karte, kein Doppel-Code). Eigenes verstecktes <input>.
  const syncUploadStatus = useDocumentUploadStatusQuery()
  const bankUpload = useKontoauszugUpload(currentDashboardYear())
  const [syncPanelOpen, setSyncPanelOpen] = useState(false)
  const [dataStatusOpen, setDataStatusOpen] = useState(false)
  const syncPanelRef = useRef<HTMLDivElement | null>(null)
  useEffect(() => {
    if (!syncPanelOpen) return
    const onDocClick = (e: globalThis.MouseEvent) => {
      if (syncPanelRef.current && !syncPanelRef.current.contains(e.target as Node)) setSyncPanelOpen(false)
    }
    document.addEventListener('mousedown', onDocClick)
    return () => document.removeEventListener('mousedown', onDocClick)
  }, [syncPanelOpen])
  // Eine Zeile im Aktualisieren-Popover: Status-Punkt + Name/Meta + Aktion. Anti-Slop: 1px-Trennung,
  // border-radius nur am Button.
  function renderSyncRow(state: 'ok' | 'warn', name: string, meta: string, actionLabel: string, onAction: () => void, busy: boolean, secondary?: { label: string; onAction: () => void }) {
    const dot = state === 'warn' ? 'var(--fc-warn, #b8860b)' : 'var(--fc-accent-hover)'
    return (
      <div key={name} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '10px 12px', borderTop: '1px solid var(--fc-border)' }}>
        <span style={{ width: 8, height: 8, borderRadius: 9999, background: dot, flex: 'none' }} aria-hidden />
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--fc-text)' }}>{name}</div>
          <div style={{ fontSize: 11, color: 'var(--fc-muted)', marginTop: 1 }}>{meta}</div>
        </div>
        {secondary && <button className="fc-btn" type="button" disabled={busy} onClick={secondary.onAction}>{secondary.label}</button>}
        <button className="fc-btn" type="button" disabled={busy} onClick={onAction}>{busy ? '...' : actionLabel}</button>
      </div>
    )
  }
  const budgetItems = useBudgetItemsQuery()
  const budgetSetting = useBudgetSettingQuery()
  const overview = useOverviewQuery(period.year)
  const lastPointerLayoutStartRef = useRef(0)

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin || !event.data) return
      const chartFrames = document.querySelectorAll<HTMLIFrameElement>('.fc-chart-iframe')
      if (![...chartFrames].some(frame => frame.contentWindow === event.source)) return
      if (event.data.cwFullscreen) setModal('gv')
      if (event.data.cwYearFromModule && YEARS.includes(event.data.cwYearFromModule)) {
        changeGlobalYear(event.data.cwYearFromModule)
      }
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [])

  const year = period.year
  const cockpitSummary = useFinanceCockpitSummaryQuery(year)
  const comparePeriod = comparisonPeriod(period)
  const previousCockpitSummary = useFinanceCockpitSummaryQuery(comparePeriod?.year ?? year)
  const previousOverview = useOverviewQuery(comparePeriod?.year ?? year)
  const periodTotals = periodSummaryTotals(cockpitSummary.data, period)
  const previousPeriodTotals = comparePeriod ? periodSummaryTotals(previousCockpitSummary.data, comparePeriod) : null
  const costsQuality = expenseQuality(cockpitSummary.data, period)
  const previousCostsQuality = comparePeriod ? expenseQuality(previousCockpitSummary.data, comparePeriod) : null
  const preliminaryResult = periodTotals.preliminaryResult
  const reliablePreliminaryResult = expenseResultValue(preliminaryResult, costsQuality)
  const previousReliablePreliminaryResult = previousPeriodTotals
    ? expenseResultValue(previousPeriodTotals.preliminaryResult, previousCostsQuality)
    : null
  const gainChange = pctChange(reliablePreliminaryResult, previousReliablePreliminaryResult)
  const euerSourceLabel = annualStatementLabel(cockpitSummary.data, period)
  const euerCoverageLabel = expenseCoverageLabel(cockpitSummary.data, period)
  const privateFixCostsForPeriod = privateCostsForPeriod(period, budgetItems.data?.items, budgetSetting.data?.manual_income)
  const previousPrivateFixCostsForPeriod = comparePeriod
    ? privateCostsForPeriod(comparePeriod, budgetItems.data?.items, budgetSetting.data?.manual_income)
    : null
  const periodCostFactor = periodFactor(period)
  const previousPeriodCostFactor = comparePeriod ? periodFactor(comparePeriod) : 0
  const companyMonthlyForPeriod = metricValue(overview.data?.plan_metrics, 'plan_monthly_biz')
  const companyFixCostsForPeriod = companyMonthlyForPeriod !== null && periodCostFactor > 0 ? companyMonthlyForPeriod * periodCostFactor : null
  const previousCompanyMonthlyForPeriod = metricValue(previousOverview.data?.plan_metrics, 'plan_monthly_biz')
  const previousCompanyFixCostsForPeriod = comparePeriod
    ? previousCompanyMonthlyForPeriod !== null && previousPeriodCostFactor > 0 ? previousCompanyMonthlyForPeriod * previousPeriodCostFactor : null
    : null
  const savingsPotential = calculateSavingsPotential(
    preliminaryResult,
    companyFixCostsForPeriod,
    privateFixCostsForPeriod,
    costsQuality.resultReliable,
  )
  const reliableSavingsPotential = savingsPotential.savings
  const previousSavingsPotential = previousPeriodTotals && previousCostsQuality
    ? calculateSavingsPotential(
      previousPeriodTotals.preliminaryResult,
      previousCompanyFixCostsForPeriod,
      previousPrivateFixCostsForPeriod,
      previousCostsQuality.resultReliable,
    ).savings ?? undefined
    : undefined
  const comparablePreviousSavingsPotential = comparableSavingsPotentialValue(previousSavingsPotential, period, comparePeriod)
  const revenueKpi = revenueKpiValue(cockpitSummary.data, periodTotals.revenueBrutto, period)
  const previousRevenueKpi = previousPeriodTotals
    ? revenueKpiValue(previousCockpitSummary.data, previousPeriodTotals.revenueBrutto, comparePeriod ?? undefined)
    : undefined
  const expenseKpi = expenseKpiValue(periodTotals.businessExpensesNetto, costsQuality)
  const previousExpenseKpi = previousPeriodTotals
    ? expenseKpiValue(previousPeriodTotals.businessExpensesNetto, previousCostsQuality)
    : undefined
  const euerRevenueValue = revenueNettoDisplayValue(cockpitSummary.data, period, periodTotals.revenueNetto)
  const dataStatusNotes = dashboardDataStatusNotes(cockpitSummary.data)

  useEffect(() => {
    if (typeof window === 'undefined') return
    appStorage.setItem(LAYOUT_STORAGE_KEY, JSON.stringify(layout))
  }, [layout])

  useEffect(() => {
    const visibleIds = TILE_ORDER.filter(tileId => !hiddenTiles.includes(tileId))
    setLayout(current => layoutHasVisibleOverlap(current, visibleIds)
      ? resolveVisibleLayout(current, visibleIds)
      : current)
  }, [hiddenTiles])

  useEffect(() => {
    if (typeof window === 'undefined') return
    appStorage.setItem(HIDDEN_STORAGE_KEY, JSON.stringify(hiddenTiles))
  }, [hiddenTiles])

  useEffect(() => {
    if (typeof window === 'undefined') return
    appStorage.setItem(SAVED_LAYOUTS_STORAGE_KEY, JSON.stringify(savedLayouts))
  }, [savedLayouts])

  useEffect(() => {
    if (typeof window === 'undefined') return
    appStorage.setItem('fynestra-finanzcockpit-amounts', amountsVisible ? 'visible' : 'hidden')
  }, [amountsVisible])

  useEffect(() => {
    if (typeof window === 'undefined') return
    appStorage.setItem('fynestra-finanzcockpit-mode', bruttoMode ? 'brutto' : 'netto')
  }, [bruttoMode])

  useEffect(() => {
    if (typeof document === 'undefined') return
    document.body.classList.toggle('fc-layout-editing', layoutMode)
    return () => document.body.classList.remove('fc-layout-editing')
  }, [layoutMode])

  const changeGlobalYear = (next: Year) => {
    setPeriod(current => ({
      ...current,
      year: next,
      month: current.mode === 'month' ? current.month : createPeriod(next).month,
      from: dateForYear(next, 1, 1),
      to: dateForYear(next, 12, 31),
    }))
  }

  const changePeriod = (next: PeriodState) => {
    setPeriod(next)
  }

  async function syncDashboard() {
    setIsSyncing(true)
    setSyncNote(null)
    setSyncProgress({ percent: 5, label: 'Aktualisierung startet', detail: 'Quellen und Dashboarddaten werden vorbereitet.', sources: ['Dashboard'] })
    try {
      const services = integrations.data ?? []
      const wooConfigured = services.some(item => item.service === 'woocommerce' && item.configured)
      const testableServices = services
        .filter(item => (item.service === 'stripe' || item.service === 'paypal') && item.configured && item.testable)
        .map(item => item.service)
      const sourceLabels = [
        wooConfigured ? 'WooCommerce' : null,
        ...testableServices.map(service => service === 'stripe' ? 'Stripe' : service === 'paypal' ? 'PayPal' : service),
        'Dashboarddaten',
      ].filter(Boolean) as string[]
      let wooMessage: string | null = null
      if (wooConfigured) {
        setSyncProgress({
          percent: 20,
          label: 'WooCommerce wird synchronisiert',
          detail: `Bestellungen, Beträge und Produktpositionen für ${year} werden aus WooCommerce gelesen.`,
          sources: sourceLabels,
        })
        const result = await syncSource.mutateAsync({ source: 'woocommerce', year })
        wooMessage = result.message
        setSyncProgress({
          percent: 55,
          label: 'WooCommerce übernommen',
          detail: result.message,
          sources: sourceLabels,
        })
      } else {
        setSyncProgress({
          percent: 35,
          label: 'WooCommerce übersprungen',
          detail: 'WooCommerce ist nicht als Quelle konfiguriert.',
          sources: sourceLabels,
        })
      }

      for (const [index, service] of testableServices.entries()) {
        const label = service === 'stripe' ? 'Stripe' : service === 'paypal' ? 'PayPal' : service
        setSyncProgress({
          percent: Math.min(75, 60 + index * 8),
          label: `${label} wird geprüft`,
          detail: `${label}-Verbindung wird abgefragt.`,
          sources: sourceLabels,
        })
        await testIntegration.mutateAsync(service)
      }

      setSyncProgress({
        percent: 85,
        label: 'Dashboarddaten werden neu geladen',
        detail: 'Finanzen, Einnahmen, Steuern, Fixkosten und Sync-Status werden aktualisiert.',
        sources: sourceLabels,
      })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['overview'] }),
        queryClient.invalidateQueries({ queryKey: ['bookings'] }),
        queryClient.invalidateQueries({ queryKey: ['invoices'] }),
        queryClient.invalidateQueries({ queryKey: ['woocommerce-revenue-summary'] }),
        queryClient.invalidateQueries({ queryKey: ['budget-items'] }),
        queryClient.invalidateQueries({ queryKey: ['budget-setting'] }),
        queryClient.invalidateQueries({ queryKey: ['tax-classification'] }),
        queryClient.invalidateQueries({ queryKey: ['tax-filing'] }),
        queryClient.invalidateQueries({ queryKey: ['finance-cockpit', 'summary'] }),
        queryClient.invalidateQueries({ queryKey: ['finance-cockpit', 'tax-payments'] }),
        queryClient.invalidateQueries({ queryKey: ['finance-cockpit', 'total-tax-summary'] }),
        queryClient.invalidateQueries({ queryKey: ['document-upload-status'] }),
        queryClient.invalidateQueries({ queryKey: ['integrations'] }),
      ])
      const parts = [
        wooMessage,
        testableServices.length > 0 ? `${testableServices.join(' und ')} geprüft` : null,
      ].filter(Boolean)
      setSyncProgress({
        percent: 100,
        label: 'Aktualisierung abgeschlossen',
        detail: 'Alle verfügbaren Dashboarddaten wurden neu geladen.',
        sources: sourceLabels,
      })
      setSyncNote(parts.length > 0
        ? `Dashboard aktualisiert. ${parts.join(' · ')}.`
        : 'Dashboard aktualisiert. Der Kontoauszug wird per CSV-Upload synchronisiert.')
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Synchronisierung konnte nicht vollständig abgeschlossen werden.'
      setSyncProgress({
        percent: 100,
        label: 'Aktualisierung abgebrochen',
        detail: message,
        sources: ['Dashboard'],
      })
      setSyncNote(message)
    } finally {
      setIsSyncing(false)
      window.setTimeout(() => setSyncProgress(null), 1400)
    }
  }

  function beginLayoutInteraction(id: TileId, mode: 'move' | 'resize', startX: number, startY: number, input: 'pointer' | 'mouse', onDone?: () => void) {
    const baseLayout = layout
    const origin = baseLayout[id]
    const visibleIds = TILE_ORDER.filter(tileId => !hiddenTiles.includes(tileId))
    const moveLayout = (clientX: number, clientY: number) => {
      const grid = gridRef.current
      if (!grid) return
      const rect = grid.getBoundingClientRect()
      const style = window.getComputedStyle(grid)
      const columnGap = Number.parseFloat(style.columnGap) || 0
      const rowGap = Number.parseFloat(style.rowGap) || 0
      const rowHeight = Number.parseFloat(style.gridAutoRows) || 64
      const colStep = (rect.width - columnGap * 11) / 12 + columnGap
      const rowStep = rowHeight + rowGap
      const dx = Math.round((clientX - startX) / colStep)
      const dy = Math.round((clientY - startY) / rowStep)
      const next = mode === 'move'
        ? clampTile(id, { ...origin, x: origin.x + dx, y: origin.y + dy })
        : clampTile(id, { ...origin, w: origin.w + dx, h: origin.h + dy })
      setLayout(resolveLayoutCollisions(baseLayout, id, next, visibleIds))
    }
    const onPointerMove = (event: globalThis.PointerEvent) => moveLayout(event.clientX, event.clientY)
    const onMouseMove = (event: globalThis.MouseEvent) => moveLayout(event.clientX, event.clientY)
    const cleanup = () => {
      window.removeEventListener('pointermove', onPointerMove)
      window.removeEventListener('pointerup', cleanup)
      window.removeEventListener('pointercancel', cleanup)
      window.removeEventListener('mousemove', onMouseMove)
      window.removeEventListener('mouseup', cleanup)
      document.body.classList.remove('fc-layout-interacting')
      onDone?.()
    }
    document.body.classList.add('fc-layout-interacting')
    if (input === 'pointer') {
      window.addEventListener('pointermove', onPointerMove)
      window.addEventListener('pointerup', cleanup)
      window.addEventListener('pointercancel', cleanup)
    } else {
      window.addEventListener('mousemove', onMouseMove)
      window.addEventListener('mouseup', cleanup)
    }
  }

  function startLayoutInteraction(id: TileId, mode: 'move' | 'resize', event: PointerEvent<HTMLElement> | MouseEvent<HTMLElement>) {
    event.preventDefault()
    event.stopPropagation()
    const isPointerEvent = 'pointerId' in event
    if (isPointerEvent) {
      lastPointerLayoutStartRef.current = Date.now()
    } else if (Date.now() - lastPointerLayoutStartRef.current < 500) {
      return
    }
    const grid = gridRef.current
    if (grid && isPointerEvent) {
      try {
        grid.setPointerCapture(event.pointerId)
      } catch {
        // Pointer capture is best-effort; window listeners still handle the drag.
      }
    }
    beginLayoutInteraction(id, mode, event.clientX, event.clientY, isPointerEvent ? 'pointer' : 'mouse', () => {
      if (!grid) return
      try {
        if (isPointerEvent) grid.releasePointerCapture(event.pointerId)
      } catch {
        // Capture may already be released by the browser.
      }
    })
  }

  function handleGridInteractionStart(event: PointerEvent<HTMLDivElement> | MouseEvent<HTMLDivElement>) {
    if (!layoutMode) return
    const target = event.target instanceof HTMLElement
      ? event.target.closest<HTMLElement>('[data-layout-action][data-tile-id]')
      : null
    if (target) {
      const tileId = target.dataset.tileId as TileId | undefined
      const action = target.dataset.layoutAction
      if (!tileId || !TILE_ORDER.includes(tileId) || (action !== 'move' && action !== 'resize')) return
      startLayoutInteraction(tileId, action, event)
      return
    }

    const element = event.target instanceof HTMLElement ? event.target : null
    if (!element || element.closest('button,a,input,select,textarea,[role="button"]')) return
    const tile = element.closest<HTMLElement>('[data-tile]')
    const tileId = tile?.dataset.tile as TileId | undefined
    if (!tileId || !TILE_ORDER.includes(tileId)) return
    startLayoutInteraction(tileId, 'move', event)
  }

  function hideTile(id: TileId) {
    setHiddenTiles(current => current.includes(id) ? current : [...current, id])
  }

  function restoreTile(id: TileId) {
    const nextHiddenTiles = hiddenTiles.filter(tile => tile !== id)
    const visibleIds = TILE_ORDER.filter(tileId => !nextHiddenTiles.includes(tileId))
    setLayout(current => resolveLayoutCollisions(current, id, current[id], visibleIds))
    setHiddenTiles(nextHiddenTiles)
  }

  function resetLayout() {
    setLayout(DEFAULT_LAYOUT)
    setHiddenTiles(DEFAULT_HIDDEN_TILES)
    setSelectedSavedLayout('')
  }

  function saveCurrentLayout() {
    const name = layoutName.trim()
    if (!name) return
    setSavedLayouts(current => ({ ...current, [name]: { layout, hidden: hiddenTiles } }))
    setSelectedSavedLayout(name)
    setLayoutName('')
  }

  function loadSavedLayout(name: string) {
    setSelectedSavedLayout(name)
    const saved = savedLayouts[name]
    if (!saved) return
    const nextHiddenTiles = saved.hidden.filter(id => TILE_ORDER.includes(id))
    const nextLayout = normalizeLayout(saved.layout)
    const visibleIds = TILE_ORDER.filter(id => !nextHiddenTiles.includes(id))
    setLayout(resolveVisibleLayout(nextLayout, visibleIds))
    setHiddenTiles(nextHiddenTiles)
  }

  function deleteSavedLayout() {
    if (!selectedSavedLayout) return
    setSavedLayouts(current => {
      const next = { ...current }
      delete next[selectedSavedLayout]
      return next
    })
    setSelectedSavedLayout('')
  }

  const tileContent: Record<TileId, ReactNode> = {
    finanzen: <FinanceAccountsCard period={period} onYearChange={changeGlobalYear} />,
    fixkosten: <FixedCostsCard period={period} onYearChange={changeGlobalYear} />,
    geschaeftsverlauf: (
      <div className="fc-card fc-chart-card">
        <div className="fc-chart-head">
          <h3>Geschäftsverlauf</h3>
          <div className="fc-chart-actions">
            <div className="fc-seg">
              <button className={chartView === 'gv' ? 'on' : ''} type="button" onClick={() => setChartView('gv')}>Geschäftsverlauf</button>
              <button className={chartView === 'st' ? 'on' : ''} type="button" onClick={() => setChartView('st')}>Steuersatz</button>
            </div>
            <button className="fc-full" type="button" onClick={() => setModal(chartView)} title="Vollbild" aria-label="Vollbild">
              <Maximize2 size={13} />
            </button>
          </div>
        </div>
        <ChartFrame view={chartView} year={year} />
        {!amountsVisible && <div className="fc-chart-privacy" aria-hidden="true" />}
      </div>
    ),
    'steuer-ruecklage': <SavingsPotentialCard period={period} onYearChange={changeGlobalYear} />,
    einnahmen: <RevenueSalesCard period={period} onYearChange={changeGlobalYear} />,
    gesamtsteuer: <TotalTaxCard period={period} onYearChange={changeGlobalYear} />,
    umsatzsteuer: <UstDashboardCard period={period} onYearChange={changeGlobalYear} />,
    euer: (
      <div className="fc-card fc-euer">
        <h3>
          <span>Überschuss (EÜR)</span>
          <span className="fc-card-head-actions">
            <SourceStatus summary={cockpitSummary.data} domains={['annual_statement', 'receipts']} period={period} />
            <MiniYear value={year} onChange={changeGlobalYear} />
          </span>
        </h3>
          <div className="fc-sub">{periodLabel(period)} · {euerCoverageLabel ?? euerSourceLabel ?? 'WooCommerce minus Betriebsausgaben'}</div>
          <div className="fc-vlist">
          <div><span>Betriebseinnahmen</span><b>{cockpitSummary.isLoading ? '-' : euerRevenueValue !== null ? <Amount>{money(euerRevenueValue)}</Amount> : <span className="fc-muted">Quelle fehlt</span>}</b></div>
          <div><span>Betriebsausgaben</span><b><ExpenseAmount value={periodTotals.businessExpensesNetto} loading={cockpitSummary.isLoading} quality={costsQuality} /></b></div>
          <div className="sum"><span>Gewinn (vorläufig)</span><b><ResultAmount value={preliminaryResult} loading={cockpitSummary.isLoading} quality={costsQuality} change={gainChange} /></b></div>
        </div>
        <CardLink to="/euer">Zur EÜR →</CardLink>
      </div>
    ),
    'ruecklagen-kpi': (
      <KpiCard
        className="fc-reserve-kpi"
        title="Sparpotenzial"
        label="vor Steuerbescheid"
        value={reliableSavingsPotential}
        previousLabel={comparisonLabel(period)}
        previous={comparablePreviousSavingsPotential}
        tone={!costsQuality.resultReliable || reliableSavingsPotential === null ? 'neutral' : reliableSavingsPotential >= 0 ? 'positive' : 'negative'}
        sourceStatus={<SourceStatus summary={cockpitSummary.data} domains={['annual_statement', 'receipts', 'fixed_costs', 'private_fixed_costs']} period={period} />}
      />
    ),
    aufgaben: (
      <div className="fc-card fc-tasks">
        <h3>Aufgaben</h3><div className="fc-sub">Was zu tun ist</div>
        {['Finanzen', 'Einnahmen', 'Ausgaben', 'Belege'].map(label => (
          <div className="fc-task" key={label}><div className="fc-task-title">{label}</div><a>Live-Anbindung folgt →</a></div>
        ))}
        <div className="fc-task">
          <div className="fc-task-title">Steuertermine</div>
          {['UStVA Q2 2026|10.07.', 'Zusammenf. Meldung Q2|25.07.', 'ESt-Vorauszahlung Q3|10.09.', 'UStVA Q3 2026|10.10.', 'EÜR + ESt 2025|28.02.27'].map(row => {
            const [label, date] = row.split('|')
            return <div className="fc-row" key={row}><span>{label}</span><span>{date}</span></div>
          })}
          <a>Zum Steuerkalender →</a>
        </div>
        <div className="fc-ok">Angebote: nichts zu tun</div>
      </div>
    ),
    'einnahmen-kpi': (
      <KpiCard
        className="fc-income-kpi"
        title="Einnahmen"
        label="Aktuelle Periode"
        value={revenueKpi}
        previous={previousRevenueKpi}
        previousLabel={comparisonLabel(period)}
        tone="positive"
        sourceStatus={<SourceStatus summary={cockpitSummary.data} domains="revenue" period={period} />}
      />
    ),
    'ausgaben-kpi': (
      <KpiCard
        className="fc-expenses-kpi"
        title="Ausgaben"
        label="Aktuelle Periode"
        value={expenseKpi}
        previous={previousExpenseKpi ?? undefined}
        previousLabel={comparisonLabel(period)}
        tone="negative"
        sourceStatus={<SourceStatus summary={cockpitSummary.data} domains={['annual_statement', 'receipts']} period={period} />}
      />
    ),
  }

  return (
    <PageContainer title="Finanzcockpit" description="Tracke und manage deine Finanzen.">
      <style>{cockpitCss}</style>
      <StarteHier startseite />
      <div className={`fc-cockpit ${amountsVisible ? '' : 'fc-amounts-hidden'} ${isSyncing ? 'fc-syncing' : ''}`}>
        <div className="fc-demo">Echte Datenquellen: Bankbewegungen aus DATEV-Import, WooCommerce-Umsätze, klassifizierte Betriebsausgaben und erkannte Steuerzahlungen. Fehlende Salden werden nicht geschätzt.</div>
        <div className="fc-shell">
          <div className="fc-head">
            <div className="fc-spacer" />
            <div className="fc-privacy-toggle" aria-label="Brutto oder Netto" title="Netto blendet die Umsatzsteuer-Kachel aus">
              <button className={bruttoMode ? 'on' : ''} type="button" onClick={() => setBruttoMode(true)}>Brutto</button>
              <button className={!bruttoMode ? 'on' : ''} type="button" onClick={() => setBruttoMode(false)}>Netto</button>
            </div>
            <div className="fc-privacy-toggle" aria-label="Beträge anzeigen oder ausblenden">
              <button className={amountsVisible ? 'on' : ''} type="button" onClick={() => setAmountsVisible(true)}>Show</button>
              <button className={!amountsVisible ? 'on' : ''} type="button" onClick={() => setAmountsVisible(false)}>Hide</button>
            </div>
            <div ref={syncPanelRef} style={{ position: 'relative', display: 'inline-flex' }}>
              <button className={`fc-icon-btn ${isSyncing ? 'syncing' : ''}`} type="button" title="Datenquellen aktualisieren" aria-expanded={syncPanelOpen} onClick={() => setSyncPanelOpen(open => !open)} disabled={isSyncing}>
                <RefreshCw size={14} />
              </button>
              {syncPanelOpen && (
                <div style={{ position: 'absolute', right: 0, top: 'calc(100% + 6px)', width: 340, background: 'var(--fc-card)', border: '1px solid var(--fc-border)', boxShadow: '0 1px 3px rgba(0,0,0,.08)', zIndex: 30 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '10px 12px' }}>
                    <b style={{ fontSize: 12.5, color: 'var(--fc-text)' }}>Datenquellen</b>
                    <button className="fc-btn primary" style={{ marginLeft: 'auto' }} type="button" disabled={isSyncing} onClick={() => { setSyncPanelOpen(false); syncDashboard() }}>Alle aktualisieren</button>
                  </div>
                  {renderSyncRow(
                    (integrations.data ?? []).some(s => s.service === 'woocommerce' && s.configured) ? 'ok' : 'warn',
                    'WooCommerce', 'Umsatz & Bestellungen', 'Synchronisieren',
                    async () => { await syncSource.mutateAsync({ source: 'woocommerce', year }); queryClient.invalidateQueries({ queryKey: ['woocommerce-revenue-summary'] }); queryClient.invalidateQueries({ queryKey: ['finance-cockpit', 'summary'] }) },
                    syncSource.isPending,
                  )}
                  {(() => { const f = syncUploadStatus.data?.sources.find(s => s.source === 'fyrst_csv'); return renderSyncRow(
                    f?.last_upload_at ? 'ok' : 'warn', 'Kontoauszug (FYRST)',
                    f?.last_upload_at ? `Auszug: ${fmtDate(f.last_upload_at)}` : 'Kein Auszug importiert',
                    'CSV laden', () => bankUpload.trigger(), bankUpload.isUploading,
                    { label: 'Aus Drive übernehmen', onAction: () => bankUpload.importFromDrive() },
                  ) })()}
                  {(() => { const s = (integrations.data ?? []).find(x => x.service === 'stripe'); return renderSyncRow(
                    s?.configured ? 'ok' : 'warn', 'Stripe', s?.configured ? 'verbunden' : 'nicht konfiguriert',
                    'Prüfen', () => { testIntegration.mutateAsync('stripe') }, testIntegration.isPending,
                  ) })()}
                  {(() => { const s = (integrations.data ?? []).find(x => x.service === 'paypal'); return renderSyncRow(
                    s?.configured ? 'ok' : 'warn', 'PayPal', s?.configured ? 'verbunden' : 'nicht konfiguriert',
                    'Prüfen', () => { testIntegration.mutateAsync('paypal') }, testIntegration.isPending,
                  ) })()}
                  {bankUpload.uploadNote && <div style={{ padding: '8px 12px', fontSize: 11.5, color: 'var(--fc-muted)', borderTop: '1px solid var(--fc-border)' }}>{bankUpload.uploadNote}</div>}
                </div>
              )}
              <input ref={bankUpload.fileRef} type="file" accept=".csv,text/csv" onChange={bankUpload.onFileChange} style={{ display: 'none' }} />
            </div>
          </div>
          {syncProgress && (
            <div className="fc-sync-progress" role="status" aria-live="polite">
              <div className="fc-sync-progress-head">
                <div>
                  <b>{syncProgress.label}</b>
                  <span>{syncProgress.detail}</span>
                </div>
                <strong>{syncProgress.percent}%</strong>
              </div>
              <div className="fc-sync-progress-track">
                <div style={{ width: `${syncProgress.percent}%` }} />
              </div>
              <div className="fc-sync-sources">
                {syncProgress.sources.map(source => <span key={source}>{source}</span>)}
              </div>
            </div>
          )}
          {syncNote && (
            <div className="fc-sync-banner">
              <span>{syncNote}</span>
              <button
                type="button"
                onClick={() => setSyncNote(null)}
                aria-label="Statusmeldung schließen"
                title="Statusmeldung schließen"
              >
                <X size={13} />
              </button>
            </div>
          )}
          {dataStatusNotes.length > 0 && (
            <div className="fc-data-status" aria-label="Datenstatus">
              <button
                type="button"
                onClick={() => setDataStatusOpen(open => !open)}
                aria-expanded={dataStatusOpen}
                style={{ display: 'inline-flex', alignItems: 'center', gap: 4, border: 0, background: 'transparent', cursor: 'pointer', font: 'inherit', fontSize: 9, fontWeight: 900, textTransform: 'uppercase', color: 'var(--fc-faint)', padding: 0, lineHeight: 1.8 }}
              >
                <ChevronDown size={11} style={{ transform: dataStatusOpen ? 'none' : 'rotate(-90deg)', transition: 'transform .15s' }} />
                Datenstatus ({dataStatusNotes.length})
              </button>
              {dataStatusOpen && (
                <div>
                  {dataStatusNotes.map(note => {
                    const displayNote = dataStatusNoteText(note, amountsVisible)
                    return <b key={note} title={displayNote}>{displayNote}</b>
                  })}
                </div>
              )}
            </div>
          )}
          <div className="fc-toolbar">
            <PeriodControls period={period} onChange={changePeriod} />
            <button className={layoutMode ? 'on' : ''} type="button" onClick={() => setLayoutMode(current => !current)}>
              Layout {layoutMode ? 'fertig' : 'bearbeiten'}
            </button>
          </div>
          {layoutMode && (
            <div className="fc-layoutbar">
              <select value={selectedSavedLayout} onChange={event => loadSavedLayout(event.target.value)}>
                <option value="">Ansicht wählen</option>
                {Object.keys(savedLayouts).sort().map(name => <option key={name} value={name}>{name}</option>)}
              </select>
              <input value={layoutName} onChange={event => setLayoutName(event.target.value)} placeholder="Name der Ansicht" />
              <button type="button" onClick={saveCurrentLayout} disabled={!layoutName.trim()}>Speichern</button>
              <button type="button" onClick={deleteSavedLayout} disabled={!selectedSavedLayout}>Ansicht löschen</button>
              <button type="button" onClick={resetLayout}>Standard</button>
              {hiddenTiles.length > 0 && (
                <div className="fc-hidden-tiles">
                  {hiddenTiles.map(id => (
                    <button type="button" key={id} onClick={() => restoreTile(id)}>+ {TILE_LABELS[id]}</button>
                  ))}
                </div>
              )}
            </div>
          )}

          <div
            className={`fc-grid ${layoutMode ? 'editing' : ''}`}
            ref={gridRef}
            onMouseDown={handleGridInteractionStart}
            onPointerDown={handleGridInteractionStart}
          >
            {TILE_ORDER.filter(id => !hiddenTiles.includes(id) && !(!bruttoMode && id === 'umsatzsteuer')).map(id => (
              <CockpitTile
                key={id}
                id={id}
                tile={layout[id]}
                editing={layoutMode}
                onHide={hideTile}
              >
                {tileContent[id]}
              </CockpitTile>
            ))}
          </div>
        </div>
        {modal && (
          <div className="fc-modal" role="dialog" aria-modal="true" onClick={() => setModal(null)}>
            <div className="fc-modal-box" onClick={event => event.stopPropagation()}>
              <div className="fc-modal-head">
                <div className="fc-seg"><button className={modal === 'gv' ? 'on' : ''} onClick={() => setModal('gv')}>Geschäftsverlauf</button><button className={modal === 'st' ? 'on' : ''} onClick={() => setModal('st')}>Steuersatz</button></div>
                <button type="button" onClick={() => setModal(null)}><X size={18} /></button>
              </div>
              <div className="fc-modal-body">
              <ChartFrame view={modal} year={year} modal />
                {!amountsVisible && <div className="fc-chart-privacy modal" aria-hidden="true" />}
              </div>
            </div>
          </div>
        )}
      </div>
    </PageContainer>
  )
}

export const cockpitCss = `
.fc-cockpit{--fc-accent:var(--color-primary-500);--fc-accent-hover:var(--color-primary-600);--fc-accent-bg:color-mix(in srgb, var(--color-primary-500) 12%, transparent);--fc-bg:var(--color-surface-raised);--fc-card:var(--color-surface);--fc-border:var(--color-border);--fc-soft:var(--color-surface-raised);--fc-text:var(--color-text-primary);--fc-value:var(--color-text-primary);--fc-muted:color-mix(in srgb, var(--color-text-primary) 74%, var(--color-surface) 26%);--fc-faint:color-mix(in srgb, var(--color-text-primary) 62%, var(--color-surface) 38%);--fc-green:var(--color-success);--fc-red:var(--color-danger);--fc-amber:var(--color-warning);background:var(--fc-bg);color:var(--fc-text);font-size:12px;line-height:1.4;border-radius:10px;overflow:hidden}
.fc-demo{background:var(--fc-card);border-bottom:1px solid var(--fc-border);padding:5px 18px;font-size:10px;color:var(--fc-faint)}
.fc-shell{max-width:1200px;margin:0 auto;padding:12px 16px 32px}
.fc-head{display:flex;align-items:center;gap:10px;margin-bottom:10px}.fc-spacer{flex:1}
.fc-btn,.fc-icon-btn{border:1px solid var(--fc-border);background:var(--fc-card);color:var(--fc-text);border-radius:7px;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:5px;font:inherit;font-size:11px;font-weight:600;padding:6px 11px;white-space:nowrap}.fc-btn.primary{background:var(--fc-accent-hover);border-color:var(--fc-accent-hover);color:#fff}.fc-icon-btn{width:30px;height:30px;padding:0;color:var(--fc-muted)}.fc-icon-btn:disabled{opacity:.65;cursor:wait}.fc-icon-btn.syncing svg{animation:fc-spin .9s linear infinite}@keyframes fc-spin{to{transform:rotate(360deg)}}
.fc-privacy-toggle{display:inline-flex;background:var(--fc-soft);border:1px solid var(--fc-border);border-radius:7px;padding:1px}.fc-privacy-toggle button{border:0;background:transparent;color:var(--fc-faint);font:inherit;font-size:10px;font-weight:800;padding:5px 9px;border-radius:6px;cursor:pointer}.fc-privacy-toggle button.on{background:var(--fc-accent-hover);color:#fff}.fc-card b,.fc-money{color:var(--fc-value)}.fc-money{display:inline-block;position:relative;min-width:2.8ch}.fc-amounts-hidden .fc-money{color:transparent!important}.fc-amounts-hidden .fc-money::after{content:'••••';position:absolute;inset:0;color:var(--fc-text);letter-spacing:.08em;white-space:nowrap}.fc-amounts-hidden .pos .fc-money::after,.fc-amounts-hidden .fc-money.pos::after{color:var(--fc-green)}.fc-amounts-hidden .neg .fc-money::after,.fc-amounts-hidden .fc-money.neg::after{color:var(--fc-red)}.fc-amounts-hidden .fc-ust-chart,.fc-amounts-hidden .fc-track{filter:blur(7px) saturate(.62);opacity:.72;pointer-events:none}
.fc-sync-banner{margin:-3px 0 10px;border:1px solid var(--fc-border);background:var(--fc-card);border-radius:7px;padding:6px 8px;color:var(--fc-muted);font-size:10.5px;display:flex;align-items:center;justify-content:space-between;gap:8px}
.fc-sync-banner span{min-width:0}
.fc-sync-banner button{border:1px solid var(--fc-border);background:var(--fc-card);color:var(--fc-muted);border-radius:6px;width:22px;height:22px;display:inline-flex;align-items:center;justify-content:center;cursor:pointer;flex:0 0 auto}
.fc-sync-banner button:hover{color:var(--fc-text);border-color:var(--fc-accent-hover)}
.fc-sync-progress{margin:-3px 0 10px;border:1px solid var(--fc-border);background:var(--fc-card);border-radius:9px;padding:8px 10px;box-shadow:0 8px 24px rgba(0,0,0,.08)}.fc-sync-progress-head{display:flex;align-items:flex-start;justify-content:space-between;gap:10px}.fc-sync-progress-head b{display:block;font-size:11px}.fc-sync-progress-head span{display:block;color:var(--fc-muted);font-size:10px;margin-top:1px}.fc-sync-progress-head strong{font-size:12px;color:var(--fc-accent-hover);white-space:nowrap}.fc-sync-progress-track{height:6px;background:var(--fc-soft);border-radius:999px;overflow:hidden;margin:7px 0 6px}.fc-sync-progress-track div{height:100%;background:var(--fc-accent-hover);border-radius:999px;transition:width .24s ease}.fc-sync-sources{display:flex;align-items:center;gap:5px;flex-wrap:wrap}.fc-sync-sources span{font-size:9.5px;font-weight:800;color:var(--fc-muted);border:1px solid var(--fc-border);background:var(--fc-soft);border-radius:999px;padding:2px 7px}
.fc-data-status{margin:-3px 0 10px;border:1px solid var(--fc-border);background:var(--fc-card);border-radius:9px;padding:7px 9px;display:flex;align-items:flex-start;gap:8px;color:var(--fc-muted);font-size:10px;min-width:0}.fc-data-status>span{flex:0 0 auto;font-size:9px;color:var(--fc-faint);text-transform:uppercase;font-weight:900;line-height:1.8}.fc-data-status div{display:flex;align-items:center;gap:5px;flex-wrap:wrap;min-width:0}.fc-data-status b{display:block;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;border:1px solid var(--fc-border);background:var(--fc-soft);border-radius:999px;padding:2px 7px;color:var(--fc-muted);font-size:10px;font-weight:800}
.fc-toolbar{display:flex;align-items:stretch;gap:8px;margin:0 0 10px;min-width:0}.fc-toolbar>.fc-periodbar{flex:1 1 auto;min-width:0}.fc-toolbar>button,.fc-layoutbar button,.fc-layoutbar select,.fc-layoutbar input,.fc-hidden-tiles button{border:1px solid var(--fc-border);background:var(--fc-card);color:var(--fc-text);border-radius:7px;font:inherit;font-size:10.5px;font-weight:700;padding:5px 9px;white-space:nowrap}.fc-toolbar>button{display:inline-flex;align-items:center}.fc-toolbar>button,.fc-layoutbar button,.fc-hidden-tiles button{cursor:pointer}.fc-toolbar>button.on,.fc-layoutbar button.on{background:var(--fc-accent-hover);border-color:var(--fc-accent-hover);color:#fff}
.fc-periodbar{display:flex;align-items:center;justify-content:space-between;gap:10px;border:1px solid var(--fc-border);background:var(--fc-card);border-radius:9px;padding:6px 8px;margin:0;min-width:0}.fc-periodbar>div:first-child{min-width:92px}.fc-periodbar>div:first-child span{display:block;font-size:9px;color:var(--fc-faint);text-transform:uppercase;font-weight:800}.fc-periodbar>div:first-child b{font-size:12px;white-space:nowrap}.fc-period-actions{display:flex;align-items:center;justify-content:flex-end;gap:6px;min-width:0}.fc-period-actions select,.fc-date-range input{border:1px solid var(--fc-border);background:var(--fc-card);color:var(--fc-text);border-radius:6px;font:inherit;font-size:10px;font-weight:700;padding:4px 7px}.fc-date-range{display:flex;align-items:center;gap:5px;min-width:0}.fc-date-range span{color:var(--fc-muted);font-size:10px}.fc-date-range input{width:116px}
.fc-mini-year{display:inline-flex;align-items:center;gap:3px}.fc-mini-year button{width:20px;height:20px;border:1px solid var(--fc-border);background:var(--fc-card);color:var(--fc-muted);border-radius:5px;cursor:pointer}.fc-mini-year button:disabled{opacity:.3}.fc-mini-year span{min-width:34px;text-align:center;font-weight:700}
.fc-layoutbar{display:flex;align-items:center;gap:7px;flex-wrap:wrap;margin:-3px 0 10px;border:1px solid var(--fc-border);background:var(--fc-card);border-radius:9px;padding:7px}.fc-layoutbar button:disabled{opacity:.45;cursor:not-allowed}.fc-layoutbar input{min-width:140px}.fc-hidden-tiles{display:flex;align-items:center;gap:5px;overflow-x:auto;min-width:0}.fc-hidden-tiles button{color:var(--fc-accent-hover)}
body.fc-layout-interacting{cursor:grabbing!important;user-select:none}body.fc-layout-editing .tsqd-parent-container{display:none!important}.fc-grid{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));grid-auto-rows:64px;gap:10px;align-items:stretch}.fc-grid.editing{background-image:linear-gradient(to right,var(--fc-border) 1px,transparent 1px),linear-gradient(to bottom,var(--fc-border) 1px,transparent 1px);background-size:calc((100% - 110px)/12 + 10px) 74px;border-radius:10px;user-select:none}.fc-grid.editing .fc-card{pointer-events:none}.fc-tile{position:relative;display:flex;min-width:0;min-height:0}.fc-tile.editing{z-index:20}.fc-tile>.fc-card{width:100%;height:100%;overflow:auto}.fc-tile.editing>.fc-card{outline:1px dashed color-mix(in srgb,var(--fc-accent-hover) 55%,transparent);outline-offset:-3px}.fc-tile-controls{position:absolute;left:8px;top:8px;z-index:2147483000;display:flex;gap:5px}.fc-tile-controls button{border:1px solid var(--fc-border);background:var(--fc-card);color:var(--fc-text);border-radius:7px;font:inherit;font-size:9.5px;font-weight:900;min-height:30px;padding:0 9px;cursor:pointer;box-shadow:0 6px 16px rgba(0,0,0,.16);touch-action:none}.fc-tile-controls .fc-tile-drag{cursor:grab}.fc-tile-controls .fc-tile-drag:active{cursor:grabbing}.fc-resize-handle{position:absolute;right:4px;bottom:4px;z-index:2147483000;width:34px;height:34px;border:1px solid var(--fc-border);border-radius:8px;background:color-mix(in srgb,var(--fc-card) 90%,var(--fc-accent-hover) 10%);cursor:nwse-resize;box-shadow:0 8px 18px rgba(0,0,0,.16);touch-action:none;pointer-events:auto}.fc-resize-handle::after{content:'';position:absolute;right:9px;bottom:9px;width:10px;height:10px;border-right:2px solid var(--fc-accent-hover);border-bottom:2px solid var(--fc-accent-hover)}
.fc-card{position:relative;background:var(--fc-card);border:1px solid var(--fc-border);border-radius:9px;padding:11px 13px;box-sizing:border-box;min-width:0;min-height:0;overflow:auto;container-type:inline-size}.fc-card h3{font-size:12px;font-weight:800;margin:0;display:flex;align-items:center;justify-content:space-between;gap:8px;color:var(--fc-value)}.fc-card h3>span:first-child{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.fc-card-head-actions{display:inline-flex;align-items:center;justify-content:flex-end;gap:5px;min-width:0;flex:0 1 auto}.fc-card-head-actions .fc-source-status{align-self:center;margin-top:0;max-width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:2px 7px;font-size:9px;line-height:1.35}.fc-sub{font-size:9px;color:var(--fc-faint);text-transform:uppercase;letter-spacing:.05em;font-weight:700;margin:1px 0 7px}
.fc-syncing .fc-card::before{content:'';position:absolute;right:10px;top:10px;width:12px;height:12px;border-radius:999px;border:2px solid var(--fc-border);border-top-color:var(--fc-accent-hover);z-index:4;animation:fc-spin .75s linear infinite}.fc-syncing .fc-card::after{content:'Aktualisiert...';position:absolute;right:28px;top:8px;z-index:4;font-size:9px;font-weight:800;color:var(--fc-muted);background:var(--fc-card);border:1px solid var(--fc-border);border-radius:999px;padding:2px 6px;box-shadow:0 3px 10px rgba(0,0,0,.08)}
.fc-task{padding:6px 0;border-bottom:1px solid var(--fc-soft)}.fc-task-title{font-size:11.5px;font-weight:600}.fc-task a,.fc-cardlink{font-size:10.5px;color:var(--fc-accent-hover);font-weight:700;text-decoration:none}.fc-row{display:flex;justify-content:space-between;color:var(--fc-muted);font-size:10.5px}.fc-ok{font-size:10.5px;color:var(--fc-green);margin-top:8px}
.fc-total{display:flex;justify-content:space-between;align-items:baseline;padding-bottom:7px;border-bottom:1px solid var(--fc-border);margin-bottom:2px}.fc-total span{font-size:10px;color:var(--fc-faint);text-transform:uppercase;font-weight:600}.fc-total b{font-size:16px}
.fc-status-layout{display:grid;grid-template-columns:minmax(0,.95fr) minmax(0,1.25fr);gap:8px;align-items:stretch}.fc-status-balance,.fc-status-summary div,.fc-savings-main{border:1px solid var(--fc-soft);background:var(--fc-soft);border-radius:7px;padding:8px}.fc-status-balance span,.fc-status-summary span,.fc-savings-main span{display:block;font-size:9px;color:var(--fc-value);text-transform:uppercase;font-weight:800}.fc-status-balance b,.fc-status-summary b{display:block;font-size:19px;font-weight:800;font-variant-numeric:tabular-nums;letter-spacing:0;line-height:1.08;margin:3px 0}.fc-status-balance b .fc-money,.fc-status-summary b .fc-money{font-size:inherit;font-weight:inherit;line-height:inherit}.fc-status-balance small,.fc-status-summary small,.fc-savings-main small{display:block;color:var(--fc-muted);font-size:9.5px}.fc-status-accounts{display:grid;gap:4px}.fc-status-summary{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:7px;margin-top:8px}.fc-status-summary em{font-style:normal;font-size:10px;margin-left:4px}.fc-savings-main b{display:block;font-size:18px;margin:1px 0;color:var(--fc-green)}
@container (max-width:520px){.fc-finances .fc-status-layout{grid-template-columns:1fr}.fc-finances .fc-status-summary{grid-template-columns:1fr}.fc-finances .fc-status-balance b,.fc-finances .fc-status-summary b{font-size:19px}.fc-finances .fc-account strong{font-size:10px}.fc-finances .fc-sub{white-space:normal}}
.fc-account{display:flex;align-items:center;gap:9px;padding:7px 0;border-bottom:1px solid var(--fc-soft)}.fc-account.compact{border:1px solid var(--fc-soft);border-radius:7px;background:var(--fc-soft);padding:7px}.fc-account>span{width:24px;height:24px;border-radius:6px;background:var(--fc-accent-bg);display:flex;align-items:center;justify-content:center;font-size:10px;font-weight:800;color:var(--fc-accent-hover);flex:0 0 auto}.fc-account div{flex:1;min-width:0}.fc-account div b,.fc-account strong{color:var(--fc-value)}.fc-account small{display:block;color:var(--fc-faint);font-size:9.5px}.fc-account strong{font-size:11px;text-align:right;white-space:nowrap}.fc-account.muted{opacity:.55}.fc-account.review{border-color:color-mix(in srgb,var(--fc-amber) 45%,var(--fc-border))}.fc-account.review small,.fc-account.review strong{color:var(--fc-amber)}.fc-account-action,.fc-account-icon{border:1px solid var(--fc-border);background:var(--fc-card);color:var(--fc-accent-hover);border-radius:6px;display:inline-flex;align-items:center;justify-content:center;gap:4px;cursor:pointer;font:inherit;font-size:10px;font-weight:700;height:26px;padding:0 7px}.fc-account-icon{width:26px;padding:0;color:var(--fc-muted)}.fc-account-action:disabled,.fc-account-icon:disabled{opacity:.4;cursor:not-allowed}.fc-sync-note{font-size:10.5px;color:var(--fc-muted);background:var(--fc-soft);border:1px solid var(--fc-border);border-radius:7px;padding:6px 8px;margin-top:7px}.fc-source-status{display:inline-flex;align-items:center;align-self:flex-start;margin-top:7px;border:1px solid var(--fc-border);background:var(--fc-soft);border-radius:999px;padding:3px 8px;font-size:9.5px;font-weight:800;color:var(--fc-value)}.fc-source-status.ok{border-color:color-mix(in srgb,var(--fc-green) 38%,var(--fc-border));color:var(--fc-green)}.fc-source-status.ready{border-color:color-mix(in srgb,var(--fc-accent-hover) 38%,var(--fc-border));color:var(--fc-accent-hover)}.fc-source-status.review{border-color:color-mix(in srgb,var(--fc-amber) 45%,var(--fc-border));color:var(--fc-amber)}.fc-source-status.missing{border-color:color-mix(in srgb,var(--fc-red) 36%,var(--fc-border));color:var(--fc-red)}
.fc-uvarow{display:flex;justify-content:space-between;align-items:center;padding:5px 0;border-bottom:1px solid var(--fc-soft);font-size:11.5px;gap:10px}.fc-uvarow span{display:block;font-size:9.5px;color:var(--fc-faint)}.fc-uvarow.empty{border-bottom:none}.fc-muted{color:var(--fc-faint)!important}
.fc-uva-summary{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:7px;margin:6px 0 8px}.fc-fixed-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px;margin:6px 0 8px}.fc-uva-summary div,.fc-fixed-grid div{border:1px solid var(--fc-soft);border-radius:7px;background:var(--fc-soft);padding:7px}.fc-uva-summary span,.fc-fixed-grid span{display:block;font-size:9px;color:var(--fc-value);text-transform:uppercase;font-weight:800}.fc-uva-summary b,.fc-fixed-grid b{font-size:16px;font-weight:800;line-height:1.12}.fc-fixed-grid small{display:block;color:var(--fc-faint);font-size:9px;margin-top:1px}
.fc-tax-reserve-panel{border:1px solid var(--fc-soft);background:color-mix(in srgb,var(--fc-card) 70%,var(--fc-soft));border-radius:8px;padding:7px;margin:4px 0 7px}.fc-tax-reserve-head{display:flex;align-items:flex-start;justify-content:space-between;gap:8px;margin-bottom:6px}.fc-tax-reserve-head span{font-size:10px;color:var(--fc-value);text-transform:uppercase;font-weight:900}.fc-tax-reserve-head small{font-size:9px;color:var(--fc-muted);text-align:right}.fc-tax-reserve-main{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px;margin-bottom:6px}.fc-tax-reserve-main>div{border:1px solid var(--fc-soft);background:var(--fc-soft);border-radius:7px;padding:7px}.fc-tax-reserve-main span,.fc-tax-reserve-list span{display:block;font-size:9px;color:var(--fc-value);text-transform:uppercase;font-weight:800}.fc-tax-reserve-main b{display:block;font-size:14px;line-height:1.15}.fc-tax-reserve-main small{display:block;color:var(--fc-muted);font-size:9.5px;margin-top:2px}.fc-tax-reserve-main em,.fc-tax-reserve-list em{font-style:normal;font-size:9px;margin-left:4px}.fc-tax-reserve-list{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:5px 8px}.fc-tax-reserve-list div{min-width:0}.fc-tax-reserve-list b{display:block;font-size:11px;line-height:1.2;white-space:nowrap}.fc-total-tax .fc-tax-reserve-panel{padding:6px;margin:3px 0 6px}.fc-total-tax .fc-ust-chart{height:64px}
.fc-tax-kinds{margin:4px 0 7px}.fc-tax-kinds-head,.fc-tax-kinds-row{display:grid;grid-template-columns:1fr 58px 66px 58px;gap:8px;align-items:baseline;padding:4px 0;border-bottom:1px solid var(--fc-soft)}.fc-tax-kinds-head{font-size:9px;color:var(--fc-faint);text-transform:uppercase;font-weight:800}.fc-tax-kinds-head span:not(:first-child){text-align:right}.fc-tax-kinds-row span{font-size:11.5px;color:var(--fc-value);font-weight:700}.fc-tax-kinds-row b{font-size:11px;font-weight:600;color:var(--fc-value);text-align:right;white-space:nowrap}.fc-tax-kinds-row b em{font-style:normal;font-size:8.5px;color:var(--fc-faint);margin-left:3px;font-weight:800}
.fc-tax-payments{margin-top:2px}.fc-tax-payments-head{display:flex;justify-content:space-between;gap:8px;font-size:9px;color:var(--fc-faint);text-transform:uppercase;font-weight:800;padding:2px 0 3px}.fc-tax-payments-row{display:grid;grid-template-columns:5em 3.4em 1fr auto;gap:8px;align-items:baseline;padding:3px 0;border-bottom:1px solid var(--fc-soft);font-size:10.5px;color:var(--fc-muted)}.fc-tax-payments-row b{font-weight:700;color:var(--fc-value);text-align:right;white-space:nowrap}.fc-tax-payments-empty{font-size:10.5px;color:var(--fc-muted);padding:5px 0}
.fc-ust-quarter,.fc-ust-gap{display:grid;grid-template-columns:auto auto minmax(0,1fr);align-items:center;gap:7px;border:1px solid color-mix(in srgb, var(--fc-green) 32%, var(--fc-border));background:color-mix(in srgb, var(--fc-green) 10%, var(--fc-card));border-radius:7px;padding:6px 8px;margin:2px 0 7px}.fc-ust-quarter span,.fc-ust-gap span{font-size:9px;color:var(--fc-green);text-transform:uppercase;font-weight:800}.fc-ust-quarter b,.fc-ust-gap b{font-size:12px}.fc-ust-quarter small,.fc-ust-gap small{color:var(--fc-muted);font-size:9.5px;text-align:right}.fc-ust-gap{border-color:color-mix(in srgb, var(--fc-amber) 42%, var(--fc-border));background:color-mix(in srgb, var(--fc-amber) 11%, var(--fc-card))}.fc-ust-gap span{color:var(--fc-amber)}
.fc-tt-hero{display:flex;justify-content:space-between;align-items:flex-end;gap:12px;margin:3px 0 9px}.fc-tt-hero .fc-tt-lbl{font-size:9px;text-transform:uppercase;letter-spacing:.05em;font-weight:800;color:var(--fc-faint);display:block}.fc-tt-hero .fc-tt-big{display:block;font-size:24px;font-weight:800;line-height:1.05;letter-spacing:-.01em;color:var(--fc-value);margin:1px 0}.fc-tt-hero small{display:block;font-size:9.5px;color:var(--fc-muted)}.fc-tt-anchor{text-align:right;flex:0 0 auto}.fc-tt-anchor .fc-tt-mid{display:block;font-size:15px;font-weight:800;line-height:1.05;color:var(--fc-value);margin-top:1px;white-space:nowrap}
.fc-tt-ledger{margin-top:2px}.fc-tt-colhead{display:grid;grid-template-columns:1fr 80px 80px;gap:8px;padding:0 0 4px;font-size:9px;text-transform:uppercase;letter-spacing:.04em;color:var(--fc-faint);font-weight:800;border-bottom:1px solid var(--fc-border)}.fc-tt-colhead span:not(:first-child){text-align:right}.fc-tt-gewinn{display:grid;grid-template-columns:1fr 80px 80px;gap:8px;align-items:baseline;padding:7px 0}.fc-tt-gewinn span{font-size:11px;color:var(--fc-muted);font-weight:700}.fc-tt-gewinn b{font-size:15px;font-weight:800;text-align:right;grid-column:2/4;white-space:nowrap;color:var(--fc-value)}.fc-tt-step{display:grid;grid-template-columns:1fr 80px 80px;gap:8px;align-items:baseline;padding:6px 0 6px 12px;border-top:1px solid var(--fc-soft)}.fc-tt-step .k{font-size:11.5px;font-weight:600;color:var(--fc-value)}.fc-tt-step .k em{font-style:normal;color:var(--fc-faint);font-size:9px;display:block;font-weight:600}.fc-tt-step .v{font-size:12.5px;font-weight:700;text-align:right;white-space:nowrap;color:var(--fc-value)}.fc-tt-step .f{font-size:11px;font-weight:600;text-align:right;color:var(--fc-muted);white-space:nowrap}.fc-tt-total{display:grid;grid-template-columns:1fr 80px 80px;gap:8px;align-items:baseline;padding:8px 0 0;border-top:1px solid var(--fc-border);margin-top:1px}.fc-tt-total span{font-size:11px;font-weight:800;color:var(--fc-value)}.fc-tt-total .v{font-size:16px;font-weight:800;text-align:right;white-space:nowrap;color:var(--fc-value)}.fc-tt-total .f{font-size:12px;font-weight:700;text-align:right;color:var(--fc-muted);white-space:nowrap}.fc-tt-delta{display:flex;justify-content:space-between;align-items:baseline;padding:6px 0 0;font-size:10.5px;color:var(--fc-muted)}.fc-tt-delta b{font-weight:800;color:var(--fc-value);font-variant-numeric:tabular-nums}.fc-tt-note{font-size:9.5px;color:var(--fc-muted);line-height:1.45;margin:8px 0 2px}
.fc-ust-chart{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:3px;align-items:end;height:108px;border-top:1px solid var(--fc-soft);border-bottom:1px solid var(--fc-soft);padding:8px 0 5px;margin-bottom:4px}.fc-ust-bar{border:0;background:transparent;padding:2px 0;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;gap:2px;min-width:0;cursor:pointer;border-radius:5px}.fc-ust-bar.in-period{background:color-mix(in srgb, var(--fc-accent-hover) 7%, transparent)}.fc-ust-bar.future{opacity:.68}.fc-ust-bar.selected,.fc-ust-bar:hover,.fc-ust-bar:focus-visible{background:var(--fc-accent-bg)}.fc-ust-bar div{width:100%;max-width:13px;border-radius:4px 4px 2px 2px;background:var(--fc-accent-hover);opacity:.86}.fc-ust-bar div.open{background:var(--fc-amber)}.fc-ust-bar div.incomplete{background:repeating-linear-gradient(135deg,var(--fc-amber) 0 5px,color-mix(in srgb,var(--fc-amber) 38%,var(--fc-card)) 5px 9px)}.fc-ust-bar div.refund{background:var(--fc-green)}.fc-ust-bar div.paid{background:var(--fc-accent-hover);box-shadow:0 0 0 2px color-mix(in srgb, var(--fc-green) 42%, transparent)}.fc-ust-bar div.zero{background:var(--fc-muted);opacity:.45}.fc-ust-bar div.nodata{background:var(--fc-border);opacity:.55}.fc-revenue-chart .fc-ust-bar div{background:var(--fc-green)}.fc-revenue-chart .fc-ust-bar div.nodata{background:var(--fc-border)}.fc-tax-mini-chart .fc-ust-bar div{background:var(--fc-amber)}.fc-ust-bar span,.fc-ust-bar small{font-size:8px;color:var(--fc-faint);line-height:1}.fc-ust-bar small{font-weight:700;color:var(--fc-muted);min-height:8px}
.fc-ust-legend{display:flex;flex-wrap:wrap;gap:8px;margin:2px 0 4px;color:var(--fc-muted);font-size:9.5px}.fc-ust-legend span{display:inline-flex;align-items:center;gap:4px}.fc-ust-legend i{width:7px;height:7px;border-radius:999px;background:var(--fc-border)}.fc-ust-legend i.paid{background:var(--fc-accent-hover);box-shadow:0 0 0 2px color-mix(in srgb, var(--fc-green) 35%, transparent)}.fc-ust-legend i.open{background:var(--fc-amber)}.fc-ust-legend i.incomplete{background:repeating-linear-gradient(135deg,var(--fc-amber) 0 3px,color-mix(in srgb,var(--fc-amber) 35%,var(--fc-card)) 3px 6px)}.fc-ust-legend i.refund{background:var(--fc-green)}.fc-ust-legend i.nodata{background:var(--fc-border)}
.fc-product-list{border-top:1px solid var(--fc-soft);margin-top:7px;padding-top:6px}.fc-product-head,.fc-product-row{display:flex;justify-content:space-between;gap:8px;align-items:center}.fc-product-head{font-size:9.5px;color:var(--fc-faint);text-transform:uppercase;font-weight:800;margin-bottom:3px}.fc-product-toggle{display:inline-flex;background:var(--fc-soft);border:1px solid var(--fc-border);border-radius:6px;padding:1px;margin:1px 0 4px}.fc-product-toggle button{border:0;background:transparent;color:var(--fc-faint);font:inherit;font-size:9.5px;font-weight:700;padding:2px 9px;border-radius:5px;cursor:pointer}.fc-product-toggle button.on{background:var(--fc-accent-hover);color:#fff}.fc-product-row{font-size:10.5px;line-height:1.2;padding:3px 0;border-bottom:1px solid var(--fc-soft)}.fc-product-row span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--fc-muted)}.fc-product-row b{display:inline-flex;align-items:center;gap:3px;white-space:nowrap;font-size:10px;line-height:1.2}.fc-product-row .fc-money{vertical-align:baseline}.fc-product-empty{font-size:10.5px;color:var(--fc-muted);padding:4px 0}
.fc-cardlink{display:block;text-align:right;margin-top:7px;text-transform:uppercase;letter-spacing:.03em}.fc-chart-card{position:relative;display:flex;flex-direction:column}.fc-chart-card .fc-chart-iframe{height:calc(100% - 28px)!important;min-height:0;flex:1}.fc-chart-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:5px;min-height:23px}.fc-chart-head h3{font-size:12px;font-weight:800;margin:0;line-height:1}.fc-chart-actions{display:flex;align-items:center;gap:5px}.fc-full{border:1px solid var(--fc-border);background:var(--fc-card);color:var(--fc-accent-hover);border-radius:6px;width:24px;height:23px;padding:0;display:flex;align-items:center;justify-content:center;cursor:pointer}.fc-amounts-hidden .fc-chart-card .fc-chart-iframe{filter:blur(8px) saturate(.65);opacity:.72}.fc-chart-privacy{position:absolute;inset:34px 13px 11px;z-index:3;border-radius:8px;pointer-events:none;background:repeating-linear-gradient(135deg,color-mix(in srgb,var(--fc-card) 36%,transparent) 0 8px,color-mix(in srgb,var(--fc-text) 7%,transparent) 8px 14px);border:1px dashed color-mix(in srgb,var(--fc-border) 74%,transparent);backdrop-filter:blur(2px);-webkit-backdrop-filter:blur(2px)}.fc-chart-privacy::after{content:'••••';position:absolute;right:10px;bottom:8px;color:var(--fc-text);font-size:13px;font-weight:900;letter-spacing:.1em}.fc-chart-privacy.modal{inset:0}.fc-modal-body:has(.fc-chart-privacy) .fc-chart-iframe{filter:blur(8px) saturate(.65);opacity:.72}
.fc-seg{display:inline-flex;background:var(--fc-soft);border:1px solid var(--fc-border);border-radius:6px;padding:1px;margin:0}.fc-seg button{border:0;background:transparent;color:var(--fc-faint);font:inherit;font-size:9.5px;font-weight:700;padding:2px 9px;border-radius:5px;cursor:pointer}.fc-seg button.on{background:var(--fc-accent-hover);color:#fff}
.fc-chart-iframe{width:100%;border:0;display:block;background:var(--fc-card);transition:height var(--transition-base,150ms ease)}.fc-chart-iframe.modal{height:100%;min-height:720px}
.fc-chart{width:100%;aspect-ratio:7/4;height:auto;display:block}.fc-chart-legend{display:flex;flex-wrap:wrap;gap:14px;font-size:10px;color:var(--fc-muted);border-top:1px solid var(--fc-soft);padding-top:8px}.fc-chart-legend span{display:flex;align-items:center;gap:5px}.fc-chart-legend i{width:10px;height:10px;border-radius:3px}
.fc-tax-panel{min-height:360px;display:grid;grid-template-columns:repeat(3,1fr);gap:10px;align-items:center}.fc-tax-panel div{border:1px solid var(--fc-border);background:var(--fc-soft);border-radius:8px;padding:16px}.fc-tax-panel span{display:block;color:var(--fc-muted);font-size:10px;text-transform:uppercase}.fc-tax-panel b{font-size:22px;color:var(--fc-accent-hover)}
.fc-res-top{display:flex;justify-content:space-between;align-items:baseline;font-size:11px;margin:5px 0 6px}.fc-res-top b{color:var(--fc-red)}.fc-res-top span,.fc-reserve p{color:var(--fc-muted);font-size:10px}.fc-track{height:8px;border-radius:5px;background:var(--fc-soft);overflow:hidden}.fc-track div{height:100%;background:var(--fc-red)}
.fc-kpi b{display:block;font-size:22px;line-height:1.1}.fc-kpi small{display:block;margin-top:9px;color:var(--fc-muted);font-size:10.5px}.fc-kpi small span{font-weight:800;margin-left:4px}.fc-kpi .fc-card-head-actions .fc-source-status{margin-top:0;padding:2px 7px;font-size:9px}
.fc-vlist div,.fc-result-row{display:flex;justify-content:space-between;gap:8px;padding:4px 0;border-bottom:1px solid var(--fc-soft)}.fc-vlist span,.fc-result-row span{color:var(--fc-muted)}.fc-vlist .sum{border-top:1px solid var(--fc-border);border-bottom:0;margin-top:1px;padding-top:6px}.fc-result-row.sum b{font-size:15px;font-weight:800}.fc-vlist em{font-style:normal;font-size:9px;margin-left:4px}.warn{color:var(--fc-amber)!important}.up,.pos{color:var(--fc-green)!important}.down,.neg{color:var(--fc-red)!important}
.fc-modal{position:fixed;inset:0;background:rgba(17,24,39,.62);z-index:1000;display:flex;align-items:center;justify-content:center;padding:20px}.fc-modal-box{background:var(--fc-card);color:var(--fc-text);border-radius:14px;width:min(1150px,97vw);height:94vh;box-shadow:0 24px 70px rgba(0,0,0,.35);overflow:hidden;display:flex;flex-direction:column}.fc-modal-head{display:flex;align-items:center;gap:10px;padding:10px 12px;border-bottom:1px solid var(--fc-border)}.fc-modal-head>button{margin-left:auto;width:30px;height:30px;border-radius:8px;border:1px solid var(--fc-border);background:var(--fc-card);color:var(--fc-muted);cursor:pointer}.fc-modal-body{position:relative;flex:1;padding:0;overflow:auto}
@media(max-width:1100px){.fc-head,.fc-toolbar,.fc-periodbar,.fc-period-actions{flex-wrap:wrap}.fc-period-actions{justify-content:flex-start}.fc-toolbar>.fc-periodbar{flex-basis:100%}.fc-grid{grid-template-columns:repeat(2,minmax(0,1fr));grid-auto-rows:auto}.fc-tile{grid-column:auto!important;grid-row:auto!important;min-height:260px}.fc-tile:has(.fc-chart-card),.fc-tile:has(.fc-uva),.fc-tile:has(.fc-revenue-card),.fc-tile:has(.fc-total-tax),.fc-tile:has(.fc-finances){grid-column:1/-1!important}.fc-chart-card .fc-chart-iframe{height:380px!important}}
@media(max-width:760px){.fc-grid{grid-template-columns:1fr}.fc-tile{grid-column:auto!important;grid-row:auto!important;min-height:240px}.fc-chart-card .fc-chart-iframe{height:320px!important}.fc-status-layout,.fc-status-summary{grid-template-columns:1fr}.fc-ust-quarter{grid-template-columns:1fr auto}.fc-ust-quarter small{grid-column:1/-1;text-align:left}}
`
