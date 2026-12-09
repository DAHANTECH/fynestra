import React from 'react'

// Sektions-Ueberschrift als gefuellte Akzent-Pille (Fachregel: BEWUSSTE Ausnahme
// von der Anti-Slop-Regel - farbiger Hintergrund + runde Ecken an einer nicht-interaktiven
// Ueberschrift -, damit die Sektionen im Finanzrechner klar als solche erkennbar sind). Token-basiert
// (Marken-Akzent, theme-/dark-mode-fest). `tone` erlaubt spaeter eine eigene Farbe je Sektion.
export function SectionPill({ children, tone, style }: {
  children: React.ReactNode
  /** Hintergrundfarbe der Pille (Default: Marken-Akzent). Textfarbe bleibt CTA-Vordergrund. */
  tone?: string
  style?: React.CSSProperties
}) {
  return (
    <span
      style={{
        display: 'inline-flex', alignItems: 'center',
        padding: '3px 11px', borderRadius: 999,
        background: tone ?? 'var(--color-primary-500)', color: 'var(--color-cta-fg)',
        fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.08em',
        whiteSpace: 'nowrap', ...style,
      }}
    >
      {children}
    </span>
  )
}
