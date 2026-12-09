import type { CSSProperties, ReactNode } from 'react'

const headerStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 8,
  margin: '42px 0 16px',
  fontSize: 10,
  textTransform: 'uppercase',
  letterSpacing: '1px',
  color: 'var(--color-text-muted)',
  fontWeight: 700,
  minWidth: 0,
}

const labelStyle: CSSProperties = {
  background: 'var(--color-primary-500)',
  color: 'var(--color-cta-fg)',
  border: '1px solid var(--color-primary-600)',
  fontSize: 10,
  fontWeight: 700,
  textTransform: 'uppercase',
  padding: '5px 12px',
  borderRadius: 20,
  whiteSpace: 'nowrap',
  flexShrink: 0,
  boxShadow: '0 1px 2px rgba(0,0,0,.05)',
}

const lineStyle: CSSProperties = {
  flex: 1,
  height: 1,
  background: 'linear-gradient(90deg, color-mix(in srgb, var(--color-primary-600) 70%, transparent), transparent 65%)',
  minWidth: 24,
}

interface SectionHeaderProps {
  children: ReactNode
  aside?: ReactNode
  style?: CSSProperties
}

export default function SectionHeader({ children, aside, style }: SectionHeaderProps) {
  return (
    <div style={{ ...headerStyle, ...style }}>
      <span style={labelStyle}>{children}</span>
      {aside}
      <div style={lineStyle} />
    </div>
  )
}
