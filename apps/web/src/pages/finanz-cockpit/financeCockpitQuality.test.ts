import { describe, expect, it } from 'vitest'
import type { BudgetItem } from '@/lib/api/budget'
import type { FinanceCockpitSummaryResponse } from '@/lib/api/financeCockpit'
import type { TotalTaxSummaryResponse } from '@/lib/api/financeCockpit'
import type { WooCommerceRevenueSummary } from '@/lib/api/invoices'
import type { TaxClassificationResponse } from '@/lib/api/taxReport'
import financeCockpitApiSource from '@/lib/api/financeCockpit.ts?raw'
import cockpitSource from './index.tsx?raw'
import {
  accountBalanceDisplayMeta,
  balanceCardSubtitle,
  calculateSavingsPotential,
  chartBridgePayload,
  chartFrameSource,
  cockpitCss,
  comparableSavingsPotentialValue,
  comparisonPeriod,
  currentDashboardYear,
  dashboardDataStatusNotes,
  dataStatusNoteText,
  expenseKpiValue,
  expenseQuality,
  expenseResultValue,
  fixedCostsDisplayMeta,
  kpiDisplayMeta,
  layoutHasVisibleOverlap,
  obscureFinancialText,
  paymentAmountDisplayValue,
  monthlyTaxReserveMeta,
  periodFactor,
  periodIsExactFullYear,
  periodMonths,
  periodSummaryTotals,
  periodUsesMonthlyAggregates,
  revenueKpiValue,
  revenueNettoDisplayValue,
  revenueDisplayMeta,
  revenueUnavailableLabel,
  revenueUnavailableMessage,
  revenueProductListState,
  resolveLayoutCollisions,
  resolveVisibleLayout,
  sourceQuality,
  sourceStatus,
  taxPaymentCoversMonth,
  taxPaymentIsExactMonth,
  taxPaymentPeriodMonth,
  taxPaymentQuarterLabel,
  taxPaymentSourceLoaded,
  totalAccountBalanceDisplayValue,
  totalTaxRecognizedPaymentDisplayValue,
  totalTaxDisplayMeta,
  vatOpenDisplayValue,
  vatPaidDisplayValue,
  vatClassificationQuality,
  vatMonthDisplayMeta,
} from './index'

const months = Array.from({ length: 12 }, (_, index) => ({
  month: index + 1,
  bank_inflow: 0,
  bank_outflow: 0,
  private_outflow: 0,
  revenue_brutto: 0,
  revenue_netto: 0,
  business_expenses_netto: 0,
  preliminary_result: 0,
}))

const productionFinanceSources = [
  ['finanz-cockpit/index.tsx', cockpitSource],
  ['lib/api/financeCockpit.ts', financeCockpitApiSource],
] as const

// Synthetische Beträge dürfen ebenso wenig als feste Produktdaten auftauchen.
const auditedRealAmountPatterns = [
  /240000/, /175000/, /65000/, /480000/, /380000/, /100000/,
]

function summary(overrides: Partial<FinanceCockpitSummaryResponse>): FinanceCockpitSummaryResponse {
  return {
    year: 2024,
    current_balance_available: false,
    current_balance: null,
    current_balance_as_of: null,
    current_balance_source: null,
    current_balance_basis: null,
    account_balances: [
      {
        id: 'account-main-missing',
        label: 'FYRST Hauptkonto',
        role: 'main',
        account_number: '000 0001000 00',
        iban: 'DE09000000000000000001',
        currency: 'EUR',
        balance: null,
        balance_as_of: null,
        source_file: '',
        status: 'missing',
        confidence: 'low',
        note: 'Kein importierter Kontoauszug mit Endsaldo gefunden.',
      },
      {
        id: 'account-tax-reserve-missing',
        label: 'Steuer-Rücklagenkonto',
        role: 'tax_reserve',
        account_number: '',
        iban: '',
        currency: 'EUR',
        balance: null,
        balance_as_of: null,
        source_file: '',
        status: 'missing',
        confidence: 'low',
        note: 'Quelle fehlt.',
      },
    ],
    total_bank_inflow: 0,
    total_bank_outflow: 0,
    bank_booking_count: 0,
    bank_covered_months: [],
    bank_missing_months: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12],
    bank_period_start: null,
    bank_period_end: null,
    total_revenue_brutto: 0,
    total_revenue_netto: 0,
    total_business_expenses_netto: 0,
    preliminary_result: 0,
    effective_statement_totals: {
      revenue_netto: null,
      business_expenses_netto: null,
      preliminary_result: null,
      status: 'missing',
      source_label: 'Keine EÜR-Quelle',
      source_file: '',
      confidence: 'low',
      note: 'Keine Jahresabschluss- oder klassifizierte Live-Datenquelle vorhanden.',
    },
    annual_statement: null,
    data_sources: [],
    expense_coverage: months.map(month => ({
      month: month.month,
      classified_expense_count: 0,
      classified_expenses_netto: 0,
      bank_outflow_count: 0,
      bank_outflow_total: 0,
      unmatched_outflow_count: 0,
      unmatched_outflow_total: 0,
      coverage_status: 'no_bank_data',
      note: '',
    })),
    months,
    data_notes: [],
    ...overrides,
  }
}

