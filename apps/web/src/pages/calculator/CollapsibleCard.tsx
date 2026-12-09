import { appStorage } from '@/lib/storage'
import { useState, type ReactNode, type CSSProperties } from 'react'

/**
 * CollapsibleCard (Calculator-Paritaet P5) - wiederverwendbare einklappbare Karten-Sektion.
 * Header (Titel + Caret) ist der Toggle-Button; `headerRight` bleibt unabhaengig davon sichtbar
 * (z.B. der Rechtsform-Schalter, der auch im eingeklappten Zustand bedienbar bleiben muss).
 * Einklapp-Zustand persistent in localStorage (gleiches Pattern wie BilanzBox/rlBilanzCollapsed),
 * bleibt ueber Reloads. Token-basiert, kein Dekor-Slop.
 */

const cardStyle = {
  borderRadius: 'var(--radius-card)',
  border: '1px solid var(--color-border)',
  background: 'var(--color-surface)',
} as const

interface CollapsibleCardProps {
  title: React.ReactNode
  /** localStorage-Schluessel fuer den Einklapp-Zustand (persistent ueber Reloads). */
  storageKey: string
  /** Default eingeklappt (sonst ausgeklappt). */
  defaultCollapsed?: boolean
  /** Optionaler Inhalt rechts im Header, ausserhalb des Toggle-Buttons (bleibt immer bedienbar). */
  headerRight?: ReactNode
  /** Optionaler InfoButton o.ae. direkt neben dem Titel (ausserhalb des Toggle-Buttons). */
  titleAside?: ReactNode
  /** 'card' (Default) = umrandete Karte; 'bare' = nur Header + Body ohne Box (verhindert
   *  Card-in-Card-Slop, wenn der Inhalt selbst aus Karten besteht). */
  variant?: 'card' | 'bare'
  testId?: string
  className?: string
  style?: CSSProperties
  headerClassName?: string
  headerStyle?: CSSProperties
  bodyClassName?: string
  bodyStyle?: CSSProperties
  children: ReactNode
}

export default function CollapsibleCard({
  title,
  storageKey,
  defaultCollapsed = false,
  headerRight,
  titleAside,
  variant = 'card',
  testId,
  className,
  style,
  headerClassName,
  headerStyle,
  bodyClassName,
  bodyStyle,
  children,
}: CollapsibleCardProps) {
  const [collapsed, setCollapsed] = useState(() => {
    try {
      const v = appStorage.getItem(storageKey)
      return v === null ? defaultCollapsed : v === '1'
    } catch { return defaultCollapsed }
  })
  function toggle() {
    setCollapsed((c) => {
      const next = !c
      try { appStorage.setItem(storageKey, next ? '1' : '0') } catch { /* private mode */ }
      return next
    })
  }

  const bare = variant === 'bare'
  const rootClassName = className ?? (bare ? 'flex flex-col gap-3' : 'p-4 flex flex-col gap-4')
  const rootStyle: CSSProperties | undefined = bare ? style : { ...cardStyle, ...style }

  return (
    <div
      className={rootClassName}
      data-testid={testId}
      style={rootStyle}
    >
      <div className={headerClassName ?? 'flex items-center gap-3'} style={headerStyle}>
        <button
          type="button"
          className="flex items-center gap-1.5 cursor-pointer text-left"
          aria-expanded={!collapsed}
          data-testid={testId ? `${testId}-toggle` : undefined}
          onClick={toggle}
          style={{ background: 'none', border: 'none', padding: 0 }}
        >
          <span aria-hidden className="text-[10px]" style={{ color: 'var(--color-text-muted)', opacity: 0.8 }}>{collapsed ? '▶' : '▼'}</span>
          {title}
        </button>
        {titleAside}
        {headerRight && <div className="ml-auto">{headerRight}</div>}
      </div>
      {!collapsed && (
        bodyClassName || bodyStyle
          ? <div className={bodyClassName} style={bodyStyle}>{children}</div>
          : children
      )}
    </div>
  )
}
