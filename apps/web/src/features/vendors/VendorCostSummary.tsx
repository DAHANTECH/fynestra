import type { CostFields } from './vendorMath'
import type { VendorRow } from '@/lib/api/types'

function fmt(n: number) {
  return n.toLocaleString('de-DE', { minimumFractionDigits: 0, maximumFractionDigits: 0 }) + ' €'
}

interface Props {
  filteredCount: number
  filtered: CostFields
  year: number
  periodLabel?: string   // z.B. "Q1 2026", "März 2026", "01.01-31.03.2026"
  // Alle gefilterten Zeilen fuer Firma/Privat-Split und Groessten-Posten
  allRows: VendorRow[]
}

function Kpi({ label, value, accent, title, small }: {
  label: string; value: string; accent?: boolean; title?: string; small?: boolean
}) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 1 }} title={title}>
      <span style={{ fontSize: 10.5, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
        {label}
      </span>
      <span style={{
        fontSize: small ? 14 : 17, fontWeight: 700, fontVariantNumeric: 'tabular-nums',
        color: accent ? 'var(--color-accent-text)' : 'var(--color-text-primary)',
      }}>
        {value}
      </span>
    </div>
  )
}

function Divider() {
  return <div style={{ width: 1, height: 32, background: 'var(--color-border)', flexShrink: 0 }} />
}

export function VendorCostSummary({
  filteredCount, filtered, year, allRows, periodLabel,
}: Props) {
  const displayPeriod = periodLabel ?? String(year)
  const gezahltMon = filtered.istYearly > 0 ? filtered.istYearly / 12 : 0

  // Firma vs. Privat aus den gefilterten Zeilen (client-seitig)
  const firmaSum = allRows
    .filter(v => v.cost_type === 'BETRIEBSAUSG')
    .reduce((s, v) => s + v.ist_jahr_brutto, 0)
  const privatSum = allRows
    .filter(v => v.cost_type === 'PRIVATAUSG')
    .reduce((s, v) => s + v.ist_jahr_brutto, 0)

  // Groesster Posten nach Ist/Jahr (nicht nach Plan)
  const groessterPosten = allRows.length > 0
    ? allRows.reduce((m, v) => v.ist_jahr_brutto > m.ist_jahr_brutto ? v : m, allRows[0])
    : null
  const hatGroessten = groessterPosten && groessterPosten.ist_jahr_brutto > 0

  return (
    <div className="rounded-[var(--radius-card)]"
      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', overflow: 'hidden' }}>

      {/* Hauptzeile */}
      <div className="flex items-center flex-wrap gap-x-6 gap-y-3 px-4 py-3">

        {/* Anzahl */}
        <span style={{ fontSize: 12, color: 'var(--color-text-muted)', flexShrink: 0 }}>
          <strong style={{ color: 'var(--color-text-primary)', fontSize: 15 }}>{filteredCount}</strong> Posten
        </span>

        <Divider />

        {/* Gezahlt Jahr + Monat */}
        <Kpi
          label={`Gezahlt ${displayPeriod}`}
          value={filtered.istYearly > 0 ? fmt(filtered.istYearly) : '—'}
          title={`Tatsächlich bezahlte Beträge ${displayPeriod} laut Buchungen`}
        />
        {gezahltMon > 0 && (
          <Kpi
            label="Ø / Monat"
            value={fmt(gezahltMon)}
            title="Durchschnitt pro Monat (Gezahlt/Jahr ÷ 12)"
            small
          />
        )}

        {(firmaSum > 0 || privatSum > 0) && (
          <>
            <Divider />
            {/* Firma: Jahr + Monat */}
            {firmaSum > 0 && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}
                title="Betriebsausgaben (cost_type=BETRIEBSAUSG)">
                <span style={{ fontSize: 10.5, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                  Firma / Jahr
                </span>
                <span style={{ fontSize: 15, fontWeight: 700, fontVariantNumeric: 'tabular-nums' }}>
                  {fmt(firmaSum)}
                </span>
                <span style={{ fontSize: 11, color: 'var(--color-text-muted)', fontVariantNumeric: 'tabular-nums' }}>
                  Ø {fmt(firmaSum / 12)}/Mon
                </span>
              </div>
            )}
            {/* Privat: Jahr + Monat */}
            {privatSum > 0 && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}
                title="Privatausgaben (cost_type=PRIVATAUSG)">
                <span style={{ fontSize: 10.5, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                  Privat / Jahr
                </span>
                <span style={{ fontSize: 15, fontWeight: 700, fontVariantNumeric: 'tabular-nums', color: 'var(--color-text-secondary)' }}>
                  {fmt(privatSum)}
                </span>
                <span style={{ fontSize: 11, color: 'var(--color-text-muted)', fontVariantNumeric: 'tabular-nums' }}>
                  Ø {fmt(privatSum / 12)}/Mon
                </span>
              </div>
            )}
          </>
        )}

        {hatGroessten && (
          <>
            <Divider />
            {/* Groesster Posten */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: 1 }}
              title={`Größter Posten nach Gezahlt/${year}`}>
              <span style={{ fontSize: 10.5, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                Größter Posten
              </span>
              <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--color-text-secondary)', whiteSpace: 'nowrap' }}>
                {groessterPosten!.name}
                <span style={{ fontSize: 12, color: 'var(--color-text-muted)', fontWeight: 400, marginLeft: 4 }}>
                  {fmt(groessterPosten!.ist_jahr_brutto)}/J
                </span>
              </span>
            </div>
          </>
        )}
      </div>

    </div>
  )
}
