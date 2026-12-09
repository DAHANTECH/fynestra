import { useEffect, useRef, useState } from 'react'
import { X, PlayCircle, Minimize2, Maximize2 } from 'lucide-react'

// In-App-Player fuer ein SteuerTipps-YouTube-Video. Zwei Modi - der iframe bleibt durchgehend
// GEMOUNTET (Wiedergabe laeuft beim Wechsel weiter, da derselbe DOM-Knoten erhalten bleibt):
//  - Modal (gross, zentriert, mit Abdunkelung): Standard beim Oeffnen.
//  - Minimiert: kleiner schwebender Player unten rechts, frei verschiebbar; die App bleibt nutzbar.
// Anti-slop: gerundete Karte (interaktiv), Token-Farben, kein Gradient.
export function SteuerTippsVideoModal({
  embedUrl, titel, onClose,
}: { embedUrl: string; titel: string; onClose: () => void }) {
  const closeRef = useRef<HTMLButtonElement>(null)
  const cardRef = useRef<HTMLDivElement>(null)
  const [minimized, setMinimized] = useState(false)
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null) // null = Standard-Ecke unten rechts
  const drag = useRef<{ dx: number; dy: number } | null>(null)

  // Mount: vorigen Fokus merken + Schliessen-Button fokussieren; bei Unmount Fokus zurueck.
  useEffect(() => {
    const prevFocus = document.activeElement as HTMLElement | null
    closeRef.current?.focus()
    return () => { prevFocus?.focus?.() }
  }, [])

  // Tastatur: Esc schliesst (beide Modi); Tab-Trap nur im Modal-Modus (im Mini-Modus soll der
  // Nutzer die App bedienen koennen, daher kein Trap und kein aria-modal).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { onClose(); return }
      if (e.key === 'Tab' && !minimized) {
        const root = cardRef.current
        if (!root) return
        const f = root.querySelectorAll<HTMLElement>('button, iframe, a[href], [tabindex]:not([tabindex="-1"])')
        if (f.length === 0) return
        const first = f[0], last = f[f.length - 1]
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus() }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose, minimized])

  // Hintergrund-Scroll nur im Modal-Modus sperren (Mini-Modus laesst die App frei scrollen).
  useEffect(() => {
    if (minimized) return
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prev }
  }, [minimized])

  // Beim Minimieren in der Ecke starten (pos zuruecksetzen); beim Vergroessern wieder zentriert.
  const toggleMin = () => setMinimized((m) => { if (!m) setPos(null); return !m })

  // Drag nur im Mini-Modus, ueber die Kopfzeile (Klicks auf Buttons loesen kein Drag aus).
  const onPointerDown = (e: React.PointerEvent) => {
    if (!minimized || !cardRef.current) return
    if ((e.target as HTMLElement).closest('button')) return
    const rect = cardRef.current.getBoundingClientRect()
    drag.current = { dx: e.clientX - rect.left, dy: e.clientY - rect.top }
    setPos({ left: rect.left, top: rect.top })
    e.currentTarget.setPointerCapture(e.pointerId)
  }
  const onPointerMove = (e: React.PointerEvent) => {
    if (!drag.current || !cardRef.current) return
    const w = cardRef.current.offsetWidth, h = cardRef.current.offsetHeight
    const left = Math.max(8, Math.min(e.clientX - drag.current.dx, window.innerWidth - w - 8))
    const top = Math.max(8, Math.min(e.clientY - drag.current.dy, window.innerHeight - h - 8))
    setPos({ left, top })
  }
  const onPointerUp = (e: React.PointerEvent) => {
    drag.current = null
    try { e.currentTarget.releasePointerCapture(e.pointerId) } catch { /* kein aktiver Capture */ }
  }

  const card: React.CSSProperties = minimized
    ? {
        position: 'fixed', zIndex: 1000, width: 'min(420px, 92vw)',
        ...(pos ? { left: pos.left, top: pos.top } : { right: 16, bottom: 16 }),
        background: 'var(--color-surface)', borderRadius: 'var(--radius-lg, 12px)', overflow: 'hidden',
        border: '1px solid var(--color-border-strong)', boxShadow: '0 16px 48px rgba(0,0,0,0.4)',
      }
    : {
        position: 'fixed', zIndex: 1000, top: '50%', left: '50%', transform: 'translate(-50%, -50%)',
        width: 'min(1100px, 94vw)', maxHeight: '92vh', overflow: 'hidden',
        background: 'var(--color-surface)', borderRadius: 'var(--radius-lg, 12px)', boxShadow: '0 24px 64px rgba(0,0,0,0.45)',
      }

  const header: React.CSSProperties = {
    display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12,
    padding: '10px 14px', borderBottom: '1px solid var(--color-border)',
    cursor: minimized ? 'move' : 'default', touchAction: 'none',
  }
  const iconBtn: React.CSSProperties = {
    display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flex: '0 0 auto',
    width: 30, height: 30, borderRadius: 'var(--radius-sm)', border: 0, cursor: 'pointer',
    background: 'var(--color-surface-raised)', color: 'var(--color-text-muted)',
  }

  return (
    <>
      {!minimized && (
        <div key="overlay" onClick={onClose} aria-hidden style={{ position: 'fixed', inset: 0, zIndex: 999, background: 'var(--color-overlay-scrim)' }} />
      )}
      {/* key=player-card: stabile Identitaet, damit React die Karte (und damit den iframe) beim
          Ein-/Ausblenden des Overlays NICHT neu mountet - sonst bricht die Wiedergabe ab. */}
      <div key="player-card" ref={cardRef} role="dialog" aria-modal={!minimized} aria-label={titel} style={card}>
        <div style={header} onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp}>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8, minWidth: 0, fontSize: 13, fontWeight: 600, color: 'var(--color-text-primary)' }}>
            <PlayCircle size={16} aria-hidden style={{ color: 'var(--color-primary-500)', flex: '0 0 auto' }} />
            <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{titel}</span>
          </span>
          <span style={{ display: 'inline-flex', gap: 6, flex: '0 0 auto' }}>
            <button
              type="button" onClick={toggleMin} style={iconBtn}
              aria-label={minimized ? 'Vergrößern' : 'Minimieren (unten rechts, läuft weiter)'}
              title={minimized ? 'Vergrößern' : 'Minimieren - läuft unten rechts weiter'}
            >
              {minimized ? <Maximize2 size={16} aria-hidden /> : <Minimize2 size={16} aria-hidden />}
            </button>
            <button ref={closeRef} type="button" onClick={onClose} aria-label="Video schließen" title="Schließen (Esc)" style={iconBtn}>
              <X size={18} aria-hidden />
            </button>
          </span>
        </div>
        <div style={{ position: 'relative', width: '100%', paddingTop: '56.25%', background: '#000' }}>
          <iframe
            src={`${embedUrl}?autoplay=1&rel=0`}
            title={titel}
            allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
            allowFullScreen
            style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', border: 0 }}
          />
        </div>
      </div>
    </>
  )
}