describe('finance cockpit data quality', () => {
  it('keeps audited real financial amounts out of production cockpit code', () => {
    for (const [label, source] of productionFinanceSources) {
      for (const pattern of auditedRealAmountPatterns) {
        expect(source, `${label} must get audited finance amounts from APIs, not literals matching ${pattern}`).not.toMatch(pattern)
      }
    }
  })

  it('compares a custom period with the same period in the previous year', () => {
    expect(comparisonPeriod({
      mode: 'custom',
      year: 2026,
      month: 6,
      from: '2026-03-01',
      to: '2026-05-31',
    })).toEqual({
      mode: 'custom',
      year: 2025,
      month: 6,
      from: '2025-03-01',
      to: '2025-05-31',
    })
  })

  it('keeps yearly comparison scoped to a full previous year', () => {
    expect(comparisonPeriod({
      mode: 'year',
      year: 2026,
      month: 12,
      from: '2026-01-01',
      to: '2026-12-31',
    })).toEqual({
      mode: 'year',
      year: 2025,
      month: 12,
      from: '2025-01-01',
      to: '2025-12-31',
    })
  })

  it('keeps monthly comparison scoped to the previous month', () => {
    expect(comparisonPeriod({
      mode: 'month',
      year: 2026,
      month: 6,
      from: '2026-06-01',
      to: '2026-06-30',
    })).toEqual({
      mode: 'month',
      year: 2026,
      month: 5,
      from: '2026-05-01',
      to: '2026-05-31',
    })
  })

  it('obscures money values and chart-derived amounts in privacy mode', () => {
    expect(cockpitCss).toContain('.fc-amounts-hidden .fc-money')
    expect(cockpitCss).toContain('.fc-amounts-hidden .fc-ust-chart')
    expect(cockpitCss).toContain('.fc-amounts-hidden .fc-track')
    expect(cockpitCss).toContain('.fc-chart-privacy')
    expect(cockpitCss).toContain('.fc-account.review')
  })

  it('keeps cockpit values readable through theme text tokens instead of fixed white', () => {
    expect(cockpitCss).toContain('--fc-value:var(--color-text-primary)')
    expect(cockpitCss).not.toContain('--fc-value:#fff')
    expect(cockpitCss).toContain('.fc-status-balance b,.fc-status-summary b{display:block;font-size:19px')
    expect(cockpitCss).toContain('.fc-status-balance b .fc-money,.fc-status-summary b .fc-money{font-size:inherit')
    expect(cockpitSource).toContain('function FinanceAccountsCard({ period, onYearChange }')
    expect(cockpitSource).toContain('finanzen: <FinanceAccountsCard period={period} onYearChange={changeGlobalYear} />')
    expect(cockpitSource).toContain('Gewinn (vorläufig)')
    expect(cockpitSource).toContain('Einnahmen minus Betriebsausgaben')
  })

  it('keeps layout editing on a guarded React event path with usable handles', () => {
    expect(cockpitSource).toContain('lastPointerLayoutStartRef')
    expect(cockpitSource).toContain('data-tile={id}')
    expect(cockpitSource).not.toContain('grid.addEventListener')
    expect(cockpitSource).toContain('resolveLayoutCollisions(baseLayout')
    expect(cockpitSource).toContain("element.closest('button,a,input,select,textarea")
    expect(cockpitSource).toContain("document.body.classList.toggle('fc-layout-editing'")
    expect(cockpitCss).toContain('body.fc-layout-interacting')
    expect(cockpitCss).toContain('body.fc-layout-editing .tsqd-parent-container')
    expect(cockpitCss).toContain('width:34px;height:34px')
    expect(cockpitCss).toContain('touch-action:none')
  })

  it('pushes visible tiles out of the way when layout editing would overlap them', () => {
    const baseLayout = {
      finanzen: { x: 0, y: 0, w: 6, h: 7 },
      geschaeftsverlauf: { x: 6, y: 0, w: 6, h: 7 },
      fixkosten: { x: 0, y: 7, w: 3, h: 3 },
    }
    const visibleIds = ['finanzen', 'geschaeftsverlauf', 'fixkosten']
    const resolved = resolveLayoutCollisions(
      baseLayout as never,
      'finanzen' as never,
      { x: 4, y: 0, w: 6, h: 7 },
      visibleIds as never,
    )

    expect(layoutHasVisibleOverlap(resolved, visibleIds as never)).toBe(false)
    expect(resolved.geschaeftsverlauf.y).toBeGreaterThanOrEqual(7)
    expect(resolved.finanzen).toEqual({ x: 4, y: 0, w: 6, h: 7 })
  })

  it('normalizes an already saved visible layout that contains overlaps', () => {
    const savedLayout = {
      finanzen: { x: 0, y: 0, w: 6, h: 7 },
      geschaeftsverlauf: { x: 4, y: 0, w: 6, h: 7 },
      fixkosten: { x: 0, y: 5, w: 3, h: 3 },
    }
    const visibleIds = ['finanzen', 'geschaeftsverlauf', 'fixkosten']
    const resolved = resolveVisibleLayout(savedLayout as never, visibleIds as never)

    expect(layoutHasVisibleOverlap(resolved, visibleIds as never)).toBe(false)
    expect(resolved.geschaeftsverlauf.y).toBeGreaterThanOrEqual(7)
    expect(resolved.fixkosten.y).toBeGreaterThanOrEqual(7)
  })

  it('allows every cockpit tile type to shrink to the technical minimum', () => {
    const baseLayout = {
      finanzen: { x: 0, y: 0, w: 6, h: 7 },
      einnahmen: { x: 0, y: 8, w: 4, h: 8 },
      gesamtsteuer: { x: 4, y: 8, w: 4, h: 8 },
      umsatzsteuer: { x: 8, y: 8, w: 4, h: 8 },
      geschaeftsverlauf: { x: 6, y: 0, w: 6, h: 7 },
    }
    const visibleIds = ['finanzen', 'einnahmen', 'gesamtsteuer', 'umsatzsteuer', 'geschaeftsverlauf']

    visibleIds.forEach(id => {
      const resolved = resolveLayoutCollisions(
        baseLayout as never,
        id as never,
        { x: 0, y: 0, w: 1, h: 1 },
        visibleIds as never,
      )
      expect(resolved[id as keyof typeof resolved]).toEqual({ x: 0, y: 0, w: 1, h: 1 })
    })
  })

  it('keeps the business-history chart on the protected standalone chart source', () => {
    expect(chartFrameSource('gv')).toBe('/tools/finanz-cockpit-beispiel/_Geschaeftsverlauf_Standalone.html#embed')
    expect(chartFrameSource('gv', true)).toBe('/tools/finanz-cockpit-beispiel/_Geschaeftsverlauf_Standalone.html#embednofs')
    expect(chartFrameSource('gv')).not.toContain('/api/')
    expect(chartFrameSource('gv')).not.toContain('finance-cockpit/summary')
    expect(chartFrameSource('st')).toBe('/tools/finanz-cockpit-beispiel/_Cockpit_Steuerquote_final_v2.html#embed')
  })

  it('does not send finance-summary, period or payment data into the protected history chart bridge', () => {
    const payload = chartBridgePayload(2026, {
      accent: '#5aa',
      accentHover: '#488',
      accentBg: 'rgba(0,0,0,.1)',
      bg: '#111',
      card: '#222',
      border: '#333',
      soft: '#444',
      text: '#fff',
      muted: '#aaa',
      faint: '#888',
      chartGrid: '#333',
      chartAxis: '#aaa',
      chartHalo: '#222',
      chartPoint: '#fff',
    })

    expect(payload).toMatchObject({ cwYear: 2026 })
    expect(Object.keys(payload).sort()).toEqual(['cwTheme', 'cwYear'])
    expect(JSON.stringify(payload)).not.toContain('cwTaxPayments')
    expect(JSON.stringify(payload)).not.toContain('cwPeriod')
    expect(JSON.stringify(payload)).not.toContain('finance-cockpit')
  })

  it('keeps source status visible in card headers instead of consuming footer space', () => {
    expect(cockpitCss).toContain('.fc-card-head-actions .fc-source-status')
    expect(cockpitCss).toContain('.fc-kpi .fc-card-head-actions .fc-source-status')
    expect(cockpitSource).toContain("<SourceStatus summary={balanceSummary.data} domains={['account_balance', 'bank_transactions']} />")
    expect(cockpitSource).toContain('<SourceStatus summary={sourceSummary.data} domains="vat" period={period} />')
  })

  it('does not use annual statement sources as confirmed monthly EÜR evidence', () => {
    const data = summary({
      data_sources: [
        {
          id: 'src-drive-gewin-2024',
          source_type: 'drive_pdf',
          source_label: 'Gewinnermittlung 2024 Steuerberaterin',
          source_file: 'Google Drive: Gewinnermittlung_2024_Steuerberaterin.pdf',
          drive_file_id: '',
          period_start: '2024-01-01',
          period_end: '2024-12-31',
          data_domain: 'annual_statement',
          confidence: 'high',
          import_status: 'imported',
          notes: 'Jahres-EÜR ohne Monatsverteilung.',
        },
      ],
    })
    const yearPeriod = { mode: 'year', year: 2024, month: 12, from: '2024-01-01', to: '2024-12-31' } as const
    const monthPeriod = { mode: 'month', year: 2024, month: 6, from: '2024-06-01', to: '2024-06-30' } as const

    expect(sourceStatus(data, 'annual_statement', yearPeriod)).toMatchObject({
      className: 'ok',
      label: '1 Quelle bestätigt',
    })
    expect(sourceStatus(data, 'annual_statement', monthPeriod)).toEqual({
      className: 'missing',
      label: 'Quelle fehlt',
    })
  })

  it('filters source badges to sources overlapping the selected period', () => {
    const data = summary({
      data_sources: [
        {
          id: 'src-drive-receipts-2026-05-safe-subset',
          source_type: 'drive_csv',
          source_label: 'Drive-Ausgaben Mai 2026',
          source_file: 'Google Drive: sichere Mai-Belege',
          drive_file_id: '',
          period_start: '2026-05-01',
          period_end: '2026-05-31',
          data_domain: 'receipts',
          confidence: 'medium',
          import_status: 'imported',
          notes: 'Nur Mai 2026.',
        },
      ],
    })
    const may = { mode: 'month', year: 2026, month: 5, from: '2026-05-01', to: '2026-05-31' } as const
    const june = { mode: 'month', year: 2026, month: 6, from: '2026-06-01', to: '2026-06-30' } as const

    expect(sourceQuality(data, 'receipts', may)).toMatchObject({
      status: 'confirmed',
      count: 1,
    })
    expect(sourceQuality(data, 'receipts', june)).toMatchObject({
      status: 'missing',
      label: 'Quelle fehlt',
      count: 0,
    })
  })

  it('does not present a closed reserve account as a current zero-euro balance', () => {
    expect(accountBalanceDisplayMeta({
      id: 'bal-1001-2025-02-11-closed',
      label: 'FYRST Unterkonto (geschlossen)',
      role: 'tax_reserve',
      account_number: '000 0001000 01',
      iban: 'DE79000000000000000002',
      currency: 'EUR',
      balance: 0,
      balance_as_of: '2025-02-11',
      source_file: 'Kontoauszug_000000100001EUR_2025-02-11.pdf',
      status: 'closed',
      confidence: 'high',
      note: 'Historisches Unterkonto belegt, aber geschlossen.',
    })).toMatchObject({
      value: null,
      label: 'geschlossen',
      hasValue: false,
      isMuted: true,
    })
  })

  it('does not present a stale reserve account as a current balance', () => {
    expect(accountBalanceDisplayMeta({
      id: 'bal-tax-reserve-2025',
      label: 'Steuer-Rücklagenkonto',
      role: 'tax_reserve',
      account_number: '000 0001000 02',
      iban: 'DE00000000000000001002',
      currency: 'EUR',
      balance: null,
      balance_as_of: '2025-12-31',
      source_file: 'steuer-ruecklage-2025.csv',
      status: 'stale',
      confidence: 'medium',
      note: 'Alter belegter Stand. Für 2026 fehlt ein aktueller Kontoauszug.',
    })).toMatchObject({
      value: null,
      label: 'Alter Stand',
      hasValue: false,
      isMuted: true,
    })
  })

  it('keeps a user-confirmed main account balance visible as a sourced balance', () => {
    expect(accountBalanceDisplayMeta({
      id: 'bal-1000-2026-06-19',
      label: 'FYRST Hauptkonto',
      role: 'main',
      account_number: '000 0001000 00',
      iban: 'DE09000000000000000001',
      currency: 'EUR',
      balance: 24000.00,
      balance_as_of: '2026-06-19',
      source_file: 'Chat-Bestaetigung 2026-06-21',
      status: 'user_confirmed',
      confidence: 'high',
      note: 'Nutzerbestaetigt.',
    })).toMatchObject({
      value: 24000.00,
      label: '24.000 EUR',
      hasValue: true,
      isMuted: false,
    })
  })

  it('labels the saldo card as a current balance while only result values follow the selected period', () => {
    const period = { mode: 'year', year: 2026, month: 6, from: '2026-01-01', to: '2026-12-31' } as const

    expect(balanceCardSubtitle(period, null)).toBe('Aktueller Kontostand · Ergebniswerte: Jahr 2026')
    expect(balanceCardSubtitle(period, 'BWA 2026')).toBe('Aktueller Kontostand · Ergebniswerte: Jahr 2026 · BWA 2026')
    expect(balanceCardSubtitle(period, null)).not.toMatch(/^Jahr 2026 ·/)
  })

  it('keeps a rollforward source gap visible but marked for review', () => {
    expect(accountBalanceDisplayMeta({
      id: 'bal-1000-2026-01-03',
      label: 'FYRST Hauptkonto',
      role: 'main',
      account_number: '000 0001000 00',
      iban: 'DE09000000000000000001',
      currency: 'EUR',
      balance: 23000.00,
      balance_as_of: '2026-01-03',
      source_file: 'konto-2025.csv',
      status: 'source_gap',
      confidence: 'low',
      note: 'Fortgeschriebener Saldo ist pruefpflichtig.',
    })).toMatchObject({
      value: 23000.00,
      label: '23.000 EUR',
      hasValue: true,
      isMuted: false,
      isReview: true,
    })
  })

  it('does not include closed or missing reserve accounts in the total account balance', () => {
    expect(totalAccountBalanceDisplayValue([
      {
        id: 'bal-1000-2026-06-19',
        label: 'FYRST Hauptkonto',
        role: 'main',
        account_number: '000 0001000 00',
        iban: 'DE09000000000000000001',
        currency: 'EUR',
        balance: 24000.00,
        balance_as_of: '2026-06-19',
        source_file: 'Chat-Bestaetigung 2026-06-21',
        status: 'user_confirmed',
        confidence: 'high',
        note: 'Nutzerbestaetigt.',
      },
      {
        id: 'bal-1001-2025-02-11-closed',
        label: 'FYRST Unterkonto (geschlossen)',
        role: 'tax_reserve',
        account_number: '000 0001000 01',
        iban: 'DE79000000000000000002',
        currency: 'EUR',
        balance: 0,
        balance_as_of: '2025-02-11',
        source_file: 'Kontoauszug_000000100001EUR_2025-02-11.pdf',
        status: 'closed',
        confidence: 'high',
        note: 'Historisches Unterkonto belegt, aber geschlossen.',
      },
      {
        id: 'account-tax-reserve-missing',
        label: 'Steuer-Rücklagenkonto',
        role: 'tax_reserve',
        account_number: '',
        iban: '',
        currency: 'EUR',
        balance: null,
        balance_as_of: null,
        source_file: '',
        status: 'missing',
        confidence: 'low',
        note: 'Quelle fehlt.',
      },
    ], 99999)).toBe(24000.00)
  })

  it('adds an active confirmed reserve account to the total account balance', () => {
    expect(totalAccountBalanceDisplayValue([
      {
        id: 'bal-1000-2026-06-19',
        label: 'FYRST Hauptkonto',
        role: 'main',
        account_number: '000 0001000 00',
        iban: 'DE09000000000000000001',
        currency: 'EUR',
        balance: 24000.00,
        balance_as_of: '2026-06-19',
        source_file: 'Chat-Bestaetigung 2026-06-21',
        status: 'user_confirmed',
        confidence: 'high',
        note: 'Nutzerbestaetigt.',
      },
      {
        id: 'bal-tax-reserve-2026-06-19',
        label: 'Steuer-Rücklagenkonto',
        role: 'tax_reserve',
        account_number: '000 0001000 02',
        iban: 'DE00000000000000001002',
        currency: 'EUR',
        balance: 10000,
        balance_as_of: '2026-06-19',
        source_file: 'steuer-ruecklagenkonto-2026-06-19.csv',
        status: 'confirmed',
        confidence: 'high',
        note: 'Aktueller Kontoauszug.',
      },
    ], 24000.00)).toBe(34000.00)
  })

  it('falls back to the summary balance only when no account list is available', () => {
    expect(totalAccountBalanceDisplayValue(undefined, 24000.00)).toBe(24000.00)
    expect(totalAccountBalanceDisplayValue([], 24000.00)).toBe(24000.00)
    expect(totalAccountBalanceDisplayValue([
      {
        id: 'account-main-missing',
        label: 'FYRST Hauptkonto',
        role: 'main',
        account_number: '',
        iban: '',
        currency: 'EUR',
        balance: null,
        balance_as_of: null,
        source_file: '',
        status: 'missing',
        confidence: 'low',
        note: 'Quelle fehlt.',
      },
    ], 24000.00)).toBeNull()
  })

  it('combines account-balance and bank-transaction sources for a derived saldo chip', () => {
    const data = summary({
      data_sources: [
        {
          id: 'src-drive-fyrst-2026-04-30-balance',
          source_type: 'drive_pdf',
          source_label: 'FYRST Kontoauszug April 2026',
          source_file: 'Kontoauszug_000000100000EUR_2026-04-30.pdf',
          drive_file_id: '',
          period_start: '2026-04-01',
          period_end: '2026-04-30',
          data_domain: 'account_balance',
          confidence: 'high',
          import_status: 'imported',
          notes: 'Saldo-Basis fuer die Fortschreibung.',
        },
        {
          id: 'src-bank-datev-kontobewegungen-2026-h1',
          source_type: 'bank_csv',
          source_label: 'DATEV Bankbewegungen 2026 bis 19.06.',
          source_file: 'kontobewegungen_export (9).csv',
          drive_file_id: '',
          period_start: '2026-01-02',
          period_end: '2026-06-19',
          data_domain: 'bank_transactions',
          confidence: 'high',
          import_status: 'imported',
          notes: 'Bank-Inflow/-Outflow und Saldo-Fortschreibung.',
        },
      ],
    })

    expect(sourceStatus(data, ['account_balance', 'bank_transactions'])).toEqual({
      className: 'ok',
      label: '2 Quellen bestätigt',
    })
    expect(sourceStatus(data, 'account_balance')).toEqual({
      className: 'ok',
      label: '1 Quelle bestätigt',
    })
  })

  it('keeps a missing tax reserve account visible in the saldo source chip', () => {
    const data = summary({
      data_sources: [
        {
          id: 'src-user-confirmed-fyrst-2026-06-19',
          source_type: 'manual',
          source_label: 'Nutzerbestätigung FYRST Saldo 19.06.2026',
          source_file: 'finance-cockpit-data-audit-2026-06-21.md',
          drive_file_id: '',
          period_start: '2026-06-19',
          period_end: '2026-06-19',
          data_domain: 'account_balance',
          confidence: 'high',
          import_status: 'imported',
          notes: 'Hauptkonto-Saldo bestaetigt.',
        },
        {
          id: 'src-bank-datev-kontobewegungen-2026-h1',
          source_type: 'bank_csv',
          source_label: 'DATEV Bankbewegungen 2026 bis 19.06.',
          source_file: 'kontobewegungen_export (9).csv',
          drive_file_id: '',
          period_start: '2026-01-02',
          period_end: '2026-06-19',
          data_domain: 'bank_transactions',
          confidence: 'high',
          import_status: 'imported',
          notes: 'Gerichtete Bankbewegungen fuer Saldo-Fortschreibung.',
        },
        {
          id: 'src-missing-tax-reserve-account',
          source_type: 'manual',
          source_label: 'Aktuelles Steuer-Ruecklagenkonto fehlt',
          source_file: 'finance-cockpit-data-audit-2026-06-21.md',
          drive_file_id: '',
          period_start: '2025-01-15',
          period_end: '2026-12-31',
          data_domain: 'account_balance',
          confidence: 'low',
          import_status: 'blocked',
          notes: 'Kein aktuelles Steuer-Ruecklagenkonto verknuepft.',
        },
      ],
    })

    expect(sourceStatus(data, ['account_balance', 'bank_transactions'])).toEqual({
      className: 'review',
      label: '2 bestätigt · 1 prüfen',
    })
  })

  it('does not flatten mixed imported and ready sources into fully confirmed status', () => {
    const data = summary({
      data_sources: [
        {
          id: 'src-db-woocommerce-revenue',
          source_type: 'db',
          source_label: 'WooCommerce Umsatzdaten',
          source_file: 'Live-DB: belegtransaktion/source=woocommerce',
          drive_file_id: '',
          period_start: '2023-01-01',
          period_end: '2026-12-31',
          data_domain: 'revenue',
          confidence: 'high',
          import_status: 'imported',
          notes: 'Primaerquelle fuer Einnahmen, Bestellungen und Produktmengen.',
        },
        {
          id: 'src-drive-lexoffice-all-2026-06',
          source_type: 'drive_csv',
          source_label: 'Lexoffice Export alle Belege',
          source_file: 'Exporte/export (Alle).csv',
          drive_file_id: 'example-drive-document-1',
          period_start: '2025-01-01',
          period_end: '2026-06-12',
          data_domain: 'receipts',
          confidence: 'medium',
          import_status: 'ready',
          notes: 'Abgleichsquelle, noch nicht als bestaetigte Zahl importiert.',
        },
      ],
    })

    expect(sourceStatus(data, ['revenue', 'receipts'])).toEqual({
      className: 'ready',
      label: '1 bestätigt · 1 bereit',
    })
  })

  it('keeps review work visible even when another source is imported', () => {
    const data = summary({
      data_sources: [
        {
          id: 'src-drive-gewst-2025-advance',
          source_type: 'drive_pdf',
          source_label: 'Musterbescheid Gewerbesteuer',
          source_file: 'Musterbescheid Gewerbesteuer.pdf',
          drive_file_id: '',
          period_start: '2025-01-01',
          period_end: '2025-12-31',
          data_domain: 'total_tax',
          confidence: 'medium',
          import_status: 'imported',
          notes: 'Teilquelle GewSt.',
        },
        {
          id: 'src-drive-est-2025-q2-mahnung-review',
          source_type: 'drive_pdf',
          source_label: 'Demo-Mahnung Einkommensteuer Q1',
          source_file: 'Demo_Mahnung_ESt_Q1.pdf',
          drive_file_id: '',
          period_start: '2025-04-01',
          period_end: '2025-06-30',
          data_domain: 'total_tax',
          confidence: 'low',
          import_status: 'needs_review',
          notes: 'Nicht als Steuerlast importieren.',
        },
      ],
    })

    expect(sourceStatus(data, 'total_tax')).toEqual({
      className: 'review',
      label: '1 bestätigt · 1 prüfen',
    })
  })

  it('surfaces only relevant cockpit-wide data status notes', () => {
    const data = summary({
      data_notes: [
        'Jahresdaten geladen.',
        'Quellenregister: 7 importiert, 2 bereit, 1 brauchen Prüfung/OCR.',
        'Prüfquellen im Register: Internes Steuer-Cockpit Januar 2026 (monthly_tax_planning/needs_review).',
        'Bereite Abgleichsquellen im Register: Lexoffice Export alle Belege (receipts/ready), SuSa 12/2025 USt-Konten (vat/ready).',
        'Quellenregister: 7 importiert, 2 bereit, 1 brauchen Prüfung/OCR.',
        'Finaler ESt/Soli/GewSt-Bescheid fehlt.',
      ],
    })

    expect(dashboardDataStatusNotes(data)).toEqual([
      'Finaler ESt/Soli/GewSt-Bescheid fehlt.',
      'Prüfquellen im Register: Internes Steuer-Cockpit Januar 2026 (monthly_tax_planning/needs_review).',
      'Bereite Abgleichsquellen im Register: Lexoffice Export alle Belege (receipts/ready), SuSa 12/2025 USt-Konten (vat/ready).',
      'Quellenregister: 7 importiert, 2 bereit, 1 brauchen Prüfung/OCR.',
    ])
  })

  it('prioritizes expense classification gaps over generic source-register notes', () => {
    const data = summary({
      data_notes: [
        'EÜR vorläufig: WooCommerce-Netto minus klassifizierte Betriebsausgaben.',
        'Quellenregister: 7 importiert, 2 bereit, 1 brauchen Prüfung/OCR.',
        'Prüfquellen im Register: Internes Steuer-Cockpit Januar 2026 (monthly_tax_planning/needs_review).',
        'Bereite Abgleichsquellen im Register: Lexoffice Export alle Belege (receipts/ready), SuSa 12/2025 USt-Konten (vat/ready).',
        'FYRST Unterkonto (geschlossen): Kein aktuelles Steuer-Rücklagenkonto verknüpft.',
        'Betriebsausgaben-Klassifizierung prüfen für Monate 1, 2, 3, 4, 5, 6: 406 Bank-Outflows / 90000.50 EUR noch offen.',
      ],
    })

    expect(dashboardDataStatusNotes(data)).toEqual([
      'Betriebsausgaben-Klassifizierung prüfen für Monate 1, 2, 3, 4, 5, 6: 406 Bank-Outflows / 90000.50 EUR noch offen.',
      'FYRST Unterkonto (geschlossen): Kein aktuelles Steuer-Rücklagenkonto verknüpft.',
      'Prüfquellen im Register: Internes Steuer-Cockpit Januar 2026 (monthly_tax_planning/needs_review).',
      'Bereite Abgleichsquellen im Register: Lexoffice Export alle Belege (receipts/ready), SuSa 12/2025 USt-Konten (vat/ready).',
    ])
  })

  it('keeps concrete source-register gaps visible over generic source-register counts', () => {
    const data = summary({
      data_notes: [
        'Quellenregister: 7 importiert, 2 bereit, 1 brauchen Prüfung/OCR.',
        'Prüfquellen im Register: Internes Steuer-Cockpit Januar 2026 (monthly_tax_planning/needs_review).',
        'Bereite Abgleichsquellen im Register: Lexoffice Export alle Belege (receipts/ready).',
        'Finaler ESt/Soli/GewSt-Bescheid fehlt.',
        'Bankbewegungen ohne Quellenregister: Buchungen sind vorhanden, aber keine importierte Bank-Transaktionsquelle ist fuer dieses Jahr registriert.',
        'WooCommerce-Umsaetze ohne Quellenregister: Umsaetze sind vorhanden, aber keine importierte Revenue-Quelle ist fuer dieses Jahr registriert.',
      ],
    })

    expect(dashboardDataStatusNotes(data)).toEqual([
      'Finaler ESt/Soli/GewSt-Bescheid fehlt.',
      'Bankbewegungen ohne Quellenregister: Buchungen sind vorhanden, aber keine importierte Bank-Transaktionsquelle ist fuer dieses Jahr registriert.',
      'WooCommerce-Umsaetze ohne Quellenregister: Umsaetze sind vorhanden, aber keine importierte Revenue-Quelle ist fuer dieses Jahr registriert.',
      'Prüfquellen im Register: Internes Steuer-Cockpit Januar 2026 (monthly_tax_planning/needs_review).',
    ])
  })

  it('surfaces unlinked account source gaps in cockpit-wide data status notes', () => {
    const data = summary({
      data_notes: [
        'Saldo aus Kontoauszug 2026-04-30 plus Bankbewegungen bis 2026-06-19.',
        'FYRST Unterkonto geschlossen. Kein aktuelles Steuer-Rücklagenkonto verknüpft.',
      ],
    })

    expect(dashboardDataStatusNotes(data)).toEqual([
      'FYRST Unterkonto geschlossen. Kein aktuelles Steuer-Rücklagenkonto verknüpft.',
    ])
  })

  it('obscures money values inside cockpit-wide data status notes', () => {
    expect(obscureFinancialText('Saldo 24.000,25 EUR per 19.06.2026 bestätigt.', false)).toBe('Saldo •••• EUR per 19.06.2026 bestätigt.')
    expect(obscureFinancialText('Saldo 24.000,25 EUR per 19.06.2026 bestätigt.', true)).toBe('Saldo 24.000,25 EUR per 19.06.2026 bestätigt.')
    expect(obscureFinancialText(
      'Betriebsausgaben-Klassifizierung prüfen: 406 Bank-Outflows / 90000.50 EUR noch offen.',
      false,
    )).toBe('Betriebsausgaben-Klassifizierung prüfen: 406 Bank-Outflows / •••• EUR noch offen.')
    expect(obscureFinancialText('Offener Betrag: € 90000.50', false)).toBe('Offener Betrag: € ••••')
  })

  it('uses the same privacy-safe text for visible data status notes and tooltips', () => {
    const note = 'Betriebsausgaben-Klassifizierung prüfen: 406 Bank-Outflows / 90000.50 EUR noch offen.'
    expect(dataStatusNoteText(note, false)).toBe('Betriebsausgaben-Klassifizierung prüfen: 406 Bank-Outflows / •••• EUR noch offen.')
    expect(dataStatusNoteText(note, true)).toBe(note)
  })

  it('uses the current supported dashboard year for account statement imports', () => {
    expect(currentDashboardYear(new Date('2026-06-22T08:00:00'))).toBe(2026)
  })

  it('falls back to the newest supported year when the system year is outside cockpit data', () => {
    expect(currentDashboardYear(new Date('2031-01-01T08:00:00'))).toBe(2026)
  })

  it('keeps unavailable KPI values semantically unknown instead of converting them to zero', () => {
    expect(kpiDisplayMeta(null, 1200, 'Vorjahr')).toMatchObject({
      hasValue: false,
      change: null,
      detail: 'Quelle unvollständig',
    })
    expect(kpiDisplayMeta(0, 1200, 'Vorjahr')).toMatchObject({
      hasValue: true,
      change: -100,
      detail: 'Vorjahr',
    })
  })

  it('keeps expense KPI values unknown until the selected period is reliable', () => {
    const unreliable = {
      status: 'incomplete',
      label: 'Kosten unvollständig',
      detail: 'Bankabflüsse offen.',
      amountReliable: false,
      resultReliable: false,
    } as const
    const reliable = {
      status: 'confirmed',
      label: 'Monatskosten bestätigt',
      detail: 'Klassifizierte Betriebsausgaben vorhanden.',
      amountReliable: true,
      resultReliable: true,
    } as const

    expect(expenseKpiValue(250, unreliable)).toBeNull()
    expect(expenseKpiValue(0, reliable)).toBe(0)
    expect(expenseKpiValue(null, reliable)).toBeNull()
  })

  it('does not compare expenses against an unreliable previous period', () => {
    const reliable = {
      status: 'confirmed',
      label: 'Monatskosten bestätigt',
      detail: 'Klassifizierte Betriebsausgaben vorhanden.',
      amountReliable: true,
      resultReliable: true,
    } as const
    const previousUnreliable = {
      status: 'missing',
      label: 'Monatskosten fehlen',
      detail: 'Keine Bank- oder Belegkosten importiert.',
      amountReliable: false,
      resultReliable: false,
    } as const

    const current = expenseKpiValue(1000, reliable)
    const previous = expenseKpiValue(250, previousUnreliable)

    expect(previous).toBeNull()
    expect(kpiDisplayMeta(current, previous ?? undefined, 'Vormonat')).toMatchObject({
      hasValue: true,
      change: null,
      detail: 'Kein Vormonat',
    })
  })

  it('does not compare preliminary results against an unreliable previous period', () => {
    const reliable = {
      status: 'confirmed',
      label: 'Monatskosten bestätigt',
      detail: 'Klassifizierte Betriebsausgaben vorhanden.',
      amountReliable: true,
      resultReliable: true,
    } as const
    const previousUnreliable = {
      status: 'incomplete',
      label: 'Kosten unvollständig',
      detail: 'Bankabflüsse offen.',
      amountReliable: false,
      resultReliable: false,
    } as const

    const current = expenseResultValue(4200, reliable)
    const previous = expenseResultValue(2100, previousUnreliable)

    expect(current).toBe(4200)
    expect(previous).toBeNull()
    expect(kpiDisplayMeta(current, previous ?? undefined, 'Vormonat')).toMatchObject({
      hasValue: true,
      change: null,
      detail: 'Kein Vormonat',
    })
  })

  it('keeps the revenue KPI unknown until an imported revenue source exists', () => {
    const data = summary({
      data_sources: [],
      months: months.map(month => ({
        ...month,
        revenue_brutto: month.month === 6 ? 0 : 0,
      })),
    })

    expect(revenueKpiValue(data, 0)).toBeNull()
    expect(kpiDisplayMeta(revenueKpiValue(data, 0), 1200, 'Vorjahr')).toMatchObject({
      hasValue: false,
      detail: 'Quelle unvollständig',
    })
  })

  it('allows a real zero revenue KPI when WooCommerce is imported', () => {
    const data = summary({
      data_sources: [
        {
          id: 'src-db-woocommerce-revenue',
          source_type: 'db',
          source_label: 'WooCommerce Umsatzdaten',
          source_file: 'Live-DB: belegtransaktion/source=woocommerce',
          drive_file_id: '',
          period_start: '2026-01-01',
          period_end: '2026-12-31',
          data_domain: 'revenue',
          confidence: 'high',
          import_status: 'imported',
          notes: '',
        },
      ],
    })

    expect(revenueKpiValue(data, 0)).toBe(0)
    expect(kpiDisplayMeta(revenueKpiValue(data, 0), 1200, 'Vorjahr')).toMatchObject({
      hasValue: true,
      change: -100,
    })
  })

  it('keeps a future revenue KPI unknown even when WooCommerce is imported', () => {
    const period = { mode: 'month', year: 2026, month: 7, from: '2026-07-01', to: '2026-07-31' } as const
    const data = summary({
      year: 2026,
      data_sources: [
        {
          id: 'src-db-woocommerce-revenue',
          source_type: 'db',
          source_label: 'WooCommerce Umsatzdaten',
          source_file: 'Live-DB: belegtransaktion/source=woocommerce',
          drive_file_id: '',
          period_start: '2026-01-01',
          period_end: '2026-12-31',
          data_domain: 'revenue',
          confidence: 'high',
          import_status: 'imported',
          notes: '',
        },
      ],
    })

    expect(revenueKpiValue(data, 0, period, new Date('2026-06-22T12:00:00'))).toBeNull()
    expect(kpiDisplayMeta(revenueKpiValue(data, 0, period, new Date('2026-06-22T12:00:00')), 1200, 'Vormonat')).toMatchObject({
      hasValue: false,
      detail: 'Quelle unvollständig',
    })
  })

  it('keeps a mixed current-and-future custom revenue KPI unknown', () => {
    const period = { mode: 'custom', year: 2026, month: 6, from: '2026-06-01', to: '2026-07-31' } as const
    const data = summary({
      year: 2026,
      data_sources: [
        {
          id: 'src-db-woocommerce-revenue',
          source_type: 'db',
          source_label: 'WooCommerce Umsatzdaten',
          source_file: 'Live-DB: belegtransaktion/source=woocommerce',
          drive_file_id: '',
          period_start: '2026-01-01',
          period_end: '2026-12-31',
          data_domain: 'revenue',
          confidence: 'high',
          import_status: 'imported',
          notes: '',
        },
      ],
      months: months.map(month => ({
        ...month,
        revenue_brutto: month.month === 6 ? 1428 : 0,
      })),
    })

    const value = periodSummaryTotals(data, period).revenueBrutto

    expect(value).toBe(1428)
    expect(revenueKpiValue(data, value, period, new Date('2026-06-22T12:00:00'))).toBeNull()
    expect(kpiDisplayMeta(revenueKpiValue(data, value, period, new Date('2026-06-22T12:00:00')), 1200, 'Vorjahr')).toMatchObject({
      hasValue: false,
      detail: 'Quelle unvollständig',
    })
  })

  it('keeps revenue display values unknown without an annual statement or imported revenue source', () => {
    const period = { mode: 'month', year: 2026, month: 6, from: '2026-06-01', to: '2026-06-30' } as const
    const data = summary({
      year: 2026,
      months: months.map(month => ({
        ...month,
        revenue_netto: month.month === 6 ? 1200 : 0,
      })),
    })

    expect(revenueNettoDisplayValue(data, period, periodSummaryTotals(data, period).revenueNetto)).toBeNull()
  })

  it('allows annual statement revenue for full-year EÜR/BWA displays', () => {
    const period = { mode: 'year', year: 2025, month: 12, from: '2025-01-01', to: '2025-12-31' } as const
    const data = summary({
      year: 2025,
      annual_statement: {
        year: 2025,
        statement_type: 'bwa',
        source_label: 'BWA Jahresuebersicht Dezember 2025',
        source_file: 'Google Drive: BWA-Nr.- 01 Einnahmen-Ausgaben-BWA Jahresuebersicht Dezember 2025.pdf',
        confidence: 'medium',
        income_total: 240000,
        business_expenses_total: 175000,
        preliminary_result: 65000,
        notes: 'Vorlaeufige BWA.',
      },
      effective_statement_totals: {
        revenue_netto: 240000,
        business_expenses_netto: 175000,
        preliminary_result: 65000,
        status: 'provisional',
        source_label: 'BWA Jahresuebersicht Dezember 2025',
        source_file: 'Google Drive: BWA-Nr.- 01 Einnahmen-Ausgaben-BWA Jahresuebersicht Dezember 2025.pdf',
        confidence: 'medium',
        note: 'Vorlaeufige BWA.',
      },
    })

    expect(revenueNettoDisplayValue(data, period, periodSummaryTotals(data, period).revenueNetto)).toBe(240000)
  })

  it('does not use annual statement revenue as a fake monthly distribution', () => {
    const period = { mode: 'month', year: 2025, month: 6, from: '2025-06-01', to: '2025-06-30' } as const
    const data = summary({
      year: 2025,
      annual_statement: {
        year: 2025,
        statement_type: 'bwa',
        source_label: 'BWA Jahresuebersicht Dezember 2025',
        source_file: 'Google Drive: BWA-Nr.- 01 Einnahmen-Ausgaben-BWA Jahresuebersicht Dezember 2025.pdf',
        confidence: 'medium',
        income_total: 240000,
        business_expenses_total: 175000,
        preliminary_result: 65000,
        notes: 'Vorlaeufige BWA.',
      },
    })

    expect(revenueNettoDisplayValue(data, period, periodSummaryTotals(data, period).revenueNetto)).toBeNull()
  })

  it('uses annual EÜR values for full-year totals', () => {
    const data = summary({
      months: months.map(month => ({
        ...month,
        revenue_brutto: month.month === 1 ? 770000 : 0,
        revenue_netto: month.month === 1 ? 640000 : 0,
      })),
      annual_statement: {
        year: 2024,
        statement_type: 'euer',
        source_label: 'Gewinnermittlung 2024 Steuerberaterin',
        source_file: 'Google Drive: Gewinnermittlung_2024_Steuerberaterin.pdf',
        confidence: 'high',
        income_total: 480000,
        business_expenses_total: 380000,
        preliminary_result: 100000,
        notes: '',
      },
      effective_statement_totals: {
        revenue_netto: 480000,
        business_expenses_netto: 380000,
        preliminary_result: 100000,
        status: 'confirmed',
        source_label: 'Gewinnermittlung 2024 Steuerberaterin',
        source_file: 'Google Drive: Gewinnermittlung_2024_Steuerberaterin.pdf',
        confidence: 'high',
        note: '',
      },
    })

    const period = { mode: 'year', year: 2024, month: 12, from: '2024-01-01', to: '2024-12-31' } as const

    expect(periodSummaryTotals(data, period).revenueBrutto).toBe(770000)
    expect(periodSummaryTotals(data, period).revenueNetto).toBe(480000)
    expect(periodSummaryTotals(data, period).businessExpensesNetto).toBe(380000)
    expect(periodSummaryTotals(data, period).preliminaryResult).toBe(100000)
    expect(expenseQuality(data, period)).toMatchObject({
      status: 'confirmed',
      amountReliable: true,
      resultReliable: true,
    })
  })

  it('does not treat missing monthly distribution as zero expenses', () => {
    const data = summary({
      annual_statement: {
        year: 2024,
        statement_type: 'euer',
        source_label: 'Gewinnermittlung 2024 Steuerberaterin',
        source_file: 'Google Drive: Gewinnermittlung_2024_Steuerberaterin.pdf',
        confidence: 'high',
        income_total: 480000,
        business_expenses_total: 380000,
        preliminary_result: 100000,
        notes: '',
      },
      effective_statement_totals: {
        revenue_netto: 480000,
        business_expenses_netto: 380000,
        preliminary_result: 100000,
        status: 'confirmed',
        source_label: 'Gewinnermittlung 2024 Steuerberaterin',
        source_file: 'Google Drive: Gewinnermittlung_2024_Steuerberaterin.pdf',
        confidence: 'high',
        note: '',
      },
    })

    const period = { mode: 'month', year: 2024, month: 6, from: '2024-06-01', to: '2024-06-30' } as const

    expect(periodSummaryTotals(data, period).businessExpensesNetto).toBeNull()
    expect(periodSummaryTotals(data, period).preliminaryResult).toBeNull()
    expect(expenseQuality(data, period)).toMatchObject({
      status: 'missing',
      label: 'Monatskosten fehlen',
      amountReliable: false,
      resultReliable: false,
    })
  })

  it('allows a real zero expense month when monthly coverage is confirmed', () => {
    const data = summary({
      year: 2026,
      months: months.map(month => ({
        ...month,
        revenue_netto: month.month === 6 ? 1200 : 0,
        business_expenses_netto: month.month === 6 ? 0 : null,
        preliminary_result: month.month === 6 ? 1200 : null,
      })),
      expense_coverage: months.map(month => ({
        month: month.month,
        classified_expense_count: 0,
        classified_expenses_netto: 0,
        bank_outflow_count: month.month === 6 ? 0 : 0,
        bank_outflow_total: 0,
        unmatched_outflow_count: 0,
        unmatched_outflow_total: 0,
        coverage_status: month.month === 6 ? 'covered' : 'no_bank_data',
        note: '',
      })),
    })
    const period = { mode: 'month', year: 2026, month: 6, from: '2026-06-01', to: '2026-06-30' } as const

    expect(periodSummaryTotals(data, period).businessExpensesNetto).toBe(0)
    expect(periodSummaryTotals(data, period).preliminaryResult).toBe(1200)
    expect(expenseQuality(data, period)).toMatchObject({
      status: 'confirmed',
      amountReliable: true,
      resultReliable: true,
    })
  })

  it('marks periods with unmatched bank outflows as incomplete', () => {
    const data = summary({
      year: 2026,
      effective_statement_totals: {
        revenue_netto: 60000,
        business_expenses_netto: null,
        preliminary_result: null,
        status: 'incomplete',
        source_label: 'WooCommerce + unvollstaendige Bank-/Belegklassifizierung',
        source_file: 'Live-DB',
        confidence: 'low',
        note: '2 Bank-Outflows / 550 EUR offen.',
      },
      expense_coverage: months.map(month => ({
        month: month.month,
        classified_expense_count: month.month === 6 ? 0 : 1,
        classified_expenses_netto: month.month === 6 ? 0 : 100,
        bank_outflow_count: month.month === 6 ? 2 : 1,
        bank_outflow_total: month.month === 6 ? 550 : 119,
        unmatched_outflow_count: month.month === 6 ? 2 : 0,
        unmatched_outflow_total: month.month === 6 ? 550 : 0,
        coverage_status: month.month === 6 ? 'missing_classification' : 'covered',
        note: '',
      })),
    })

    const period = { mode: 'month', year: 2026, month: 6, from: '2026-06-01', to: '2026-06-30' } as const

    expect(periodSummaryTotals(data, period).businessExpensesNetto).toBeNull()
    expect(periodSummaryTotals(data, period).preliminaryResult).toBeNull()
    expect(expenseQuality(data, period)).toMatchObject({
      status: 'incomplete',
      label: 'Kosten unvollständig',
      amountReliable: false,
      resultReliable: false,
    })
  })

  it('does not expose a fake full-year result when the backend marks EÜR totals incomplete', () => {
    const data = summary({
      year: 2026,
      months: months.map(month => ({
        ...month,
        revenue_netto: month.month === 6 ? 1200 : 0,
        preliminary_result: month.month === 6 ? 1200 : 0,
      })),
      effective_statement_totals: {
        revenue_netto: 1200,
        business_expenses_netto: null,
        preliminary_result: null,
        status: 'incomplete',
        source_label: 'WooCommerce + unvollstaendige Bank-/Belegklassifizierung',
        source_file: 'Live-DB',
        confidence: 'low',
        note: 'Betriebsausgaben sind nicht vollständig klassifiziert.',
      },
    })
    const period = { mode: 'year', year: 2026, month: 12, from: '2026-01-01', to: '2026-12-31' } as const

    expect(periodSummaryTotals(data, period).businessExpensesNetto).toBeNull()
    expect(periodSummaryTotals(data, period).preliminaryResult).toBeNull()
    expect(expenseQuality(data, period)).toMatchObject({
      status: 'incomplete',
      amountReliable: false,
      resultReliable: false,
    })
  })

  it('shows known annual business expenses as a minimum while the yearly EÜR result remains incomplete', () => {
    const data = summary({
      year: 2026,
      months: months.map(month => ({
        ...month,
        revenue_netto: month.month <= 6 ? 1000 : 0,
        business_expenses_netto: month.month === 5 ? 1800.00 : month.month === 6 ? 1600.00 : 0,
        preliminary_result: null,
      })),
      effective_statement_totals: {
        revenue_netto: 60000,
        business_expenses_netto: null,
        preliminary_result: null,
        status: 'incomplete',
        source_label: 'WooCommerce + unvollstaendige Bank-/Belegklassifizierung',
        source_file: 'Live-DB',
        confidence: 'low',
        note: 'Betriebsausgaben sind nicht vollständig klassifiziert.',
      },
      expense_coverage: months.map(month => ({
        month: month.month,
        classified_expense_count: month.month === 5 ? 21 : month.month === 6 ? 19 : 0,
        classified_expenses_netto: month.month === 5 ? 1800.00 : month.month === 6 ? 1600.00 : 0,
        bank_outflow_count: month.month === 5 ? 50 : month.month === 6 ? 64 : 0,
        bank_outflow_total: month.month === 5 ? 14000 : month.month === 6 ? 12000.00 : 0,
        unmatched_outflow_count: month.month === 5 ? 50 : month.month === 6 ? 64 : 0,
        unmatched_outflow_total: month.month === 5 ? 14000 : month.month === 6 ? 12000.00 : 0,
        coverage_status: month.month === 5 || month.month === 6 ? 'partial_classification' : 'no_bank_data',
        note: '',
      })),
    })
    const period = { mode: 'year', year: 2026, month: 12, from: '2026-01-01', to: '2026-12-31' } as const

    expect(periodSummaryTotals(data, period).businessExpensesNetto).toBe(3400.00)
    expect(periodSummaryTotals(data, period).preliminaryResult).toBeNull()
    expect(expenseQuality(data, period)).toMatchObject({
      status: 'incomplete',
      amountReliable: false,
      resultReliable: false,
    })
  })

  it('keeps partial monthly expenses as a minimum while hiding the period result', () => {
    const data = summary({
      year: 2026,
      months: months.map(month => ({
        ...month,
        revenue_netto: month.month === 5 ? 1000 : 0,
        business_expenses_netto: month.month === 5 ? 250 : 0,
        preliminary_result: month.month === 5 ? null : 0,
      })),
      expense_coverage: months.map(month => ({
        month: month.month,
        classified_expense_count: month.month === 5 ? 3 : 0,
        classified_expenses_netto: month.month === 5 ? 250 : 0,
        bank_outflow_count: month.month === 5 ? 8 : 0,
        bank_outflow_total: month.month === 5 ? 1200 : 0,
        unmatched_outflow_count: month.month === 5 ? 5 : 0,
        unmatched_outflow_total: month.month === 5 ? 950 : 0,
        coverage_status: month.month === 5 ? 'partial_classification' : 'no_bank_data',
        note: '',
      })),
    })

    const period = { mode: 'month', year: 2026, month: 5, from: '2026-05-01', to: '2026-05-31' } as const

    expect(periodSummaryTotals(data, period).businessExpensesNetto).toBe(250)
    expect(periodSummaryTotals(data, period).preliminaryResult).toBeNull()
    expect(expenseQuality(data, period)).toMatchObject({
      status: 'incomplete',
      amountReliable: false,
      resultReliable: false,
    })
  })

  it('keeps a backend-null monthly result unknown even when revenue and partial expenses exist', () => {
    const data = summary({
      year: 2026,
      months: months.map(month => ({
        ...month,
        revenue_netto: month.month === 5 ? 1000 : 0,
        business_expenses_netto: month.month === 5 ? 250 : 0,
        preliminary_result: month.month === 5 ? null : 0,
      })),
      expense_coverage: months.map(month => ({
        month: month.month,
        classified_expense_count: month.month === 5 ? 3 : 0,
        classified_expenses_netto: month.month === 5 ? 250 : 0,
        bank_outflow_count: month.month === 5 ? 8 : 0,
        bank_outflow_total: month.month === 5 ? 1200 : 0,
        unmatched_outflow_count: month.month === 5 ? 5 : 0,
        unmatched_outflow_total: month.month === 5 ? 950 : 0,
        coverage_status: month.month === 5 ? 'partial_classification' : 'no_bank_data',
        note: '',
      })),
    })
    const period = { mode: 'month', year: 2026, month: 5, from: '2026-05-01', to: '2026-05-31' } as const

    expect(periodSummaryTotals(data, period).businessExpensesNetto).toBe(250)
    expect(periodSummaryTotals(data, period).preliminaryResult).toBeNull()
  })

  it('calculates savings potential only from reliable EÜR result minus 42% tax reserve and fixed costs', () => {
    expect(calculateSavingsPotential(100000, 12000, 24000, true)).toEqual({
      potentialBase: 100000,
      taxReserve: 42000,
      savings: 22000,
    })
  })

  it('keeps savings potential unknown when the EÜR result is missing or unreliable', () => {
    expect(calculateSavingsPotential(null, 12000, 24000, true)).toEqual({
      potentialBase: null,
      taxReserve: null,
      savings: null,
    })
    expect(calculateSavingsPotential(100000, 12000, 24000, false)).toEqual({
      potentialBase: null,
      taxReserve: null,
      savings: null,
    })
  })

  it('keeps savings potential unknown when fixed-cost sources are missing', () => {
    expect(calculateSavingsPotential(100000, null, 24000, true)).toEqual({
      potentialBase: null,
      taxReserve: null,
      savings: null,
    })
    expect(calculateSavingsPotential(100000, 12000, null, true)).toEqual({
      potentialBase: null,
      taxReserve: null,
      savings: null,
    })
  })

  it('does not compare savings potential across years without a historical private-cost basis', () => {
    const period = { mode: 'year', year: 2026, month: 12, from: '2026-01-01', to: '2026-12-31' } as const
    const previous = comparisonPeriod(period)

    expect(previous?.year).toBe(2025)
    expect(comparableSavingsPotentialValue(12000, period, previous)).toBeNull()
    expect(kpiDisplayMeta(22000, comparableSavingsPotentialValue(12000, period, previous), 'Vorjahr')).toMatchObject({
      hasValue: true,
      change: null,
      detail: 'Kein Vorjahr',
    })
  })

  it('does not compare January savings potential against December of the previous year', () => {
    const period = { mode: 'month', year: 2026, month: 1, from: '2026-01-01', to: '2026-01-31' } as const
    const previous = comparisonPeriod(period)

    expect(previous?.year).toBe(2025)
    expect(comparableSavingsPotentialValue(1200, period, previous)).toBeNull()
  })

  it('allows savings potential comparison inside the same year', () => {
    const period = { mode: 'month', year: 2026, month: 6, from: '2026-06-01', to: '2026-06-30' } as const
    const previous = comparisonPeriod(period)

    expect(previous?.year).toBe(2026)
    expect(comparableSavingsPotentialValue(1200, period, previous)).toBe(1200)
  })

  it('keeps fixed costs unknown when neither plan nor detected private costs are available', () => {
    const period = { mode: 'year', year: 2026, month: 12, from: '2026-01-01', to: '2026-12-31' } as const

    expect(fixedCostsDisplayMeta({
      companyMonthly: null,
      period,
      summary: undefined,
      items: undefined,
      manualIncome: undefined,
    })).toMatchObject({
      companyMonthly: null,
      companyPeriod: null,
      companyReliable: false,
      privateMonthly: null,
      privatePeriod: null,
      privateReliable: false,
      totalMonthly: null,
      totalPeriod: null,
      totalReliable: false,
      privateSource: 'Quelle fehlt',
    })
  })

  it('prorates fixed-cost plan values for partial custom periods instead of billing a full month', () => {
    const period = { mode: 'custom', year: 2026, month: 6, from: '2026-06-15', to: '2026-06-30' } as const
    const items = [
      { id: 'rent', label: 'Miete', amount: 1100, position: 0, created_at: '', updated_at: null },
      { id: 'food', label: 'Lebensmittel', amount: 500, position: 1, created_at: '', updated_at: null },
    ] satisfies BudgetItem[]

    const meta = fixedCostsDisplayMeta({
      companyMonthly: 3000,
      period,
      summary: undefined,
      items,
      manualIncome: 5200,
    })

    expect(periodFactor(period)).toBeCloseTo(16 / 30, 5)
    expect(meta.companyPeriod).toBeCloseTo(1600, 2)
    expect(meta.privateReliable).toBe(true)
    expect(meta.privatePeriod).toBeCloseTo((meta.privateMonthly ?? 0) * 16 / 30, 2)
    expect(meta.totalPeriod).toBeCloseTo((meta.totalMonthly ?? 0) * 16 / 30, 2)
  })

  it('keeps fixed-cost period values unknown when a custom period does not overlap the dashboard year', () => {
    const period = { mode: 'custom', year: 2026, month: 6, from: '2025-01-01', to: '2025-12-31' } as const
    const items = [
      { id: 'rent', label: 'Miete', amount: 1100, position: 0, created_at: '', updated_at: null },
      { id: 'food', label: 'Lebensmittel', amount: 500, position: 1, created_at: '', updated_at: null },
    ] satisfies BudgetItem[]

    const meta = fixedCostsDisplayMeta({
      companyMonthly: 3000,
      period,
      summary: undefined,
      items,
      manualIncome: 5200,
    })

    expect(periodFactor(period)).toBe(0)
    expect(meta.companyMonthly).toBe(3000)
    expect(meta.privateMonthly).toBeGreaterThan(1600)
    expect(meta.totalMonthly).toBeGreaterThan(4600)
    expect(meta.companyPeriod).toBeNull()
    expect(meta.privatePeriod).toBeNull()
    expect(meta.totalPeriod).toBeNull()
    expect(meta.privateMonthly).not.toBeNaN()
  })

  it('uses loaded private budget plan including automatic KV/PV for fixed costs', () => {
    const period = { mode: 'month', year: 2026, month: 6, from: '2026-06-01', to: '2026-06-30' } as const
    const items = [
      { id: 'rent', label: 'Miete', amount: 1100, position: 0, created_at: '', updated_at: null },
      { id: 'food', label: 'Lebensmittel', amount: 500, position: 1, created_at: '', updated_at: null },
    ] satisfies BudgetItem[]

    const meta = fixedCostsDisplayMeta({
      companyMonthly: 3200.00,
      period,
      summary: undefined,
      items,
      manualIncome: 5200,
    })

    expect(meta.companyMonthly).toBe(3200.00)
    expect(meta.companyReliable).toBe(true)
    expect(meta.privateMonthly).toBeGreaterThan(1600)
    expect(meta.privateReliable).toBe(true)
    expect(meta.totalMonthly).toBeGreaterThan(4800.50)
    expect(meta.totalReliable).toBe(true)
    expect(meta.privateSource).toBe('Finanzrechner-Planbasis')
  })

  it('shows detected private bank outflows without treating them as fixed-cost basis for savings', () => {
    const period = { mode: 'month', year: 2026, month: 6, from: '2026-06-01', to: '2026-06-30' } as const
    const data = summary({
      year: 2026,
      months: months.map(month => ({
        ...month,
        private_outflow: month.month === 6 ? 2300.00 : 0,
      })),
    })

    expect(fixedCostsDisplayMeta({
      companyMonthly: 3200.00,
      period,
      summary: data,
      items: undefined,
      manualIncome: undefined,
    })).toMatchObject({
      companyReliable: true,
      privateMonthly: 2300.00,
      privatePeriod: 2300.00,
      privateReliable: false,
      totalReliable: false,
      privateSource: 'Bank-Ist-Abgleich, keine Fixkostenbasis',
    })
  })

  it('keeps private fixed costs incomplete when the automatic KV/PV income basis is missing', () => {
    const period = { mode: 'month', year: 2026, month: 6, from: '2026-06-01', to: '2026-06-30' } as const
    const items = [
      { id: 'rent', label: 'Miete', amount: 1100, position: 0, created_at: '', updated_at: null },
      { id: 'food', label: 'Lebensmittel', amount: 500, position: 1, created_at: '', updated_at: null },
    ] satisfies BudgetItem[]

    expect(fixedCostsDisplayMeta({
      companyMonthly: 3200.00,
      period,
      summary: undefined,
      items,
      manualIncome: null,
    })).toMatchObject({
      privateMonthly: null,
      privatePeriod: null,
      privateReliable: false,
      totalMonthly: null,
      totalPeriod: null,
      totalReliable: false,
      privateSource: 'Quelle fehlt',
    })
  })

  it('does not treat automatic KV/PV alone as a complete private fixed-cost plan', () => {
    const period = { mode: 'month', year: 2026, month: 6, from: '2026-06-01', to: '2026-06-30' } as const

    expect(fixedCostsDisplayMeta({
      companyMonthly: 3200.00,
      period,
      summary: undefined,
      items: [],
      manualIncome: 5200,
    })).toMatchObject({
      privateMonthly: null,
      privatePeriod: null,
      privateReliable: false,
      totalReliable: false,
      privateSource: 'Quelle fehlt',
    })
  })

  it('does not treat a KV/PV-only legacy budget as a complete private fixed-cost plan', () => {
    const period = { mode: 'month', year: 2026, month: 6, from: '2026-06-01', to: '2026-06-30' } as const
    const items = [
      { id: 'kvpv', label: 'Kranken- und Pflegeversicherung', amount: 900, position: 0, created_at: '', updated_at: null },
    ] satisfies BudgetItem[]

    expect(fixedCostsDisplayMeta({
      companyMonthly: 3200.00,
      period,
      summary: undefined,
      items,
      manualIncome: 5200,
    })).toMatchObject({
      privateMonthly: null,
      privatePeriod: null,
      privateReliable: false,
      totalReliable: false,
      privateSource: 'Quelle fehlt',
    })
  })

  it('does not accept a legacy manual KV/PV line as fixed-cost truth without income basis', () => {
    const period = { mode: 'month', year: 2026, month: 6, from: '2026-06-01', to: '2026-06-30' } as const
    const items = [
      { id: 'rent', label: 'Miete', amount: 1100, position: 0, created_at: '', updated_at: null },
      { id: 'kvpv', label: 'Kranken- und Pflegeversicherung', amount: 900, position: 1, created_at: '', updated_at: null },
    ] satisfies BudgetItem[]

    expect(fixedCostsDisplayMeta({
      companyMonthly: 3200.00,
      period,
      summary: undefined,
      items,
      manualIncome: null,
    })).toMatchObject({
      privateMonthly: null,
      privatePeriod: null,
      privateReliable: false,
      totalMonthly: null,
      totalPeriod: null,
      totalReliable: false,
      privateSource: 'Quelle fehlt',
    })
  })

  it('replaces legacy manual KV/PV lines with the automatic KV/PV calculation', () => {
    const period = { mode: 'month', year: 2026, month: 6, from: '2026-06-01', to: '2026-06-30' } as const
    const items = [
      { id: 'rent', label: 'Miete', amount: 1100, position: 0, created_at: '', updated_at: null },
      { id: 'kvpv', label: 'Kranken- und Pflegeversicherung', amount: 9999, position: 1, created_at: '', updated_at: null },
    ] satisfies BudgetItem[]

    const meta = fixedCostsDisplayMeta({
      companyMonthly: 3200.00,
      period,
      summary: undefined,
      items,
      manualIncome: 5200,
    })

    expect(meta.privateReliable).toBe(true)
    expect(meta.privateMonthly).not.toBe(11099)
    expect(meta.privateMonthly).toBeGreaterThan(1100)
    expect(meta.privateSource).toBe('Finanzrechner-Planbasis')
  })

  it('does not display a missing total-tax liability source as a zero liability', () => {
    const data = {
      year: 2026,
      status: 'payments_only',
      payment_source_available: true,
      liabilities: [],
      summary: [
        { kind: 'est', liability: 0, credited: 0, paid: 0, refunded: 0, net_paid: 0, open_amount: null, confidence: 'low', source_labels: [] },
        { kind: 'gewst', liability: 0, credited: 0, paid: 500.00, refunded: 0, net_paid: 500.00, open_amount: null, confidence: 'low', source_labels: [] },
        { kind: 'soli', liability: 0, credited: 0, paid: 0, refunded: 0, net_paid: 0, open_amount: null, confidence: 'low', source_labels: [] },
      ],
      total_liability: null,
      total_credited: 0,
      total_paid: 500.00,
      total_refunded: 0,
      total_net_paid: 500.00,
      total_open: null,
      data_notes: ['Keine Steuerlastquelle fuer 2026 gefunden.'],
    } satisfies TotalTaxSummaryResponse

    expect(totalTaxDisplayMeta(data, true, 2026)).toMatchObject({
      liabilityValue: null,
      liabilityLabel: 'Steuerlastquelle',
      liabilitySubLabel: 'Bescheid noch offen',
      isPaymentsOnly: true,
    })
  })

  it('places tax payments on the tax-year axis by period, not by booking date', () => {
    // exakter Periodenmonat
    expect(taxPaymentPeriodMonth({ period_month: 6, period_quarter: null })).toBe(6)
    // nur Quartal -> Quartals-Endmonat (VZ-Faelligkeit Maerz/Juni/Sept/Dez)
    expect(taxPaymentPeriodMonth({ period_month: null, period_quarter: 1 })).toBe(3)
    expect(taxPaymentPeriodMonth({ period_month: null, period_quarter: 4 })).toBe(12)
    // nur Jahresbezug (z.B. Jahres-Nachzahlung/VZ ohne Quartal) -> Dezember
    expect(taxPaymentPeriodMonth({ period_month: null, period_quarter: null })).toBe(12)
  })

  it('keeps total-tax payment amounts unknown until payment data is loaded', () => {
    expect(paymentAmountDisplayValue(0, false)).toBeNull()
    expect(paymentAmountDisplayValue(500.00, false)).toBeNull()
  })

  it('keeps total-tax payment amounts unknown when the API has no payment source', () => {
    expect(taxPaymentSourceLoaded(undefined, false, false)).toBe(false)
    expect(taxPaymentSourceLoaded({
      year: 2026,
      payment_source_available: false,
      payments: [],
      summary: [],
    }, false, false)).toBe(false)
    expect(taxPaymentSourceLoaded({
      year: 2026,
      payment_source_available: true,
      payments: [],
      summary: [],
    }, false, false)).toBe(true)
  })

  it('allows real zero total-tax payments after payment data is loaded', () => {
    expect(paymentAmountDisplayValue(0, true)).toBe(0)
    expect(paymentAmountDisplayValue(500.00, true)).toBe(500.00)
  })

  it('keeps annual total-tax recognized payments unknown until the tax summary is loaded', () => {
    expect(totalTaxRecognizedPaymentDisplayValue({
      amount: 8200.00,
      isWholeYear: true,
      paymentsLoaded: true,
      totalTaxLoaded: false,
    })).toBeNull()
    expect(totalTaxRecognizedPaymentDisplayValue({
      amount: 8200.00,
      isWholeYear: true,
      paymentsLoaded: true,
      totalTaxLoaded: true,
    })).toBe(8200.00)
    expect(totalTaxRecognizedPaymentDisplayValue({
      amount: 500.00,
      isWholeYear: false,
      paymentsLoaded: true,
      totalTaxLoaded: false,
    })).toBe(500.00)
    expect(totalTaxRecognizedPaymentDisplayValue({
      amount: 0,
      isWholeYear: true,
      paymentsLoaded: true,
      totalTaxLoaded: false,
    })).toBeNull()
  })

  it('keeps partial total-tax liability visible without pretending the year is final', () => {
    const data = {
      year: 2025,
      status: 'partial',
      payment_source_available: true,
      liabilities: [
        {
          id: 'tax-liability-2025-gewst-aug',
          tax_year: 2025,
          kind: 'gewst',
          period_label: 'Vorauszahlung 15.08.2025',
          period_month: 8,
          period_quarter: null,
          due_date: '2025-08-15',
          amount: 2500,
          credited_amount: 0,
          source_label: 'Musterbescheid Gewerbesteuer',
          source_file: 'Musterbescheid Gewerbesteuer.pdf',
          confidence: 'medium',
          notes: 'Weitere Steuerlastquelle fehlt.',
        },
      ],
      summary: [
        { kind: 'est', liability: 0, credited: 0, paid: 0, refunded: 0, net_paid: 0, open_amount: null, confidence: 'low', source_labels: [] },
        { kind: 'gewst', liability: 5000, credited: 0, paid: 0, refunded: 0, net_paid: 0, open_amount: 5000, confidence: 'medium', source_labels: ['Musterbescheid Gewerbesteuer'] },
        { kind: 'soli', liability: 0, credited: 0, paid: 0, refunded: 0, net_paid: 0, open_amount: null, confidence: 'low', source_labels: [] },
      ],
      total_liability: 5000,
      total_credited: 0,
      total_paid: 0,
      total_refunded: 0,
      total_net_paid: 0,
      total_open: null,
      data_notes: ['Finaler ESt/Soli/GewSt-Bescheid fehlt.'],
    } satisfies TotalTaxSummaryResponse

    expect(totalTaxDisplayMeta(data, true, 2025)).toMatchObject({
      liabilityValue: 5000,
      liabilityLabel: 'Teil-/Vorauszahlung',
      liabilitySubLabel: 'Teilquelle, nicht final',
      confidence: 'medium',
      isPartial: true,
    })
  })

  it('recommends income-tax and VAT reserves from confirmed monthly profit and UStVA values', () => {
    const data = summary({
      year: 2026,
      months: months.map(month => month.month === 6
        ? { ...month, revenue_netto: 10000, business_expenses_netto: 4000, preliminary_result: 6000 }
        : month),
    })
    const vat: TaxClassificationResponse = {
      period: { scoped: true, year: 2026, quarter: null, month: 6, von: '2026-06-01', bis: '2026-07-01' },
      total: 3,
      classified: 3,
      unclassified: 0,
      cancelled: 0,
      coverage_pct: 100,
      by_treatment: [],
      by_open_reason: [],
      vorsteuer: {
        inland: { count: 1, vst_sum: 400 },
        reverse_charge_13b: { count: 0, vst_sum: 0 },
        review_auslands_ust: { count: 0, ust_sum: 0 },
        kz66_total: 400,
      },
      ustva: {
        ausgang: [],
        oss: { count: 0, bemessung: 0, ust_bestimmungsland: 0, kz: '45' },
        summen: {
          ausgangs_ust: 1900,
          vorsteuer_kz66: 400,
          igerwerb_vorsteuer_kz61: 0,
          vorsteuer_total: 400,
          zahllast: 1500,
        },
      },
      ausgang_luecke: {
        regime_grenze: '2021-01-01',
        historisch: { count: 0, netto: 0 },
        aktuell: {
          count: 0,
          netto: 0,
          ust: 0,
          by_muster: [],
          betrag_unbekannt: { count: 0, brutto: 0 },
        },
      },
    }

    expect(monthlyTaxReserveMeta(data, vat, 6)).toMatchObject({
      revenueNetto: 10000,
      businessExpensesNetto: 4000,
      profitBasis: 6000,
      reserveQuality: 'confirmed',
      incomeTaxReserve: 2520,
      vatCollected: 1900,
      inputVat: 400,
      vatDue: 1500,
      vatReserve: 1500,
      vatIncomplete: false,
    })
  })

  it('marks income-tax reserve as conservative when monthly expenses are only a partial basis', () => {
    const data = summary({
      year: 2026,
      months: months.map(month => month.month === 6
        ? { ...month, revenue_netto: 10000, business_expenses_netto: 2500, preliminary_result: null }
        : month),
    })
    const vat: TaxClassificationResponse = {
      period: { scoped: true, year: 2026, quarter: null, month: 6, von: '2026-06-01', bis: '2026-07-01' },
      total: 4,
      classified: 2,
      unclassified: 2,
      cancelled: 0,
      coverage_pct: 50,
      by_treatment: [],
      by_open_reason: [{ key: 'offen', label: 'offen', count: 2 }],
      vorsteuer: {
        inland: { count: 1, vst_sum: 100 },
        reverse_charge_13b: { count: 0, vst_sum: 0 },
        review_auslands_ust: { count: 0, ust_sum: 0 },
        kz66_total: 100,
      },
      ustva: {
        ausgang: [],
        oss: { count: 0, bemessung: 0, ust_bestimmungsland: 0, kz: '45' },
        summen: {
          ausgangs_ust: 450,
          vorsteuer_kz66: 100,
          igerwerb_vorsteuer_kz61: 0,
          vorsteuer_total: 100,
          zahllast: 350,
        },
      },
      ausgang_luecke: {
        regime_grenze: '2021-01-01',
        historisch: { count: 0, netto: 0 },
        aktuell: {
          count: 1,
          netto: 500,
          ust: 95,
          by_muster: [],
          betrag_unbekannt: { count: 0, brutto: 0 },
        },
      },
    }

    const meta = monthlyTaxReserveMeta(data, vat, 6)

    expect(meta.reserveQuality).toBe('conservative')
    expect(meta.profitBasis).toBe(7500)
    expect(meta.incomeTaxReserve).toBe(3150)
    expect(meta.incomeTaxDetail).toContain('konservativ')
    expect(meta.vatReserve).toBe(350)
    expect(meta.vatIncomplete).toBe(true)
  })

  it('returns no months when a custom period does not overlap the loaded dashboard year', () => {
    const period = { mode: 'custom', year: 2026, month: 6, from: '2025-01-01', to: '2025-12-31' } as const

    expect(periodMonths(period)).toEqual([])
    expect(periodSummaryTotals(summary({ year: 2026 }), period)).toMatchObject({
      revenueBrutto: 0,
      revenueNetto: 0,
      businessExpensesNetto: null,
      preliminaryResult: null,
    })
  })

  it('treats an exact custom calendar year like the annual view for EÜR sources', () => {
    const data = summary({
      year: 2025,
      annual_statement: {
        year: 2025,
        statement_type: 'bwa',
        source_label: 'BWA 2025',
        source_file: 'Google Drive: BWA-Nr.- 01 Einnahmen-Ausgaben-BWA Jahresuebersicht Dezember 2025.pdf',
        confidence: 'medium',
        income_total: 240000,
        business_expenses_total: 175000,
        preliminary_result: 65000,
        notes: 'Vorläufige BWA, nicht finaler Steuerbescheid.',
      },
      effective_statement_totals: {
        revenue_netto: 240000,
        business_expenses_netto: 175000,
        preliminary_result: 65000,
        status: 'provisional',
        source_label: 'BWA 2025',
        source_file: 'Google Drive: BWA-Nr.- 01 Einnahmen-Ausgaben-BWA Jahresuebersicht Dezember 2025.pdf',
        confidence: 'medium',
        note: 'Vorläufige BWA, nicht finaler Steuerbescheid.',
      },
      data_sources: [
        {
          id: 'src-drive-bwa-2025',
          source_type: 'drive_pdf',
          source_label: 'BWA 2025',
          source_file: 'Google Drive: BWA-Nr.- 01 Einnahmen-Ausgaben-BWA Jahresuebersicht Dezember 2025.pdf',
          drive_file_id: '',
          period_start: '2025-01-01',
          period_end: '2025-12-31',
          data_domain: 'annual_statement',
          confidence: 'medium',
          import_status: 'imported',
          notes: 'Vorläufige BWA.',
        },
      ],
    })
    const period = { mode: 'custom', year: 2025, month: 12, from: '2025-01-01', to: '2025-12-31' } as const

    expect(periodIsExactFullYear(period)).toBe(true)
    expect(periodSummaryTotals(data, period)).toMatchObject({
      revenueNetto: 240000,
      businessExpensesNetto: 175000,
      preliminaryResult: 65000,
    })
    expect(expenseQuality(data, period)).toMatchObject({
      status: 'provisional',
      amountReliable: true,
      resultReliable: true,
    })
    expect(revenueNettoDisplayValue(data, period, periodSummaryTotals(data, period).revenueNetto)).toBe(240000)
    expect(sourceStatus(data, 'annual_statement', period)).toEqual({
      className: 'ok',
      label: '1 Quelle bestätigt',
    })
  })

  it('does not use annual EÜR sources for custom partial-year periods', () => {
    const data = summary({
      year: 2025,
      annual_statement: {
        year: 2025,
        statement_type: 'bwa',
        source_label: 'BWA 2025',
        source_file: 'Google Drive: BWA-Nr.- 01 Einnahmen-Ausgaben-BWA Jahresuebersicht Dezember 2025.pdf',
        confidence: 'medium',
        income_total: 240000,
        business_expenses_total: 175000,
        preliminary_result: 65000,
        notes: 'Vorläufige BWA, nicht finaler Steuerbescheid.',
      },
      effective_statement_totals: {
        revenue_netto: 240000,
        business_expenses_netto: 175000,
        preliminary_result: 65000,
        status: 'provisional',
        source_label: 'BWA 2025',
        source_file: 'Google Drive: BWA-Nr.- 01 Einnahmen-Ausgaben-BWA Jahresuebersicht Dezember 2025.pdf',
        confidence: 'medium',
        note: 'Vorläufige BWA, nicht finaler Steuerbescheid.',
      },
      data_sources: [
        {
          id: 'src-drive-bwa-2025',
          source_type: 'drive_pdf',
          source_label: 'BWA 2025',
          source_file: 'Google Drive: BWA-Nr.- 01 Einnahmen-Ausgaben-BWA Jahresuebersicht Dezember 2025.pdf',
          drive_file_id: '',
          period_start: '2025-01-01',
          period_end: '2025-12-31',
          data_domain: 'annual_statement',
          confidence: 'medium',
          import_status: 'imported',
          notes: 'Vorläufige BWA.',
        },
      ],
    })
    const period = { mode: 'custom', year: 2025, month: 6, from: '2025-01-01', to: '2025-06-30' } as const

    expect(periodIsExactFullYear(period)).toBe(false)
    expect(periodSummaryTotals(data, period).businessExpensesNetto).toBeNull()
    expect(periodSummaryTotals(data, period).preliminaryResult).toBeNull()
    expect(expenseQuality(data, period)).toMatchObject({
      status: 'missing',
      amountReliable: false,
      resultReliable: false,
    })
    expect(sourceStatus(data, 'annual_statement', period)).toEqual({
      className: 'missing',
      label: 'Quelle fehlt',
    })
  })

  it('uses the correct overlapping months for reversed custom ranges across years', () => {
    expect(periodMonths({
      mode: 'custom',
      year: 2026,
      month: 6,
      from: '2027-01-31',
      to: '2025-12-15',
    })).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])
    expect(periodMonths({
      mode: 'custom',
      year: 2026,
      month: 6,
      from: '2026-05-31',
      to: '2025-12-15',
    })).toEqual([1, 2, 3, 4, 5])
  })

  it('uses monthly aggregates only for custom periods that cover full months', () => {
    expect(periodUsesMonthlyAggregates({
      mode: 'custom',
      year: 2026,
      month: 6,
      from: '2026-06-01',
      to: '2026-06-30',
    })).toBe(true)
    expect(periodUsesMonthlyAggregates({
      mode: 'custom',
      year: 2026,
      month: 6,
      from: '2026-06-15',
      to: '2026-06-30',
    })).toBe(false)
    expect(periodUsesMonthlyAggregates({
      mode: 'custom',
      year: 2026,
      month: 6,
      from: '2025-12-15',
      to: '2026-05-31',
    })).toBe(true)
  })

  it('keeps monthly revenue and EÜR aggregates unknown for custom partial-month periods', () => {
    const period = { mode: 'custom', year: 2026, month: 6, from: '2026-06-15', to: '2026-06-30' } as const
    const data = summary({
      year: 2026,
      data_sources: [
        {
          id: 'src-db-woocommerce-revenue',
          source_type: 'db',
          source_label: 'WooCommerce Live-DB',
          source_file: 'Live-DB',
          drive_file_id: '',
          period_start: '2026-01-01',
          period_end: '2026-12-31',
          data_domain: 'revenue',
          confidence: 'high',
          import_status: 'imported',
          notes: 'WooCommerce-Umsätze importiert.',
        },
      ],
      months: months.map(month => ({
        ...month,
        bank_inflow: month.month === 6 ? 3000 : 0,
        bank_outflow: month.month === 6 ? 900 : 0,
        private_outflow: month.month === 6 ? 250 : 0,
        revenue_brutto: month.month === 6 ? 1428 : 0,
        revenue_netto: month.month === 6 ? 1200 : 0,
        business_expenses_netto: month.month === 6 ? 1600.00 : 0,
        preliminary_result: month.month === 6 ? -400.50 : 0,
      })),
      expense_coverage: months.map(month => ({
        month: month.month,
        classified_expense_count: month.month === 6 ? 19 : 0,
        classified_expenses_netto: month.month === 6 ? 1600.00 : 0,
        bank_outflow_count: month.month === 6 ? 19 : 0,
        bank_outflow_total: month.month === 6 ? 1600.00 : 0,
        unmatched_outflow_count: 0,
        unmatched_outflow_total: 0,
        coverage_status: month.month === 6 ? 'covered' : 'no_bank_data',
        note: '',
      })),
    })
    const totals = periodSummaryTotals(data, period)

    expect(totals).toMatchObject({
      bankInflow: 0,
      bankOutflow: 0,
      bankDelta: 0,
      privateOutflow: 0,
      revenueBrutto: 0,
      revenueNetto: 0,
      businessExpensesNetto: null,
      preliminaryResult: null,
    })
    expect(expenseQuality(data, period)).toMatchObject({
      status: 'missing',
      label: 'Tagesdaten fehlen',
      amountReliable: false,
      resultReliable: false,
    })
    expect(revenueKpiValue(data, totals.revenueBrutto, period, new Date('2026-06-22T12:00:00'))).toBeNull()
    expect(revenueNettoDisplayValue(data, period, totals.revenueNetto)).toBeNull()
  })

  it('keeps revenue unknown when a custom period is outside the loaded summary year', () => {
    const period = { mode: 'custom', year: 2026, month: 6, from: '2025-01-01', to: '2025-12-31' } as const
    const data = summary({
      year: 2026,
      data_sources: [
        {
          id: 'src-db-woocommerce-revenue',
          source_type: 'db',
          source_label: 'WooCommerce Live-DB',
          source_file: 'Live-DB',
          drive_file_id: '',
          period_start: '2026-01-01',
          period_end: '2026-12-31',
          data_domain: 'revenue',
          confidence: 'high',
          import_status: 'imported',
          notes: 'WooCommerce-Umsätze importiert.',
        },
      ],
    })

    expect(revenueNettoDisplayValue(data, period, periodSummaryTotals(data, period).revenueNetto)).toBeNull()
    expect(revenueKpiValue(data, periodSummaryTotals(data, period).revenueBrutto, period)).toBeNull()
  })

  it('keeps missing WooCommerce revenue data unknown instead of showing zero sales', () => {
    const period = { mode: 'year', year: 2026, month: 12, from: '2026-01-01', to: '2026-12-31' } as const

    expect(revenueDisplayMeta(undefined, period)).toMatchObject({
      hasData: false,
      periodBrutto: null,
      periodCount: null,
      periodQuantity: null,
      detail: 'WooCommerce-Quelle nicht geladen.',
    })
  })

  it('marks WooCommerce custom periods outside the loaded year as unavailable, not as future zeroes', () => {
    const period = { mode: 'custom', year: 2026, month: 6, from: '2025-01-01', to: '2025-12-31' } as const
    const data = {
      year: 2026,
      source: 'woocommerce',
      total_brutto: 71400,
      total_netto: 60000,
      total_ust_amount: 11400,
      total_orders: 117,
      total_quantity: 146,
      months: months.map(month => ({
        month: month.month,
        brutto: month.month <= 6 ? 100 : 0,
        netto: month.month <= 6 ? 84.03 : 0,
        ust_amount: month.month <= 6 ? 15.97 : 0,
        orders: month.month <= 6 ? 1 : 0,
        quantity: month.month <= 6 ? 1 : 0,
      })),
      products: [],
      monthly_products: {},
    } satisfies WooCommerceRevenueSummary

    expect(revenueDisplayMeta(data, period, new Date('2026-06-22T12:00:00'))).toMatchObject({
      status: 'missing',
      hasData: false,
      periodBrutto: null,
      periodCount: null,
      periodQuantity: null,
      detail: 'Zeitraum liegt nicht im geladenen Jahr 2026.',
      coveredMonths: [],
      futureMonths: [],
    })
  })

  it('marks WooCommerce partial-month custom periods as unavailable without daily sales data', () => {
    const period = { mode: 'custom', year: 2026, month: 6, from: '2026-06-15', to: '2026-06-30' } as const
    const data = {
      year: 2026,
      source: 'woocommerce',
      total_brutto: 71400,
      total_netto: 60000,
      total_ust_amount: 11400,
      total_orders: 117,
      total_quantity: 146,
      months: months.map(month => ({
        month: month.month,
        brutto: month.month === 6 ? 1428 : 0,
        netto: month.month === 6 ? 1200 : 0,
        ust_amount: month.month === 6 ? 228 : 0,
        orders: month.month === 6 ? 3 : 0,
        quantity: month.month === 6 ? 4 : 0,
      })),
      products: [],
      monthly_products: {},
    } satisfies WooCommerceRevenueSummary

    expect(revenueDisplayMeta(data, period, new Date('2026-06-22T12:00:00'))).toMatchObject({
      status: 'missing',
      hasData: false,
      periodBrutto: null,
      periodCount: null,
      periodQuantity: null,
      detail: 'Eigener Zeitraum umfasst Teilmonate; WooCommerce-Daten liegen hier nur als Monatsaggregate vor.',
      coveredMonths: [6],
      futureMonths: [],
    })
  })

  it('labels unavailable WooCommerce periods by the real reason instead of always saying source missing', () => {
    const partialMonthMeta = revenueDisplayMeta({
      year: 2026,
      source: 'woocommerce',
      total_brutto: 71400,
      total_netto: 60000,
      total_ust_amount: 11400,
      total_orders: 117,
      total_quantity: 146,
      months: months.map(month => ({
        month: month.month,
        brutto: month.month === 6 ? 1428 : 0,
        netto: month.month === 6 ? 1200 : 0,
        ust_amount: month.month === 6 ? 228 : 0,
        orders: month.month === 6 ? 3 : 0,
        quantity: month.month === 6 ? 4 : 0,
      })),
      products: [],
      monthly_products: {},
    }, { mode: 'custom', year: 2026, month: 6, from: '2026-06-15', to: '2026-06-30' }, new Date('2026-06-22T12:00:00'))
    const futureMeta = revenueDisplayMeta({
      year: 2026,
      source: 'woocommerce',
      total_brutto: 0,
      total_netto: 0,
      total_ust_amount: 0,
      total_orders: 0,
      total_quantity: 0,
      months: months.map(month => ({ month: month.month, brutto: 0, netto: 0, ust_amount: 0, orders: 0, quantity: 0 })),
      products: [],
      monthly_products: {},
    }, { mode: 'month', year: 2026, month: 7, from: '2026-07-01', to: '2026-07-31' }, new Date('2026-06-22T12:00:00'))
    const missingMeta = revenueDisplayMeta(undefined, { mode: 'year', year: 2026, month: 6, from: '2026-01-01', to: '2026-12-31' })

    expect(revenueUnavailableLabel(partialMonthMeta)).toBe('Tagesdaten fehlen')
    expect(revenueUnavailableMessage(partialMonthMeta)).toBe('Eigener Zeitraum umfasst Teilmonate; WooCommerce-Daten liegen hier nur als Monatsaggregate vor.')
    expect(revenueUnavailableLabel(futureMeta)).toBe('Zeitraum offen')
    expect(revenueUnavailableMessage(futureMeta)).toBe('Zeitraum liegt noch in der Zukunft.')
    expect(revenueUnavailableLabel(missingMeta)).toBe('Quelle fehlt')
    expect(revenueUnavailableMessage(missingMeta)).toBe('WooCommerce-Quelle nicht geladen.')
  })

  it('allows real zero WooCommerce revenue when the source is loaded and the period is covered', () => {
    const period = { mode: 'month', year: 2026, month: 7, from: '2026-07-01', to: '2026-07-31' } as const
    const data = {
      year: 2026,
      source: 'woocommerce',
      total_brutto: 0,
      total_netto: 0,
      total_ust_amount: 0,
      total_orders: 0,
      total_quantity: 0,
      months: months.map(month => ({
        month: month.month,
        brutto: 0,
        netto: 0,
        ust_amount: 0,
        orders: 0,
        quantity: 0,
      })),
      products: [],
      monthly_products: {},
    } satisfies WooCommerceRevenueSummary

    expect(revenueDisplayMeta(data, period, new Date('2026-08-01T12:00:00'))).toMatchObject({
      status: 'loaded',
      hasData: true,
      periodBrutto: 0,
      periodCount: 0,
      periodQuantity: 0,
    })
  })

  it('keeps future WooCommerce revenue periods unknown instead of showing a zero forecast', () => {
    const period = { mode: 'month', year: 2026, month: 7, from: '2026-07-01', to: '2026-07-31' } as const
    const data = {
      year: 2026,
      source: 'woocommerce',
      total_brutto: 71400,
      total_netto: 60000,
      total_ust_amount: 11400,
      total_orders: 117,
      total_quantity: 146,
      months: months.map(month => ({
        month: month.month,
        brutto: month.month <= 6 ? 100 : 0,
        netto: month.month <= 6 ? 84.03 : 0,
        ust_amount: month.month <= 6 ? 15.97 : 0,
        orders: month.month <= 6 ? 1 : 0,
        quantity: month.month <= 6 ? 1 : 0,
      })),
      products: [],
      monthly_products: {},
    } satisfies WooCommerceRevenueSummary

    expect(revenueDisplayMeta(data, period, new Date('2026-06-22T12:00:00'))).toMatchObject({
      status: 'future',
      hasData: false,
      periodBrutto: null,
      periodCount: null,
      periodQuantity: null,
      detail: 'Zeitraum liegt noch in der Zukunft.',
      coveredMonths: [],
      futureMonths: [7],
    })
  })

  it('keeps monthly product lists unavailable for a future selected month', () => {
    const period = { mode: 'month', year: 2026, month: 7, from: '2026-07-01', to: '2026-07-31' } as const
    const data = {
      year: 2026,
      source: 'woocommerce',
      total_brutto: 71400,
      total_netto: 60000,
      total_ust_amount: 11400,
      total_orders: 117,
      total_quantity: 146,
      months: months.map(month => ({
        month: month.month,
        brutto: month.month <= 6 ? 100 : 0,
        netto: month.month <= 6 ? 84.03 : 0,
        ust_amount: month.month <= 6 ? 15.97 : 0,
        orders: month.month <= 6 ? 1 : 0,
        quantity: month.month <= 6 ? 1 : 0,
      })),
      products: [{ label: 'Starter Paket', quantity: 92, brutto: 92000, netto: 50000, orders: 92 }],
      monthly_products: { 6: [{ label: 'Starter Paket', quantity: 2, brutto: 1428, netto: 1200, orders: 2 }] },
    } satisfies WooCommerceRevenueSummary
    const meta = revenueDisplayMeta(data, period, new Date('2026-06-22T12:00:00'))

    expect(revenueProductListState({
      data,
      revenueMeta: meta,
      productScope: 'month',
      selectedMonthAvailable: false,
      selectedLabel: 'Jul',
      selectedQuantity: 0,
      year: 2026,
    })).toMatchObject({
      available: false,
      totalLabel: 'noch nicht verfügbar',
      emptyMessage: 'Zeitraum Jul 2026 liegt noch in der Zukunft.',
    })
  })

  it('keeps annual product lists available when the product switch is set to year', () => {
    const period = { mode: 'month', year: 2026, month: 7, from: '2026-07-01', to: '2026-07-31' } as const
    const data = {
      year: 2026,
      source: 'woocommerce',
      total_brutto: 71400,
      total_netto: 60000,
      total_ust_amount: 11400,
      total_orders: 117,
      total_quantity: 146,
      months: months.map(month => ({
        month: month.month,
        brutto: month.month <= 6 ? 100 : 0,
        netto: month.month <= 6 ? 84.03 : 0,
        ust_amount: month.month <= 6 ? 15.97 : 0,
        orders: month.month <= 6 ? 1 : 0,
        quantity: month.month <= 6 ? 1 : 0,
      })),
      products: [{ label: 'Starter Paket', quantity: 92, brutto: 92000, netto: 50000, orders: 92 }],
      monthly_products: { 6: [{ label: 'Starter Paket', quantity: 2, brutto: 1428, netto: 1200, orders: 2 }] },
    } satisfies WooCommerceRevenueSummary
    const meta = revenueDisplayMeta(data, period, new Date('2026-06-22T12:00:00'))

    expect(revenueProductListState({
      data,
      revenueMeta: meta,
      productScope: 'year',
      selectedMonthAvailable: false,
      selectedLabel: 'Jul',
      selectedQuantity: 0,
      year: 2026,
    })).toMatchObject({
      available: true,
      totalLabel: '146 Stk im Jahr',
      emptyMessage: 'Keine WooCommerce-Positionen für 2026 gefunden.',
    })
  })
})

