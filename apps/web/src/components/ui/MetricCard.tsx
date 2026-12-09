import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { TrendingUp, TrendingDown, Minus, ArrowRight } from 'lucide-react'

interface Trend {
  value: number
  label: string
  direction: 'up' | 'down' | 'neutral'
}

interface MetricCardProps {
  title: string
  value: string | number
  subtitle?: string
  trend?: Trend
  /** Wenn true: Icon erhält einen farbigen Badge-Hintergrund (primäre Kennzahl) */
  accent?: boolean
  icon?: ReactNode
  /** Wenn gesetzt: Karte wird zu einem klickbaren Drilldown-Link */
  to?: string
}

function TrendIcon({ direction }: { direction: Trend['direction'] }) {
  const props = { size: 12, className: 'inline' }
  if (direction === 'up')   return <TrendingUp {...props} />
  if (direction === 'down') return <TrendingDown {...props} />
  return <Minus {...props} />
}

export function MetricCard({ title, value, subtitle, trend, accent, icon, to }: MetricCardProps) {
  const trendColor =
    trend?.direction === 'up'   ? 'var(--color-success)' :
    trend?.direction === 'down' ? 'var(--color-danger)'  :
                                  'var(--color-text-muted)'

  // Longhand border properties — kein Shorthand, damit Hover-Handler borderColor
  // setzen kann ohne React-Warning ("Removing borderLeft border")
  const cardStyle: React.CSSProperties = {
    background:   'var(--color-surface)',
    borderWidth:  '1px',
    borderStyle:  'solid',
    borderColor:  'var(--color-border)',
    boxShadow:    'var(--shadow-card)',
  }

  // Icon-Badge: subtile Akzentuierung ohne dekoratives Border-Muster
  const iconStyle: React.CSSProperties = icon ? {
    display:        'inline-flex',
    alignItems:     'center',
    justifyContent: 'center',
    width:          '26px',
    height:         '26px',
    borderRadius:   'var(--radius-sm)',
    background:     accent ? 'var(--color-primary-50)' : 'transparent',
    color:          accent ? 'var(--color-primary-600)' : 'var(--color-text-muted)',
    flexShrink:     0,
  } : {}

  const inner = (
    <>
      <div className="flex items-start justify-between gap-2">
        <span
          className="text-xs font-medium uppercase tracking-wide leading-snug"
          style={{ color: 'var(--color-text-muted)' }}
        >
          {title}
        </span>
        {icon && <span style={iconStyle}>{icon}</span>}
      </div>

      <span className="text-2xl font-bold leading-none" style={{ color: 'var(--color-text-primary)' }}>
        {value}
      </span>

      <div className="flex items-center justify-between gap-2">
        {subtitle && (
          <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
            {subtitle}
          </span>
        )}
        {trend && (
          <span className="text-xs font-medium flex items-center gap-1 ml-auto" style={{ color: trendColor }}>
            <TrendIcon direction={trend.direction} />
            {trend.value > 0 ? '+' : ''}{trend.value}% {trend.label}
          </span>
        )}
        {to && !trend && (
          <ArrowRight size={12} className="ml-auto opacity-0 group-hover:opacity-100 transition-opacity" style={{ color: 'var(--color-primary-500)' }} />
        )}
      </div>
    </>
  )

  if (to) {
    return (
      <Link
        to={to}
        className="group rounded-[var(--radius-card)] p-4 flex flex-col gap-2 no-underline block"
        style={{
          ...cardStyle,
          transition: 'border-color 0.15s, box-shadow 0.15s',
          textDecoration: 'none',
        }}
        onMouseEnter={e => {
          e.currentTarget.style.borderColor = 'var(--color-border-strong)'
          e.currentTarget.style.boxShadow   = 'var(--shadow-card), 0 0 0 1px var(--color-border-strong)'
        }}
        onMouseLeave={e => {
          e.currentTarget.style.borderColor = 'var(--color-border)'
          e.currentTarget.style.boxShadow   = 'var(--shadow-card)'
        }}
      >
        {inner}
      </Link>
    )
  }

  return (
    <div className="rounded-[var(--radius-card)] p-4 flex flex-col gap-2" style={cardStyle}>
      {inner}
    </div>
  )
}
