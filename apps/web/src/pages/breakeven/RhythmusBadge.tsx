import type { Freq } from '@/lib/breakeven/freq'

// Rhythmus-Badge (byte-treu fbadge/mtBadge): M=monatlich, Q=mehrmals/J, J=jährlich, 1×=einmalig,
// -=keine Daten. ↕ = Betrag schwankt (varies, ausser bei einmalig). Reine Anzeige (D4); die
// Klick-Interaktion (Sparkline-Expand bzw. once-Toggle in D5) liegt beim Aufrufer.

interface BadgeStyle { ab: string; bg: string; fg: string }

function styleOf(f: Freq): BadgeStyle {
  switch (f.t) {
    case 'monatlich': return { ab: 'M', bg: 'var(--color-primary-500)', fg: 'var(--color-cta-fg)' }
    case 'mehrmals/J': return { ab: 'Q', bg: 'var(--color-primary-100)', fg: 'var(--color-primary-700)' }
    case 'jährlich': return { ab: 'J', bg: 'var(--color-surface-muted, var(--color-surface))', fg: 'var(--color-text-muted)' }
    case 'einmalig': return { ab: '1×', bg: 'var(--color-surface-muted, var(--color-surface))', fg: 'var(--color-text-primary)' }
    default: return { ab: '-', bg: 'transparent', fg: 'var(--color-text-muted)' }
  }
}

export default function RhythmusBadge({ freq }: { freq: Freq }) {
  const s = styleOf(freq)
  const showVar = freq.varies && freq.cat !== 'once'
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 3 }}>
      <span style={{
        display: 'inline-block', minWidth: 18, textAlign: 'center', fontSize: 10, fontWeight: 700,
        padding: '2px 6px', borderRadius: 10, background: s.bg, color: s.fg,
        border: s.bg === 'transparent' ? '1px solid var(--color-border)' : 'none',
      }}>{s.ab}</span>
      {showVar && <span title="Betrag schwankt" style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>↕</span>}
    </span>
  )
}
