import { useState } from 'react'
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, LabelList } from 'recharts'
import type { VendorRow } from '@/lib/api/types'
import { sumCosts } from './vendorMath'

type ChartMode = 'yearly' | 'monthly'

interface Props {
  vendors: VendorRow[]   // gefilterte Menge
}

function fmtEurAxis(value: number): string {
  if (value >= 1000) return (value / 1000).toFixed(1) + 'k €'
  return value.toFixed(0) + ' €'
}
function fmtEurLabel(value: number): string {
  return Math.round(value).toLocaleString('de-DE') + ' €'
}

function CategoryTooltip({ active, payload, modeLabel }: {
  active?: boolean; payload?: Array<{ payload: { name: string; value: number } }>; modeLabel: string
}) {
  if (!active || !payload?.length) return null
  const d = payload[0].payload
  return (
    <div style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', borderRadius: 6, padding: '0.5rem 0.7rem', fontSize: 12, boxShadow: 'var(--shadow-card)' }}>
      <div style={{ fontWeight: 600, color: 'var(--color-text-primary)' }}>{d.name}</div>
      <div style={{ color: 'var(--color-text-secondary)' }}>Plan/{modeLabel}: <strong>{fmtEurLabel(d.value)}</strong></div>
    </div>
  )
}

// Aggregiert Plan je Kategorie ueber die gefilterte Menge via sumCosts (Gewichtung
// konsistent mit Summary). Monat/Jahr umschaltbar. Zahlenlabels auf den Balken.
export function VendorCategoryChart({ vendors }: Props) {
  const weighting = 'gesamt' as const
  const [mode, setMode] = useState<ChartMode>('yearly')

  const byCat = new Map<string, VendorRow[]>()
  for (const v of vendors) {
    const key = v.category_name ?? 'Ohne Kategorie'
    if (!byCat.has(key)) byCat.set(key, [])
    byCat.get(key)!.push(v)
  }
  const data = [...byCat.entries()]
    .map(([name, list]) => {
      const c = sumCosts(list, weighting)
      return { name, value: mode === 'monthly' ? c.planMonthly : c.planYearly }
    })
    .filter(d => d.value > 0)
    .sort((a, b) => b.value - a.value)

  const modeLabel = mode === 'monthly' ? 'Monat' : 'Jahr'
  // Schlankere Balken: 14px max statt 26px, Hoehe pro Zeile kleiner -> kompakteres Diagramm.
  const height = Math.max(100, data.length * 26 + 20)

  return (
    <div className="rounded-[var(--radius-card)] px-4 py-3" style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
      <div className="flex items-center justify-between" style={{ marginBottom: 10 }}>
        <div style={{ fontSize: 11, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
          Plan-Kosten pro Kategorie / {modeLabel}
        </div>
        {/* Monat/Jahr-Umschalter */}
        <div className="no-print" style={{ display: 'inline-flex', gap: 2, padding: 2, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)' }}>
          {(['monthly', 'yearly'] as ChartMode[]).map(m => (
            <button key={m} type="button" onClick={() => setMode(m)}
              style={{
                border: 'none', cursor: 'pointer', fontSize: 12, fontWeight: 600, padding: '3px 10px', borderRadius: 'var(--radius-sm)',
                background: mode === m ? 'var(--color-primary-600)' : 'transparent',
                color: mode === m ? '#fff' : 'var(--color-text-muted)',
              }}>
              {m === 'monthly' ? 'Monat' : 'Jahr'}
            </button>
          ))}
        </div>
      </div>

      {data.length === 0 ? (
        <p style={{ fontSize: 13, color: 'var(--color-text-muted)', padding: '1rem 0' }}>Keine Plan-Kosten in der aktuellen Auswahl.</p>
      ) : (
        <ResponsiveContainer width="100%" height={height}>
          <BarChart data={data} layout="vertical" margin={{ top: 0, right: 64, left: 8, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" horizontal={false} />
            <XAxis type="number" tickFormatter={fmtEurAxis} tick={{ fontSize: 11, fill: 'var(--color-text-muted)' }} axisLine={false} tickLine={false} />
            <YAxis type="category" dataKey="name" width={150} tick={{ fontSize: 12, fill: 'var(--color-text-secondary)' }} axisLine={false} tickLine={false} />
            <Tooltip content={<CategoryTooltip modeLabel={modeLabel} />} cursor={{ fill: 'var(--color-surface-raised)' }} />
            <Bar dataKey="value" fill="var(--color-primary-500)" radius={[0, 3, 3, 0]} maxBarSize={14}>
              <LabelList dataKey="value" position="right" formatter={(value) => fmtEurLabel(Number(value))}
                style={{ fill: 'var(--color-text-secondary)', fontSize: 11, fontWeight: 600 }} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      )}
    </div>
  )
}
