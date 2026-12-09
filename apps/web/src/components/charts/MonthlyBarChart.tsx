import {
  ComposedChart,
  Bar,
  ReferenceLine,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from 'recharts'

const MONTH_SHORT = ['Jan','Feb','Mär','Apr','Mai','Jun',
                     'Jul','Aug','Sep','Okt','Nov','Dez']

export interface MonthDataPoint {
  month: number  // 1-12
  ist: number    // biz_share-gewichtete Betriebsausgaben
}

interface Props {
  data: MonthDataPoint[]
  planMonthly: number  // konstanter Planwert aus Vendor-Stammdaten; 0 = kein Plan vorhanden
  year: number
  height?: number
}

function fmtEur(value: number): string {
  if (value >= 1000) return (value / 1000).toFixed(1) + 'k €'
  return value.toFixed(0) + ' €'
}

function CustomTooltip({ active, payload, label, planMonthly }: {
  active?: boolean
  payload?: Array<{ name: string; value: number; color: string }>
  label?: string
  planMonthly: number
}) {
  if (!active || !payload?.length) return null
  return (
    <div style={{
      background: 'var(--color-surface)',
      border: '1px solid var(--color-border)',
      borderRadius: 6,
      padding: '0.6rem 0.8rem',
      fontSize: 12,
      boxShadow: 'var(--shadow-card)',
    }}>
      <div style={{ fontWeight: 600, marginBottom: 4, color: 'var(--color-text-primary)' }}>{label}</div>
      {payload.map(p => (
        <div key={p.name} style={{ color: 'var(--color-text-secondary)', marginBottom: 2 }}>
          <span style={{ color: p.color, marginRight: 6 }}>■</span>
          {p.name}: <strong>{p.value.toLocaleString('de-DE', { minimumFractionDigits: 0, maximumFractionDigits: 0 })} €</strong>
        </div>
      ))}
      {planMonthly > 0 && (
        <div style={{ color: 'var(--color-text-muted)', borderTop: '1px solid var(--color-border)', marginTop: 4, paddingTop: 4 }}>
          Plan: <strong>{planMonthly.toLocaleString('de-DE', { minimumFractionDigits: 0, maximumFractionDigits: 0 })} €</strong>
        </div>
      )}
    </div>
  )
}

export function MonthlyBarChart({ data, planMonthly, year, height = 240 }: Props) {
  if (data.length === 0) return null

  const chartData = data.map(d => ({
    name: MONTH_SHORT[d.month - 1],
    Ist: Math.round(d.ist),
  }))

  const maxIst = Math.max(...data.map(d => d.ist), planMonthly > 0 ? planMonthly : 0)
  // Guard: bei Nulldaten mindestens 1000 als Achsen-Maximum
  const yMax = maxIst > 0 ? Math.ceil(maxIst * 1.1 / 1000) * 1000 : 1000

  // Monate mit Lücken erkennen: wenn nicht alle Monate Jan-lastMonth belegt
  const sortedMonths = data.map(d => d.month).sort((a, b) => a - b)
  const lastMonth = sortedMonths[sortedMonths.length - 1]
  const hasGaps = sortedMonths.length < lastMonth

  return (
    <div>
      <ResponsiveContainer width="100%" height={height}>
        <ComposedChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid
            strokeDasharray="3 3"
            stroke="var(--color-border)"
            vertical={false}
          />
          <XAxis
            dataKey="name"
            tick={{ fontSize: 12, fill: 'var(--color-text-muted)' }}
            axisLine={{ stroke: 'var(--color-border)' }}
            tickLine={false}
          />
          <YAxis
            tickFormatter={fmtEur}
            tick={{ fontSize: 11, fill: 'var(--color-text-muted)' }}
            axisLine={false}
            tickLine={false}
            width={52}
            domain={[0, yMax]}
          />
          <Tooltip content={<CustomTooltip planMonthly={planMonthly} />} />
          <Legend
            wrapperStyle={{ fontSize: 12, paddingTop: 8, color: 'var(--color-text-muted)' }}
          />
          <Bar
            dataKey="Ist"
            name="Ist (importiert)"
            fill="var(--color-primary-500)"
            radius={[3, 3, 0, 0]}
            maxBarSize={48}
          />
          {planMonthly > 0 && (
            <ReferenceLine
              y={planMonthly}
              stroke="var(--color-text-muted)"
              strokeDasharray="6 3"
              strokeWidth={1.5}
              label={{
                value: `Plan ${fmtEur(planMonthly)}/Mon`,
                position: 'insideTopRight',
                fill: 'var(--color-text-muted)',
                fontSize: 11,
              }}
            />
          )}
        </ComposedChart>
      </ResponsiveContainer>

      <p style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 4 }}>
        Ist: importierte Buchungen {year} (Jan–{MONTH_SHORT[lastMonth - 1]}
        {hasGaps ? ', Lücken vorhanden' : ''}) ·
        {planMonthly > 0
          ? ' Plan: monatlicher Planwert aus Vendor-Stammdaten (konstant)'
          : ' Kein Planwert hinterlegt'}
      </p>
    </div>
  )
}
