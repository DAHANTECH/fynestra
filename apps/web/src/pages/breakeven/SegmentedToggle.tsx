import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'

// Wiederverwendbarer Segmented-Control / Schieber: macht "hier waehlt man zwischen Optionen"
// sofort sichtbar (gleitender Indikator statt zwei gleichdrein wirkender Buttons).
// Anti-slop-konform: border-radius ist erlaubt (interaktives Element), keine Gradients,
// Farben nur via Tokens. Aktives Feld = Primary-Fill, das beim Wechsel an die richtige
// Position gleitet (Breiten werden gemessen -> funktioniert mit unterschiedlich langen Labels).
export interface SegOption<T extends string> {
  value: T
  label: ReactNode
  title?: string
}

export function SegmentedToggle<T extends string>({
  value, onChange, options, ariaLabel, size = 'md', disabled = false,
}: {
  value: T
  onChange: (v: T) => void
  options: SegOption<T>[]
  ariaLabel: string
  size?: 'sm' | 'md'
  disabled?: boolean
}) {
  const rootRef = useRef<HTMLDivElement>(null)
  const [ind, setInd] = useState<{ left: number; width: number } | null>(null)
  const activeIdx = Math.max(0, options.findIndex((o) => o.value === value))
  // Signatur aus Anzahl + Labels: re-misst, wenn sich ein dynamisches Label aendert (z.B. "Effektiv" -> "23 %").
  const sig = options.map((o) => (typeof o.label === 'string' ? o.label : '·')).join('|')

  useLayoutEffect(() => {
    const root = rootRef.current
    if (!root) return
    const measure = () => {
      const btns = root.querySelectorAll<HTMLElement>('[data-seg]')
      const btn = btns[activeIdx]
      // offsetWidth 0 = Element (noch) unsichtbar, z.B. unter einem display:none-Parent. Dann Indikator
      // ausblenden (kein 0-Breiten-Balken) - der ResizeObserver re-misst, sobald es sichtbar wird.
      setInd(btn && btn.offsetWidth > 0 ? { left: btn.offsetLeft, width: btn.offsetWidth } : null)
    }
    measure()
    // ResizeObserver faengt den Uebergang display:none -> sichtbar (Breite 0 -> N) UND jeden Reflow ab,
    // sodass der Indikator korrekt sitzt, auch wenn der Toggle versteckt gemountet wurde (sonst bliebe er
    // bis zum naechsten window-resize fehlausgerichtet). window-resize bleibt als Ergaenzung.
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null
    ro?.observe(root)
    window.addEventListener('resize', measure)
    return () => { ro?.disconnect(); window.removeEventListener('resize', measure) }
  }, [activeIdx, sig])

  // Pfeiltasten-Navigation (radiogroup-Semantik): links/oben = vorher, rechts/unten = naechstes (zyklisch).
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (disabled || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key) || options.length === 0) return
    e.preventDefault()
    const dir = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : -1
    const next = (activeIdx + dir + options.length) % options.length
    onChange(options[next].value)
    rootRef.current?.querySelectorAll<HTMLElement>('[data-seg]')[next]?.focus()
  }

  const pad = size === 'sm' ? '4px 11px' : '6px 14px'
  const font = size === 'sm' ? 11.5 : 12.5

  return (
    <div
      ref={rootRef}
      role="radiogroup"
      aria-label={ariaLabel}
      onKeyDown={onKeyDown}
      style={{
        position: 'relative', display: 'inline-flex', alignItems: 'stretch',
        // Weisser Track + klare Umrandung (wie die Planjahr-Buttons): inaktives Feld steht auf Weiss,
        // Text gut lesbar, der gleitende Primary-Indikator macht das Schieben sichtbar (kein Grau-auf-Grau).
        background: 'var(--color-surface)', border: '1px solid var(--color-border-strong)',
        borderRadius: 'var(--radius-md)', padding: 2, opacity: disabled ? 0.5 : 1,
      }}
    >
      {/* Gleitender Indikator (Primary-Fill) - liegt unter dem aktiven Label und faehrt animiert hin. */}
      {ind && (
        <span
          aria-hidden
          style={{
            position: 'absolute', top: 2, bottom: 2, left: ind.left, width: ind.width,
            background: 'var(--color-primary-500)', borderRadius: 'calc(var(--radius-md) - 2px)',
            transition: 'left .2s ease, width .2s ease', zIndex: 0,
          }}
        />
      )}
      {options.map((o) => {
        const active = o.value === value
        return (
          <button
            key={o.value}
            type="button"
            data-seg
            role="radio"
            aria-checked={active}
            tabIndex={active ? 0 : -1}
            title={o.title}
            disabled={disabled}
            onClick={() => onChange(o.value)}
            style={{
              position: 'relative', zIndex: 1, border: 0, background: 'none', cursor: disabled ? 'not-allowed' : 'pointer',
              padding: pad, fontSize: font, fontWeight: active ? 600 : 500, whiteSpace: 'nowrap',
              color: active ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)',
              transition: 'color .2s ease',
            }}
          >
            {o.label}
          </button>
        )
      })}
    </div>
  )
}
