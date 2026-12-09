import { useState, type ReactNode } from 'react'
import { Eye, EyeOff } from 'lucide-react'

// Edukative Info-Box, standardmaessig AUSGEKLAPPT (Fachregel: Bildungsinhalt sofort sichtbar).
// Augen-Icon: offen = sichtbar, durchgestrichen = aus.
// Anti-slop-konform (design-quality.md): leichter Hintergrund + neutraler 1px-Rahmen + leiser Schatten,
// scharfe Ecken (KEIN border-radius), KEIN farbiger Accent-Rand, kein Gradient. Das ⓘ signalisiert die Info-Box.
// Optional controlled: werden `open` + `onToggle` uebergeben, steuert der Parent den Zustand
// (Master-"Alle auf-/zuklappen" in der Tipps-Sektion = EINE Wahrheit). Ohne die Props bleibt die
// Box eigenstaendig (interner State, byte-treu zum bisherigen Verhalten - default offen).
export function EduBox({ label, children, open: openProp, onToggle }: {
  label: string; children: ReactNode; open?: boolean; onToggle?: () => void
}) {
  const [openLocal, setOpenLocal] = useState(true)
  const controlled = openProp !== undefined
  const open = controlled ? openProp : openLocal
  const toggle = () => { if (controlled) onToggle?.(); else setOpenLocal((o) => !o) }
  return (
    <div
      style={{
        background: 'var(--color-surface-raised)',
        border: '1px solid var(--color-border)',
        borderRadius: 0,
        boxShadow: '0 1px 2px rgba(0,0,0,0.04)',
        padding: '10px 12px',
        marginTop: 10,
      }}
    >
      <button
        type="button"
        onClick={toggle}
        aria-expanded={open}
        aria-label={open ? 'Erklärung ausblenden' : 'Erklärung einblenden'}
        style={{
          display: 'flex', width: '100%', alignItems: 'center', justifyContent: 'space-between',
          gap: 8, background: 'none', border: 0, padding: 0, cursor: 'pointer', textAlign: 'left',
        }}
      >
        <span style={{ fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--color-text-secondary)' }}>
          ⓘ {label}
        </span>
        <span style={{ color: 'var(--color-text-muted)', display: 'inline-flex' }} aria-hidden>
          {open ? <Eye size={15} /> : <EyeOff size={15} />}
        </span>
      </button>
      {open && <div style={{ marginTop: 8 }}>{children}</div>}
    </div>
  )
}
