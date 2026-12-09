import type { CostJump } from '@/lib/breakeven/costJumps'
import { jumpTitle } from '@/lib/breakeven/costJumps'

// Kostensprung-Warnung (byte-treu renderJumps): Banner mit den aktuellen Spruengen, absteigend
// nach Aufschlag. Klick auf einen Eintrag springt zur Zeile in der Jahres-Tabelle (onJumpTo).
// Anti-slop (design-quality.md): scharfe Ecken (border-radius 0), grauer 1px-Allseit-Rahmen +
// 2px-Akzent-Linie OBEN (kein Accent-borderLeft), dezenter Warning-Tint, EIN sanfter Schatten.
// Die Warnung traegt das Icon + die farbige Fett-Schrift, nicht der Container-Rand.

const f0eur = (n: number) => Math.round(n).toLocaleString('de-DE') + ' €'

export default function JumpAlert({ jumps, onJumpTo }: { jumps: CostJump[]; onJumpTo: (id: string) => void }) {
  if (!jumps.length) return null
  const sorted = [...jumps].sort((a, b) => b.pct - a.pct)
  const head = jumps.length === 1
    ? '1 Posten liegt aktuell deutlich über seinem üblichen Monatswert'
    : `${jumps.length} Posten liegen aktuell deutlich über ihrem üblichen Monatswert`
  return (
    <div style={{
      display: 'flex', gap: 9, alignItems: 'flex-start',
      background: 'color-mix(in srgb, var(--color-warning) 8%, transparent)',
      border: '1px solid var(--color-border)', borderTop: '2px solid var(--color-warning)',
      borderRadius: 0, boxShadow: '0 1px 3px rgba(0,0,0,.08)',
      padding: '9px 11px', margin: '0 0 11px', fontSize: 12, lineHeight: 1.5, color: 'var(--color-text-primary)',
    }}>
      <span style={{ fontSize: 14, flex: '0 0 auto' }}>⚠</span>
      <span>
        <b style={{ color: 'var(--color-warning)' }}>Kostensprung erkannt</b> - {head}. Prüfen (Preiserhöhung, Mehr-Nutzung oder versehentliches Upgrade?):
        <div style={{ marginTop: 4, display: 'flex', flexWrap: 'wrap', gap: '3px 10px' }}>
          {sorted.map((j) => (
            <button key={j.id} type="button" onClick={() => onJumpTo(j.id)} title={`${jumpTitle(j)} (klicken: zur Zeile)`}
              style={{ border: 'none', background: 'none', cursor: 'pointer', fontSize: 12, color: 'var(--color-text-muted)', padding: '1px 4px', borderRadius: 5, textAlign: 'left' }}>
              <span style={{ color: 'var(--color-text-primary)', fontWeight: 700 }}>{j.name}</span> {j.mon} <b>{f0eur(j.cur)}</b>{' '}
              <span style={{ color: 'var(--color-warning)', fontWeight: 700 }}>+{j.pct}%</span>{' '}
              <span style={{ color: 'var(--color-text-muted)' }}>(üblich {f0eur(j.med)})</span>
            </button>
          ))}
        </div>
      </span>
    </div>
  )
}
