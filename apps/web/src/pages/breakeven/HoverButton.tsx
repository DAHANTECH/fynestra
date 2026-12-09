import { useState, type ButtonHTMLAttributes, type CSSProperties } from 'react'

// Kleiner Button mit Hover-Feedback fuer das Break-Even-Modul. Inline-Styles koennen kein :hover -
// daher Hover ueber lokalen State (kein geteiltes CSS, Token-basiert, parallel-build-sicher).
// `hoverStyle` wird im Hover (und nur wenn nicht disabled) ueber `style` gelegt; eine weiche
// Transition macht den Wechsel sichtbar. Sonst ein ganz normaler <button>.
export default function HoverButton({ style, hoverStyle, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & {
  style?: CSSProperties; hoverStyle?: CSSProperties
}) {
  const [hover, setHover] = useState(false)
  const active = hover && !rest.disabled
  return (
    <button
      {...rest}
      onMouseEnter={(e) => { setHover(true); rest.onMouseEnter?.(e) }}
      onMouseLeave={(e) => { setHover(false); rest.onMouseLeave?.(e) }}
      style={{ transition: 'background 0.12s, border-color 0.12s, color 0.12s, box-shadow 0.12s, filter 0.12s', ...style, ...(active ? hoverStyle : null) }}
    >
      {children}
    </button>
  )
}
