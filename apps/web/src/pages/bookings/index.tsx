import { useMemo } from 'react'
import { useSearchParams } from 'react-router-dom'
import { createColumnHelper } from '@tanstack/react-table'
import { PageContainer } from '@/components/layout/PageContainer'
import { FilterBar, type FilterConfig } from '@/components/filters/FilterBar'
import { DataTable } from '@/components/tables/DataTable'
import { useBookingsQuery } from '@/lib/api/bookings'
import { useAppStore } from '@/app/store/appStore'
import type { BookingItem, BookingStatus } from '@/lib/api/types'

const STATUS_STYLE: Record<BookingStatus, { bg: string; color: string; label: string }> = {
  matched:   { bg: 'var(--status-active-bg)',    color: 'var(--status-active-fg)',    label: 'Zugeordnet' },
  unmatched: { bg: 'var(--status-paused-bg)',     color: 'var(--status-paused-fg)',    label: 'Offen' },
  ignored:   { bg: 'var(--color-surface-raised)', color: 'var(--color-text-muted)',    label: 'Ignoriert' },
}

function shortSource(s: string): string {
  const m = s.match(/(\d{4}-\d{2})/)
  if (m) {
    const [year, month] = m[1].split('-')
    const months = ['', 'Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun',
                    'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']
    return `${months[parseInt(month, 10)]} ${year}`
  }
  return s.replace(/\.csv$/i, '').slice(0, 20)
}

function fmt(n: number) {
  return n.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €'
}

const col = createColumnHelper<BookingItem>()
const COLUMNS = [
  col.accessor('date', {
    header: 'Datum',
    cell: info => <span style={{ fontVariantNumeric: 'tabular-nums', color: 'var(--color-text-muted)', fontSize: 12 }}>{info.getValue()}</span>,
  }),
  col.accessor('counterparty', {
    header: 'Gegenpartei',
    cell: info => <span className="font-medium" style={{ color: 'var(--color-text-primary)' }}>{info.getValue() || '—'}</span>,
  }),
  col.accessor('purpose', {
    header: 'Verwendungszweck',
    enableSorting: false,
    cell: info => {
      const p = info.getValue() as string
      if (!p) return <span style={{ color: 'var(--color-text-muted)' }}>—</span>
      const display = p.length > 55 ? p.slice(0, 55) + '…' : p
      return <span title={p} style={{ color: 'var(--color-text-secondary)', fontSize: 12 }}>{display}</span>
    },
  }),
  col.accessor('amount', {
    header: 'Betrag',
    cell: info => <span style={{ fontVariantNumeric: 'tabular-nums', fontWeight: 600 }}>{fmt(info.getValue() as number)}</span>,
  }),
  col.accessor('status', {
    header: 'Status',
    enableSorting: false,
    cell: info => {
      const s = info.getValue() as BookingStatus
      const style = STATUS_STYLE[s] ?? STATUS_STYLE.matched  // Defensiv: unbekannter Status → Fallback
      return (
        <span style={{ fontSize: 11, fontWeight: 600, padding: '2px 7px', borderRadius: 4, background: style.bg, color: style.color }}>
          {style.label}
        </span>
      )
    },
  }),
  col.accessor('vendor_name', {
    header: 'Zugeordnet zu',
    enableSorting: false,
    cell: info => {
      const v = info.getValue() as string | null
      if (!v) return <span style={{ color: 'var(--color-text-muted)', fontSize: 12 }}>—</span>
      return <span style={{ fontSize: 12 }}>{v}</span>
    },
  }),
  col.accessor('source_file', {
    header: 'Quelle',
    enableSorting: false,
    cell: info => <span style={{ color: 'var(--color-text-muted)', fontSize: 11 }}>{shortSource(info.getValue() as string)}</span>,
  }),
]

const FILTER_CONFIG: FilterConfig[] = [
  { type: 'search', key: 'search', placeholder: 'Gegenpartei oder Verwendungszweck…' },
  {
    type: 'select',
    key: 'status',
    label: 'Alle Status',
    options: [
      { value: 'unmatched', label: 'Offen' },
      { value: 'matched',   label: 'Zugeordnet' },
      { value: 'ignored',   label: 'Ignoriert' },
    ],
  },
]

export default function BookingsPage() {
  const { selectedYear } = useAppStore()
  // URL-Params als einzige Quelle — Drilldowns von Dashboard landen mit korrektem Status
  const [searchParams, setSearchParams] = useSearchParams()
  const rawStatus = searchParams.get('status') ?? ''
  const search    = searchParams.get('search')  ?? ''

  // Ungültige URL-Status-Werte (z.B. altes Bookmark) werden ignoriert → kein API-422
  const VALID_STATUSES: BookingStatus[] = ['matched', 'unmatched', 'ignored']
  const status = (VALID_STATUSES as string[]).includes(rawStatus) ? rawStatus : ''

  const handleChange = (key: string, value: string) => {
    setSearchParams(prev => {
      if (value) prev.set(key, value)
      else prev.delete(key)
      return new URLSearchParams(prev)
    }, { replace: true })
  }

  const { data = [], isLoading, isError } = useBookingsQuery({
    status: (status as BookingStatus) || undefined,
    search: search || undefined,
    year: selectedYear,
  })

  const totalAmount = useMemo(() => data.reduce((s, b) => s + b.amount, 0), [data])

  return (
    <PageContainer
      title="Bankbewegungen"
      description={`Importierte Kontobuchungen ${selectedYear} — read-only`}
      actions={
        data.length > 0 ? (
          <span className="text-sm" style={{ color: 'var(--color-text-muted)' }}>
            {data.length} Buchungen · {fmt(totalAmount)}
          </span>
        ) : undefined
      }
    >
      {isError && (
        <div className="rounded-[var(--radius-card)] px-4 py-3 text-sm mb-4"
          style={{ background: 'var(--color-surface)', color: 'var(--color-danger)', border: '1px solid var(--color-border)' }}>
          Backend nicht erreichbar. Läuft <code>apps/api</code> auf Port 8001?
        </div>
      )}

      <div className="flex flex-col gap-4">
        <FilterBar
          filters={FILTER_CONFIG}
          values={{ status, search }}
          onChange={handleChange}
        />
        <DataTable
          data={data}
          columns={COLUMNS}
          isLoading={isLoading}
          emptyMessage={
            status === 'unmatched'
              ? 'Keine offenen Buchungen — alle wurden zugeordnet oder ignoriert.'
              : 'Keine Buchungen für diese Filter.'
          }
          pageSize={25}
        />
      </div>
    </PageContainer>
  )
}
