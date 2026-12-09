import React from 'react'

// Einheitlicher Range-Slider (Token-basiert, dark-mode ueber Tokens). Nutzt die `.fyn-range`-Klasse
// (globaler Thumb/Track-Stil) + setzt den GEFUELLTEN Fortschritt (Akzent links vom Thumb) via CSS-Var
// `--pct`. Optional ein Wert-Bubble ueber dem Thumb und Min/Max-Labels - genau die Referenz-Staerken,
// ohne ungenutzte Features (kein Dual-Handle/Emoji). Bleibt ein natives <input type="range"> ->
// Tastatur/A11y/Step kommen gratis.

export interface SliderProps
  extends Omit<React.InputHTMLAttributes<HTMLInputElement>, 'type' | 'value' | 'onChange'> {
  min: number
  max: number
  value: number
  onChange: (e: React.ChangeEvent<HTMLInputElement>) => void
  /** Optionaler Wert-Bubble ueber dem Thumb (z.B. "70%" oder "5.000 €"). */
  bubble?: React.ReactNode
  /** Optionale Min/Max-Beschriftung links/rechts unter dem Slider. */
  minLabel?: React.ReactNode
  maxLabel?: React.ReactNode
  /** Style fuer das aeussere Wrapper-Element (der Input selbst ist immer width:100%). */
  wrapperStyle?: React.CSSProperties
}

export function Slider({
  min, max, value, onChange, bubble, minLabel, maxLabel, wrapperStyle, style, className, disabled, ...rest
}: SliderProps) {
  const pct = max > min ? Math.min(100, Math.max(0, ((value - min) / (max - min)) * 100)) : 0
  const input = (
    <input
      type="range" min={min} max={max} value={value} onChange={onChange} disabled={disabled}
      className={`fyn-range fyn-range--fill ${className ?? ''}`}
      style={{ width: '100%', ['--pct' as string]: `${pct}%`, ...style }}
      {...rest}
    />
  )
  // Ohne Bubble/Labels: nackter Input (drop-in fuer bestehende <input type=range>).
  if (bubble == null && minLabel == null && maxLabel == null) return input

  return (
    <div style={{ width: '100%', ...wrapperStyle }}>
      {bubble != null && (
        // Bubble folgt dem Thumb (left = pct). Token-Pille, interaktiver Kontext -> radius erlaubt.
        <div style={{ position: 'relative', height: 22, pointerEvents: 'none' }}>
          <div style={{
            position: 'absolute', left: `${pct}%`, transform: 'translateX(-50%)', bottom: 2,
            padding: '1px 7px', fontSize: 11, fontWeight: 700, lineHeight: 1.5, whiteSpace: 'nowrap',
            background: 'var(--color-primary-500)', color: 'var(--color-cta-fg)', borderRadius: 'var(--radius-sm)',
            pointerEvents: 'none', // reiner Wert-Indikator: kein eigener Cursor, blockiert den Thumb nicht
          }}>
            {bubble}
          </div>
        </div>
      )}
      {input}
      {(minLabel != null || maxLabel != null) && (
        <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 3, fontSize: 11, color: 'var(--color-text-muted)' }}>
          <span>{minLabel}</span><span>{maxLabel}</span>
        </div>
      )}
    </div>
  )
}
