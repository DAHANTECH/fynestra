import { useState, useRef, useEffect, useCallback } from 'react'
import { createPortal } from 'react-dom'
import { ChevronDown } from 'lucide-react'
import type { Freq, FreqOverride } from '@/lib/breakeven/freq'
import RhythmusBadge from './RhythmusBadge'

// Rhythmus-Steuerung als EIN homogenes Element (ersetzt Badge + nacktes natives <select>): der farbige
// Badge IST der Knopf, ein Klick oeffnet ein cleanes Menue (Auto/Monatlich/Jaehrlich/Einmalig + Verlauf),
// wie das Export-Dropdown. Override (freq_override) hat Vorrang vor der Ableitung; 'Auto' = aus den Daten.
//
// Das Menue wird per PORTAL mit position:fixed gerendert: die Zeile liegt in der scrollbaren Tabellen-Box
// (overflowY:auto), ein normal absolut positioniertes Popover wuerde dort am Rand abgeschnitten. Es oeffnet
// nach Platz nach unten oder oben und schliesst bei Scroll/Resize/Aussen-Klick/Escape.

const OPTIONS: Array<{ value: FreqOverride; label: string; hint: string }> = [
  { value: '', label: 'Auto', hint: 'aus Daten' },
  { value: 'mon', label: 'Monatlich', hint: 'M' },
  { value: 'jahr', label: 'Jährlich', hint: 'J' },
  { value: 'once', label: 'Einmalig', hint: '1×' },
]

const MENU_H = 196 // grobe Menue-Hoehe fuer die Oben/Unten-Entscheidung
const MENU_W = 176

export default function RhythmusMenu({
  freq, value, onChange, onShowHistory, expanded = false, disabled = false, itemName,
}: {
  freq: Freq
  value: FreqOverride
  onChange: (v: FreqOverride) => void
  onShowHistory: () => void
  /** Ist der Monatsverlauf (Sparkline) gerade offen? Steuert den Toggle-Text im Menue. */
  expanded?: boolean
  disabled?: boolean
  itemName: string
}) {
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null)
  const btnRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const open = pos !== null

  const place = useCallback(() => {
    const el = btnRef.current
    if (!el) return
    const r = el.getBoundingClientRect()
    const below = window.innerHeight - r.bottom
    const top = below >= MENU_H + 8 ? r.bottom + 3 : Math.max(8, r.top - MENU_H - 3)
    // beidseitig klemmen: nicht rechts UND nicht links aus dem Viewport (bei horizontal gescrollter Tabelle).
    const left = Math.max(8, Math.min(r.left, window.innerWidth - MENU_W - 8))
    setPos({ left, top })
  }, [])

  useEffect(() => {
    if (!open) return
    const onDoc = (e: MouseEvent) => {
      const t = e.target as Node
      if (!btnRef.current?.contains(t) && !menuRef.current?.contains(t)) setPos(null)
    }
    const onScroll = () => setPos(null)
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setPos(null) }
    document.addEventListener('mousedown', onDoc)
    // capture=true: faengt auch das Scrollen der Tabellen-Box (nicht nur window).
    window.addEventListener('scroll', onScroll, true)
    window.addEventListener('resize', onScroll)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      window.removeEventListener('scroll', onScroll, true)
      window.removeEventListener('resize', onScroll)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const itemStyle: React.CSSProperties = {
    display: 'flex', width: '100%', justifyContent: 'space-between', alignItems: 'center', gap: 10,
    textAlign: 'left', border: 0, background: 'none', cursor: 'pointer', padding: '7px 9px',
    fontSize: 12.5, borderRadius: 'var(--radius-sm)', color: 'var(--color-text-primary)',
  }
  const hover = (on: boolean) => (e: React.MouseEvent<HTMLButtonElement>) => {
    e.currentTarget.style.background = on ? 'var(--color-surface-raised)' : 'none'
  }

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        disabled={disabled}
        onClick={() => (open ? setPos(null) : place())}
        aria-haspopup="menu"
        aria-expanded={open}
        title={`Rhythmus festlegen / Monatsverlauf - ${itemName}`}
        aria-label={`Rhythmus für ${itemName}`}
        style={{
          display: 'inline-flex', alignItems: 'center', gap: 3, cursor: disabled ? 'default' : 'pointer',
          border: '1px solid var(--color-border)', borderRadius: 'var(--radius-sm)',
          background: 'var(--color-surface)', padding: '2px 5px',
        }}
      >
        <RhythmusBadge freq={freq} />
        <ChevronDown size={11} aria-hidden style={{ color: 'var(--color-text-muted)' }} />
      </button>
      {open && pos && createPortal(
        <div
          ref={menuRef}
          role="menu"
          style={{
            position: 'fixed', zIndex: 1000, left: pos.left, top: pos.top, width: MENU_W,
            background: 'var(--color-surface)', border: '1px solid var(--color-border)',
            borderRadius: 'var(--radius-md)', boxShadow: 'var(--shadow-card)', padding: 4,
          }}
        >
          {OPTIONS.map((o) => {
            const active = o.value === value
            return (
              <button
                key={o.value || 'auto'}
                type="button"
                role="menuitemradio"
                aria-checked={active}
                onClick={() => { onChange(o.value); setPos(null) }}
                onMouseEnter={hover(true)}
                onMouseLeave={hover(false)}
                style={{ ...itemStyle, color: active ? 'var(--color-accent-text)' : 'var(--color-text-primary)', fontWeight: active ? 600 : 400 }}
              >
                <span>{o.label}</span>
                <span style={{ fontSize: 10, color: 'var(--color-text-muted)', fontFamily: 'var(--font-mono, monospace)' }}>{o.hint}</span>
              </button>
            )
          })}
          <div style={{ height: 1, background: 'var(--color-border)', margin: '4px 0' }} />
          <button
            type="button"
            role="menuitem"
            onClick={() => { onShowHistory(); setPos(null) }}
            onMouseEnter={hover(true)}
            onMouseLeave={hover(false)}
            style={itemStyle}
          >
            <span>{expanded ? 'Monatsverlauf ausblenden' : 'Monatsverlauf anzeigen'}</span>
            <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>{expanded ? '↘' : '↗'}</span>
          </button>
        </div>,
        document.body,
      )}
    </>
  )
}
