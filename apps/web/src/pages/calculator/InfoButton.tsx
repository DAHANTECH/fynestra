import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { POPUP_DATA, type PopupKey } from './popupData'

/**
 * InfoButton - das native Erklaer-Popup-System des Finanzrechners (Calculator-Paritaet P3).
 * Ein wiederverwendbares ⓘ neben einem Label; beim Klick oeffnet sich das zugehoerige
 * Erklaer-Fenster aus POPUP_DATA. Reiner Content (keine Tax-Math).
 *
 * Verhalten byte-treu zum Monolith (rlShowInfoPopup):
 *  - Toggle: erneuter Klick auf denselben Anker schliesst das Popup.
 *  - Positionierung: position:absolute in DOKUMENT-Koordinaten (scrollt mit dem Inhalt mit),
 *    Viewport-Clamp (Breite 360, 16px Rand rechts / 8px links; nach unten 8px Versatz, sonst
 *    ueber den Anker geklappt). Per Portal an document.body, damit kein overflow-Clipping greift.
 *  - Schliessen bei Aussenklick und ESC.
 *
 * Inhalt ist statischer, vertrauenswuerdiger HTML-Content (kein User-Input) -> dangerouslySetInnerHTML;
 * `.fyn-popup-body` (globals.css) stylt strong/.ph/Links token-basiert. Die ggf. enthaltenen
 * "Mehr erfahren"-Links (data-lex) feuern ein entkoppeltes `fyn-open-lexikon`-Event.
 */

const POPUP_W = 360

interface Pos {
  left: number
  top: number
}

function computePos(btn: HTMLElement): Pos {
  const rect = btn.getBoundingClientRect()
  const scrollY = window.scrollY || window.pageYOffset || 0
  const scrollX = window.scrollX || window.pageXOffset || 0
  // Links: zuerst im Viewport klemmen, dann in Dokument-Koordinaten umrechnen.
  let left = rect.left
  if (left + POPUP_W > window.innerWidth - 16) left = window.innerWidth - POPUP_W - 16
  if (left < 8) left = 8
  left += scrollX
  // Oben: unter den Anker; wenn unten kein Platz, ueber den Anker klappen.
  let top = rect.bottom + 8
  if (rect.bottom + 320 > window.innerHeight) top = Math.max(8, rect.top - 328)
  top += scrollY
  return { left, top }
}

export interface InfoButtonProps {
  popupKey: PopupKey
  /** Optionaler Tooltip am Button (title); fallback auf den Popup-Titel. */
  label?: string
  className?: string
  /** Inline-Style-Overrides fuer den Button (z.B. Groesse im jeweiligen Kontext). */
  style?: React.CSSProperties
}

export default function InfoButton({ popupKey, label, className, style }: InfoButtonProps) {
  const entry = POPUP_DATA[popupKey]
  const btnRef = useRef<HTMLButtonElement>(null)
  const popRef = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [pos, setPos] = useState<Pos>({ left: 0, top: 0 })

  const close = useCallback(() => setOpen(false), [])

  // Position berechnen, sobald geoeffnet wird (vor dem Paint, kein Flackern).
  useLayoutEffect(() => {
    if (open && btnRef.current) setPos(computePos(btnRef.current))
  }, [open])

  // Aussenklick + ESC schliessen (nur waehrend offen).
  useEffect(() => {
    if (!open) return
    function onDocClick(e: MouseEvent) {
      const t = e.target as Node
      if (popRef.current?.contains(t)) return
      if (btnRef.current?.contains(t)) return
      setOpen(false)
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') setOpen(false)
    }
    // mousedown statt click: schliesst auch bevor ein darunterliegender Klick wirkt.
    document.addEventListener('mousedown', onDocClick)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDocClick)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  // "Mehr erfahren"-Links (data-lex): Popup schliessen + entkoppeltes Event ans Lexikon feuern.
  function onBodyClick(e: React.MouseEvent<HTMLDivElement>) {
    const a = (e.target as HTMLElement).closest('a[data-lex]') as HTMLElement | null
    if (!a) return
    e.preventDefault()
    const id = a.getAttribute('data-lex')
    setOpen(false)
    if (id) window.dispatchEvent(new CustomEvent('fyn-open-lexikon', { detail: id }))
  }

  if (!entry) return null

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        className={`fyn-info-btn${className ? ` ${className}` : ''}`}
        aria-label={label ?? entry.title}
        aria-expanded={open}
        title={label ?? entry.title}
        onClick={(e) => {
          e.stopPropagation()
          setOpen((v) => !v)
        }}
        style={label ? {
          background: 'var(--color-surface)',
          border: '1px solid var(--color-border)',
          borderRadius: 6,
          padding: '3px 8px',
          lineHeight: 1,
          fontSize: 10,
          cursor: 'pointer',
          color: 'var(--color-primary-600)',
          verticalAlign: 'middle',
          flexShrink: 0,
          whiteSpace: 'nowrap' as const,
          ...style,
        } : {
          background: 'none',
          border: 'none',
          padding: '0 3px',
          lineHeight: 1,
          fontSize: 13,
          cursor: 'pointer',
          color: 'var(--color-primary-600)',
          opacity: 0.65,
          verticalAlign: 'middle',
          flexShrink: 0,
          ...style,
        }}
      >
        {/* Wenn label übergeben: sichtbarer Button-Text (z.B. "ⓘ Was ist USt?"); sonst nur ⓘ-Icon */}
        {label ? label : <span aria-hidden>&#9432;</span>}
      </button>

      {open &&
        createPortal(
          <div
            ref={popRef}
            data-testid={`info-popup-${popupKey}`}
            role="dialog"
            aria-label={entry.title}
            style={{
              position: 'absolute',
              left: pos.left,
              top: pos.top,
              zIndex: 9999,
              width: POPUP_W,
              maxWidth: 'calc(100vw - 32px)',
              padding: '16px 18px 14px',
              borderRadius: 8,
              border: '1px solid var(--color-border)',
              background: 'var(--color-surface)',
              boxShadow: '0 8px 32px rgba(0,0,0,.28)',
            }}
          >
            <div className="flex items-center justify-between gap-2 mb-2.5">
              <span
                style={{
                  fontSize: 9,
                  fontWeight: 700,
                  textTransform: 'uppercase',
                  letterSpacing: '.5px',
                  color: 'var(--color-primary-600)',
                }}
              >
                {entry.title}
              </span>
              <button
                type="button"
                aria-label="Schliessen"
                onClick={close}
                style={{
                  background: 'none',
                  border: 'none',
                  cursor: 'pointer',
                  fontSize: 16,
                  lineHeight: 1,
                  padding: 0,
                  marginLeft: 8,
                  color: 'var(--color-text-muted)',
                  opacity: 0.6,
                }}
              >
                &times;
              </button>
            </div>
            <div
              className="fyn-popup-body"
              onClick={onBodyClick}
              dangerouslySetInnerHTML={{ __html: entry.html }}
            />
          </div>,
          document.body,
        )}
    </>
  )
}
