import { BarChart2, Building2, FileQuestion, TrendingUp, CheckCircle, AlertTriangle } from 'lucide-react'
import { useMemo, type ReactNode } from 'react'
import { PageContainer } from '@/components/layout/PageContainer'
import { MetricCard } from '@/components/ui/MetricCard'
import { MonthlyBarChart, type MonthDataPoint } from '@/components/charts/MonthlyBarChart'
import { useOverviewQuery } from '@/lib/api/overview'
import { useAppStore } from '@/app/store/appStore'
import { ROUTES } from '@/app/routes'
import type { MetricItem, MetricFormat } from '@/lib/api/types'

const ICONS: Record<string, ReactNode> = {
  plan_monthly_biz:     <TrendingUp size={14} />,
  plan_active_vendors:  <Building2 size={14} />,
  actual_biz_ytd:       <CheckCircle size={14} />,
  actual_no_data:       <BarChart2 size={14} />,
  unmatched_bookings:   <FileQuestion size={14} />,
  over_plan_vendors:    <AlertTriangle size={14} />,
}

// Drilldown-Ziele — dynamisch mit Jahr damit Zielseite denselben Kontext zeigt.
// plan_monthly_biz: kein Drilldown (aggregierte Summe, keine sinnvolle Liste).
// unmatched_bookings: zählt jahres-gescopt (overview_repo._fetch_operational_metrics filtert
//   auf year) — konsistent zur Bookings-Zielseite, die immer den selektierten Jahrgang zeigt.
function buildDrilldown(year: number): Record<string, string> {
  return {
    plan_active_vendors: ROUTES.expenses({ status: 'active' }),
    actual_biz_ytd:      ROUTES.bookings({ status: 'matched', year }),
    unmatched_bookings:  ROUTES.bookings({ status: 'unmatched', year }),
    over_plan_vendors:   ROUTES.expenses({ over_plan: 1, year }),
  }
}

function formatValue(value: number, format: MetricFormat): string {
  if (format === 'currency') {
    return value.toLocaleString('de-DE', { minimumFractionDigits: 0, maximumFractionDigits: 0 }) + ' €'
  }
  if (format === 'percent') return value.toFixed(1) + ' %'
  return value.toLocaleString('de-DE')
}

function MetricSkeleton() {
  return (
    <div className="rounded-[var(--radius-card)] p-4 h-24 animate-pulse"
      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }} />
  )
}

function SectionLabel({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-center gap-2 mb-3">
      <span className="text-xs font-semibold uppercase tracking-widest" style={{ color: 'var(--color-text-muted)' }}>
        {children}
      </span>
      <div className="flex-1 h-px" style={{ background: 'var(--color-border)' }} />
    </div>
  )
}

function MetricGrid({
  items, isLoading, count = 3, drilldown,
}: {
  items: MetricItem[]
  isLoading: boolean
  count?: number
  drilldown: Record<string, string>
}) {
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
      {isLoading
        ? Array.from({ length: count }).map((_, i) => <MetricSkeleton key={i} />)
        : items.map((m, i) => (
            <MetricCard
              key={m.key}
              title={m.label}
              value={formatValue(m.value, m.format)}
              subtitle={m.subtitle}
              accent={i === 0}
              icon={ICONS[m.key]}
              to={drilldown[m.key]}
            />
          ))
      }
    </div>
  )
}

export default function DashboardPage() {
  const { selectedYear } = useAppStore()
  const { data, isLoading, isError } = useOverviewQuery(selectedYear)
  const drilldown = buildDrilldown(selectedYear)

  // Chart-Daten: biz_share-gewichtetes Ist aus Overview (gleiche Semantik wie Plan)
  const planMonthly = data?.plan_metrics.find(m => m.key === 'plan_monthly_biz')?.value ?? 0
  const chartData = useMemo((): MonthDataPoint[] =>
    (data?.monthly_ist ?? []).map(m => ({ month: m.month, ist: m.ist_biz })),
    [data?.monthly_ist]
  )

  return (
    <PageContainer title="Übersicht" description={`Kosten und KPIs — ${selectedYear}`}>
      {isError && (
        <div className="rounded-[var(--radius-card)] px-4 py-3 text-sm mb-6"
          style={{ background: 'var(--color-surface)', color: 'var(--color-danger)', border: '1px solid var(--color-border)' }}>
          Backend nicht erreichbar. Läuft <code>apps/api</code> auf Port 8001?
        </div>
      )}

      <div className="mb-6">
        <SectionLabel>Planwerte (vendor-basiert · jahresunabhängig)</SectionLabel>
        <MetricGrid items={data?.plan_metrics ?? []} isLoading={isLoading} count={2} drilldown={drilldown} />
      </div>

      <div className="mb-6">
        <SectionLabel>Ist-Werte (erfasste Buchungen {selectedYear})</SectionLabel>
        <MetricGrid items={data?.actual_metrics ?? []} isLoading={isLoading} count={1} drilldown={drilldown} />
        {!isLoading && data && (
          <p className="mt-2 text-xs" style={{ color: 'var(--color-text-muted)' }}>
            Nur Monate mit erfassten Buchungen. Kein Jahres-Forecast ohne vollständige Datenbasis.
          </p>
        )}
      </div>

      <div className="mb-6">
        <SectionLabel>System</SectionLabel>
        <MetricGrid items={data?.operational_metrics ?? []} isLoading={isLoading} count={1} drilldown={drilldown} />
      </div>

      {/* Comparison: nur anzeigen wenn Daten vorhanden */}
      {(isLoading || (data?.comparison_metrics ?? []).length > 0) && (
        <div className="mb-6">
          <SectionLabel>Plan-vs-Ist (konservativ)</SectionLabel>
          <MetricGrid items={data?.comparison_metrics ?? []} isLoading={isLoading} count={1} drilldown={drilldown} />
          {!isLoading && data && (
            <p className="mt-2 text-xs" style={{ color: 'var(--color-text-muted)' }}>
              Nur Vendors gezählt die ihr volles Jahresbudget bereits überschritten haben.
              Kein Forecast auf Restjahr.
            </p>
          )}
        </div>
      )}

      {/* Monatsverlauf Chart: auch ohne Planwert anzeigen (ReferenceLine intern geprüft) */}
      {chartData.length > 0 && (
        <div
          className="rounded-[var(--radius-card)] p-4"
          style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
        >
          <div style={{ fontSize: 10, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.06em', marginBottom: '0.75rem' }}>
            Monatsverlauf {selectedYear} — Ist vs. Plan
          </div>
          <MonthlyBarChart
            data={chartData}
            planMonthly={planMonthly}
            year={selectedYear}
          />
        </div>
      )}
    </PageContainer>
  )
}