describe('finance cockpit VAT quality', () => {
  it('treats an empty VAT period as missing data instead of a zero tax liability', () => {
    const data: TaxClassificationResponse = {
      period: { scoped: true, year: 2026, quarter: null, month: 7, von: '2026-07-01', bis: '2026-08-01' },
      total: 0,
      classified: 0,
      unclassified: 0,
      cancelled: 0,
      coverage_pct: 0,
      by_treatment: [],
      by_open_reason: [],
      vorsteuer: {
        inland: { count: 0, vst_sum: 0 },
        reverse_charge_13b: { count: 0, vst_sum: 0 },
        review_auslands_ust: { count: 0, ust_sum: 0 },
        kz66_total: 0,
      },
      ustva: {
        ausgang: [],
        oss: { count: 0, bemessung: 0, ust_bestimmungsland: 0, kz: '45' },
        summen: {
          ausgangs_ust: 0,
          vorsteuer_kz66: 0,
          igerwerb_vorsteuer_kz61: 0,
          vorsteuer_total: 0,
          zahllast: 0,
        },
      },
      ausgang_luecke: {
        regime_grenze: '2021-01-01',
        historisch: { count: 0, netto: 0 },
        aktuell: {
          count: 0,
          netto: 0,
          ust: 0,
          by_muster: [],
          betrag_unbekannt: { count: 0, brutto: 0 },
        },
      },
    }

    expect(vatClassificationQuality(data)).toMatchObject({
      status: 'missing',
      label: 'Keine USt-Daten',
      amountReliable: false,
    })
    expect(vatMonthDisplayMeta(data)).toMatchObject({
      value: null,
      chartValue: 0,
      loaded: true,
      hasVatData: false,
      status: 'missing',
      label: 'keine USt-Daten',
    })
  })

  it('keeps failed VAT classification queries distinct from real empty VAT months', () => {
    expect(vatMonthDisplayMeta(undefined, false, true)).toMatchObject({
      value: null,
      chartValue: 0,
      loaded: false,
      hasVatData: false,
      status: 'source_error',
      label: 'Quelle nicht geladen',
    })
  })

  it('marks classified VAT as incomplete when open outgoing revenue still has tax gap', () => {
    const data: TaxClassificationResponse = {
      period: { scoped: true, year: 2026, quarter: null, month: 6, von: '2026-06-01', bis: '2026-07-01' },
      total: 5,
      classified: 1,
      unclassified: 4,
      cancelled: 0,
      coverage_pct: 20,
      by_treatment: [],
      by_open_reason: [{ key: 'klaerung_offen', label: 'Fachliche Klaerung offen', count: 4 }],
      vorsteuer: {
        inland: { count: 0, vst_sum: 0 },
        reverse_charge_13b: { count: 0, vst_sum: 0 },
        review_auslands_ust: { count: 0, ust_sum: 0 },
        kz66_total: 0,
      },
      ustva: {
        ausgang: [],
        oss: { count: 0, bemessung: 0, ust_bestimmungsland: 0, kz: '45' },
        summen: {
          ausgangs_ust: 6.07,
          vorsteuer_kz66: 0,
          igerwerb_vorsteuer_kz61: 0,
          vorsteuer_total: 0,
          zahllast: 6.07,
        },
      },
      ausgang_luecke: {
        regime_grenze: '2021-01-01',
        historisch: { count: 0, netto: 0 },
        aktuell: {
          count: 2,
          netto: 1200,
          ust: 228,
          by_muster: [],
          betrag_unbekannt: { count: 0, brutto: 0 },
        },
      },
    }

    expect(vatClassificationQuality(data)).toMatchObject({
      status: 'incomplete',
      label: 'USt unvollständig',
      gapTax: 228,
      gapNetto: 1200,
      gapCount: 2,
      coveragePct: 20,
      amountReliable: false,
    })
  })

  it('marks VAT as incomplete when classification is open even without a quantified tax gap', () => {
    const data: TaxClassificationResponse = {
      period: { scoped: true, year: 2026, quarter: null, month: 5, von: '2026-05-01', bis: '2026-06-01' },
      total: 30,
      classified: 9,
      unclassified: 21,
      cancelled: 0,
      coverage_pct: 30,
      by_treatment: [],
      by_open_reason: [
        { key: 'lexoffice_blind', label: 'lexoffice-Belege ohne Steuerdaten', count: 5 },
        { key: 'typ_unklar', label: 'Belegtyp noch unklar', count: 8 },
      ],
      vorsteuer: {
        inland: { count: 0, vst_sum: 0 },
        reverse_charge_13b: { count: 0, vst_sum: 200.00 },
        review_auslands_ust: { count: 0, ust_sum: 0 },
        kz66_total: 200.00,
      },
      ustva: {
        ausgang: [],
        oss: { count: 0, bemessung: 0, ust_bestimmungsland: 0, kz: '45' },
        summen: {
          ausgangs_ust: 1400.00,
          vorsteuer_kz66: 200.00,
          igerwerb_vorsteuer_kz61: 0,
          vorsteuer_total: 200.00,
          zahllast: 1200.00,
        },
      },
      ausgang_luecke: {
        regime_grenze: '2021-01-01',
        historisch: { count: 0, netto: 0 },
        aktuell: {
          count: 0,
          netto: 0,
          ust: 0,
          by_muster: [],
          betrag_unbekannt: { count: 0, brutto: 0 },
        },
      },
    }

    expect(vatClassificationQuality(data)).toMatchObject({
      status: 'incomplete',
      label: 'USt unvollständig',
      gapTax: 0,
      gapCount: 0,
      coveragePct: 30,
      amountReliable: false,
    })
    expect(vatClassificationQuality(data).detail).toContain('USt-Lücke noch nicht bezifferbar')
  })

  it('marks complete VAT classification as confirmed', () => {
    const data = {
      period: { scoped: true, year: 2026, quarter: null, month: 1, von: '2026-01-01', bis: '2026-02-01' },
      total: 4,
      classified: 4,
      unclassified: 0,
      cancelled: 0,
      coverage_pct: 100,
      by_treatment: [],
      by_open_reason: [],
      vorsteuer: {
        inland: { count: 0, vst_sum: 0 },
        reverse_charge_13b: { count: 0, vst_sum: 0 },
        review_auslands_ust: { count: 0, ust_sum: 0 },
        kz66_total: 0,
      },
      ustva: {
        ausgang: [],
        oss: { count: 0, bemessung: 0, ust_bestimmungsland: 0, kz: '45' },
        summen: {
          ausgangs_ust: 100,
          vorsteuer_kz66: 0,
          igerwerb_vorsteuer_kz61: 0,
          vorsteuer_total: 0,
          zahllast: 100,
        },
      },
      ausgang_luecke: {
        regime_grenze: '2021-01-01',
        historisch: { count: 0, netto: 0 },
        aktuell: {
          count: 0,
          netto: 0,
          ust: 0,
          by_muster: [],
          betrag_unbekannt: { count: 0, brutto: 0 },
        },
      },
    } satisfies TaxClassificationResponse

    expect(vatClassificationQuality(data)).toMatchObject({
      status: 'confirmed',
      amountReliable: true,
    })
    expect(vatMonthDisplayMeta(data)).toMatchObject({
      value: 100,
      chartValue: 100,
      loaded: true,
      hasVatData: true,
      status: 'available',
      label: 'offen',
    })
  })

  it('keeps VAT bank payments visible even when VAT classification rows are missing', () => {
    expect(vatPaidDisplayValue({
      hasVatRows: false,
      paidTotal: 2760,
      hasPaymentEvidence: true,
      paymentsLoaded: true,
    })).toBe(2760)
  })

  it('does not show a fake zero VAT payment before payment data is loaded or evidenced', () => {
    expect(vatPaidDisplayValue({
      hasVatRows: false,
      paidTotal: 0,
      hasPaymentEvidence: false,
      paymentsLoaded: true,
    })).toBeNull()
    expect(vatPaidDisplayValue({
      hasVatRows: false,
      paidTotal: 0,
      hasPaymentEvidence: false,
      paymentsLoaded: false,
    })).toBeNull()
  })

  it('does not treat a VAT payment response without source availability as loaded payment data', () => {
    const loaded = taxPaymentSourceLoaded({
      year: 2026,
      payment_source_available: false,
      payments: [],
      summary: [],
    }, false, false)

    expect(loaded).toBe(false)
    expect(vatPaidDisplayValue({
      hasVatRows: true,
      paidTotal: 0,
      hasPaymentEvidence: false,
      paymentsLoaded: loaded,
    })).toBeNull()
  })

  it('does not infer a VAT open amount from zero paid when payment data is unavailable', () => {
    expect(vatOpenDisplayValue({
      hasVatRows: true,
      dueTotal: 2760,
      paidTotal: 0,
      periodIncomplete: false,
      paymentsLoaded: false,
    })).toBeNull()
  })

  it('shows a real zero VAT open amount only after payment data is loaded', () => {
    expect(vatOpenDisplayValue({
      hasVatRows: true,
      dueTotal: 2760,
      paidTotal: 2760,
      periodIncomplete: false,
      paymentsLoaded: true,
    })).toBe(0)
  })

  it('keeps VAT open amount unknown while classification is incomplete', () => {
    expect(vatOpenDisplayValue({
      hasVatRows: true,
      dueTotal: 100,
      paidTotal: 0,
      periodIncomplete: true,
      paymentsLoaded: true,
    })).toBeNull()
  })

  it('treats Q1 VAT bank payments as quarter coverage, not as three exact monthly payments', () => {
    const payment = {
      period_month: null,
      period_quarter: 1,
      period_label: 'Q1 2026',
    }

    expect(taxPaymentCoversMonth(payment, 1)).toBe(true)
    expect(taxPaymentCoversMonth(payment, 2)).toBe(true)
    expect(taxPaymentCoversMonth(payment, 3)).toBe(true)
    expect(taxPaymentCoversMonth(payment, 4)).toBe(false)
    expect(taxPaymentIsExactMonth(payment, 1)).toBe(false)
    expect(taxPaymentQuarterLabel(payment)).toBe('Q1 2026')
  })

  it('recognizes exact monthly VAT payments separately from quarter payments', () => {
    const payment = {
      period_month: 6,
      period_quarter: null,
      period_label: 'Juni 2026',
    }

    expect(taxPaymentCoversMonth(payment, 6)).toBe(true)
    expect(taxPaymentCoversMonth(payment, 5)).toBe(false)
    expect(taxPaymentIsExactMonth(payment, 6)).toBe(true)
    expect(taxPaymentQuarterLabel(payment)).toBeNull()
  })

  it('marks scanned VAT notices as OCR-open source gaps', () => {
    const data = summary({
      data_sources: [
        {
          id: 'src-drive-ust-bescheid-2024',
          source_type: 'drive_pdf',
          source_label: 'Umsatzsteuerbescheid 2024',
          source_file: 'Demo_Umsatzsteuerbescheid.pdf',
          drive_file_id: 'example-drive-document-2',
          period_start: '2024-01-01',
          period_end: '2024-12-31',
          data_domain: 'vat',
          confidence: 'medium',
          import_status: 'needs_ocr',
          notes: 'PDF wurde im Drive-Connector gefunden, Text war aber leer. OCR/Raw-PDF-Extraktion erforderlich.',
        },
      ],
    })

    expect(sourceQuality(data, 'vat')).toMatchObject({
      status: 'review',
      label: 'OCR offen',
      count: 1,
    })
    expect(sourceQuality(data, 'vat').detail).toContain('Umsatzsteuerbescheid 2024')
  })

  it('marks imported VAT sources as confirmed', () => {
    const data = summary({
      data_sources: [
        {
          id: 'src-bwa-vat-2025',
          source_type: 'drive_pdf',
          source_label: 'BWA USt-Zahlung 2025',
          source_file: 'BWA-Nr.- 01 Einnahmen-Ausgaben-BWA Jahresübersicht Dezember 2025.pdf',
          drive_file_id: 'example-drive-document-3',
          period_start: '2025-01-01',
          period_end: '2025-12-31',
          data_domain: 'vat',
          confidence: 'medium',
          import_status: 'imported',
          notes: 'USt-Zahlung 12.400,50 EUR aus BWA 2025.',
        },
      ],
    })

    expect(sourceQuality(data, 'vat')).toMatchObject({
      status: 'confirmed',
      label: 'Quelle bestätigt',
      count: 1,
    })
  })

  it('uses the live tax report as VAT source without implying classification is complete', () => {
    const data = summary({
      year: 2026,
      data_sources: [
        {
          id: 'src-db-tax-report-vat-live',
          source_type: 'db',
          source_label: 'Live Tax-Report / UStVA-Vorschau',
          source_file: 'Live-DB: tax_report_repo + belegtransaktion + vat_entry + tax_rate',
          drive_file_id: '',
          period_start: '2023-01-01',
          period_end: '2026-12-31',
          data_domain: 'vat',
          confidence: 'medium',
          import_status: 'imported',
          notes: 'Primaerquelle fuer Monatsbalken und USt-Luecken; keine finale Bescheidquelle.',
        },
      ],
    })

    expect(sourceQuality(data, 'vat')).toMatchObject({
      status: 'confirmed',
      label: 'Quelle bestätigt',
      count: 1,
    })
    expect(sourceQuality(data, 'vat').detail).toContain('Live Tax-Report')
  })

  it('keeps VAT reconciliation sources distinct from imported live VAT sources', () => {
    const data = summary({
      year: 2025,
      data_sources: [
        {
          id: 'src-drive-bwa-2025-vat',
          source_type: 'drive_pdf',
          source_label: 'BWA 2025 USt-Zahlen',
          source_file: 'BWA-Nr.- 01 Einnahmen-Ausgaben-BWA Jahresübersicht Dezember 2025.pdf',
          drive_file_id: 'example-drive-document-3',
          period_start: '2025-01-01',
          period_end: '2025-12-31',
          data_domain: 'vat',
          confidence: 'medium',
          import_status: 'imported',
          notes: 'USt-Zahlen aus BWA.',
        },
        {
          id: 'src-drive-susa-2025-12-vat',
          source_type: 'drive_csv',
          source_label: 'SuSa 12/2025 USt-Konten',
          source_file: 'Summen- und Saldenliste 12:25.csv',
          drive_file_id: '',
          period_start: '2025-12-01',
          period_end: '2025-12-31',
          data_domain: 'vat',
          confidence: 'medium',
          import_status: 'ready',
          notes: 'Abgleichsquelle fuer USt-Konten.',
        },
      ],
    })

    expect(sourceQuality(data, 'vat')).toMatchObject({
      status: 'ready',
      label: '1 bestätigt · 1 bereit',
      count: 2,
    })
    expect(sourceQuality(data, 'vat').detail).toContain('SuSa 12/2025 USt-Konten')
  })

  it('marks WooCommerce as confirmed primary revenue source with Lexoffice as reconciliation source', () => {
    const data = summary({
      data_sources: [
        {
          id: 'src-db-woocommerce-revenue',
          source_type: 'db',
          source_label: 'WooCommerce Umsatzdaten',
          source_file: 'Live-DB: belegtransaktion/source=woocommerce',
          drive_file_id: '',
          period_start: '2023-01-01',
          period_end: '2026-12-31',
          data_domain: 'revenue',
          confidence: 'high',
          import_status: 'imported',
          notes: 'Primaerquelle fuer Einnahmen, Bestellungen und Produktmengen.',
        },
        {
          id: 'src-drive-lexoffice-all-2026-06',
          source_type: 'drive_csv',
          source_label: 'Lexoffice Export alle Belege',
          source_file: 'Exporte/export (Alle).csv',
          drive_file_id: 'example-drive-document-1',
          period_start: '2025-01-01',
          period_end: '2026-06-12',
          data_domain: 'receipts',
          confidence: 'medium',
          import_status: 'ready',
          notes: 'Belegabgleich fuer Einnahmen/Ausgaben/USt.',
        },
      ],
    })

    expect(sourceQuality(data, ['revenue', 'receipts'])).toMatchObject({
      status: 'ready',
      label: '1 bestätigt · 1 bereit',
      count: 2,
    })
    expect(sourceQuality(data, ['revenue', 'receipts']).detail).toContain('WooCommerce Umsatzdaten')
    expect(sourceQuality(data, ['revenue', 'receipts']).detail).toContain('Lexoffice Export alle Belege')
  })

  it('marks fixed-cost plan sources as confirmed while keeping them separate from bank actuals', () => {
    const data = summary({
      data_sources: [
        {
          id: 'src-db-company-fixed-costs',
          source_type: 'db',
          source_label: 'Firmenfixkosten Vendor-Plan',
          source_file: 'Live-DB: vendor/category cost_type=BETRIEBSAUSG',
          drive_file_id: '',
          period_start: '2023-01-01',
          period_end: '2026-12-31',
          data_domain: 'fixed_costs',
          confidence: 'medium',
          import_status: 'imported',
          notes: 'Planbasis fuer monatliche Firmenfixkosten.',
        },
        {
          id: 'src-manual-private-fixed-costs',
          source_type: 'manual',
          source_label: 'Private Fixkosten Budgetplaner',
          source_file: 'Live-DB: budget_item + budget_setting + KV/PV-Formel',
          drive_file_id: '',
          period_start: '2023-01-01',
          period_end: '2026-12-31',
          data_domain: 'private_fixed_costs',
          confidence: 'high',
          import_status: 'imported',
          notes: 'Nutzer-Planbasis; KV/PV wird automatisch berechnet.',
        },
      ],
    })

    expect(sourceQuality(data, ['fixed_costs', 'private_fixed_costs'])).toMatchObject({
      status: 'confirmed',
      label: 'Quelle bestätigt',
      count: 2,
    })
    expect(sourceQuality(data, ['fixed_costs', 'private_fixed_costs']).detail).toContain('Private Fixkosten Budgetplaner')
  })

  it('recognizes partial total-tax sources instead of treating the total-tax tile as sourceless', () => {
    const data = summary({
      year: 2025,
      data_sources: [
        {
          id: 'src-drive-gewst-2025-advance',
          source_type: 'drive_pdf',
          source_label: 'Musterbescheid Gewerbesteuer',
          source_file: '/data/beispiele/Musterbescheid Gewerbesteuer.pdf',
          drive_file_id: '',
          period_start: '2025-01-01',
          period_end: '2025-12-31',
          data_domain: 'total_tax',
          confidence: 'medium',
          import_status: 'imported',
          notes: 'Teilquelle: GewSt-Vorauszahlungen; weitere Steuerlastquellen sind nicht hinterlegt.',
        },
      ],
    })

    expect(sourceQuality(data, 'total_tax')).toMatchObject({
      status: 'confirmed',
      label: 'Quelle bestätigt',
      count: 1,
    })
    expect(sourceQuality(data, 'total_tax').detail).toContain('Musterbescheid Gewerbesteuer')
  })

  it('flags review-only total-tax sources without hiding imported partial sources', () => {
    const data = summary({
      year: 2025,
      data_sources: [
        {
          id: 'src-drive-gewst-2025-advance',
          source_type: 'drive_pdf',
          source_label: 'Musterbescheid Gewerbesteuer',
          source_file: '/data/beispiele/Musterbescheid Gewerbesteuer.pdf',
          drive_file_id: '',
          period_start: '2025-01-01',
          period_end: '2025-12-31',
          data_domain: 'total_tax',
          confidence: 'medium',
          import_status: 'imported',
          notes: 'Teilquelle: GewSt-Vorauszahlungen; weitere Steuerlastquellen sind nicht hinterlegt.',
        },
        {
          id: 'src-drive-est-2025-q2-mahnung-review',
          source_type: 'drive_pdf',
          source_label: 'Demo-Mahnung Einkommensteuer Q1',
          source_file: '/data/beispiele/Demo_Mahnung_ESt_Q1.pdf',
          drive_file_id: '',
          period_start: '2025-04-01',
          period_end: '2025-06-30',
          data_domain: 'total_tax',
          confidence: 'low',
          import_status: 'needs_review',
          notes: 'OCR-Betrag ist uneindeutig; nicht als Steuerlast importieren.',
        },
      ],
    })

    const quality = sourceQuality(data, 'total_tax')
    expect(quality).toMatchObject({
      status: 'review',
      label: '1 bestätigt · 1 prüfen',
      count: 2,
    })
    expect(quality.detail).toContain('Demo-Mahnung Einkommensteuer Q1')
    expect(quality.detail).toContain('Musterbescheid Gewerbesteuer')
  })
})
