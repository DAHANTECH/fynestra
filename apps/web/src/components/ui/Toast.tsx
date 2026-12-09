// Minimale Toast-Benachrichtigung fuer Aktions-Feedback.
// Erscheint oben rechts, verschwindet nach 3s automatisch.
import { useEffect } from 'react'
import { CheckCircle, AlertCircle } from 'lucide-react'

export interface ToastMsg {
  id: number
  message: string
  type: 'success' | 'error'
}

interface Props {
  toast: ToastMsg | null
  onDismiss: () => void
}

export function Toast({ toast, onDismiss }: Props) {
  useEffect(() => {
    if (!toast) return
    const t = setTimeout(onDismiss, 3000)
    return () => clearTimeout(t)
  }, [toast, onDismiss])

  if (!toast) return null

  return (
    <div
      role="status"
      aria-live="polite"
      style={{
        position: 'fixed', top: 16, right: 16, zIndex: 999,
        display: 'flex', alignItems: 'center', gap: 8,
        background: toast.type === 'success' ? 'var(--status-active-bg)' : 'var(--status-cancelled-bg)',
        color: toast.type === 'success' ? 'var(--status-active-fg)' : 'var(--status-cancelled-fg)',
        border: `1px solid ${toast.type === 'success' ? 'var(--status-active-fg)' : 'var(--status-cancelled-fg)'}20`,
        borderRadius: 'var(--radius-md)', padding: '10px 14px', fontSize: 13, fontWeight: 500,
        boxShadow: 'var(--shadow-card)',
        animation: 'fadeInDown 0.15s ease',
      }}
      onClick={onDismiss}
    >
      {toast.type === 'success'
        ? <CheckCircle size={15} />
        : <AlertCircle size={15} />}
      {toast.message}
      <style>{`@keyframes fadeInDown { from { opacity:0; transform:translateY(-8px) } to { opacity:1; transform:none } }`}</style>
    </div>
  )
}

// Hilfsfunktion: neuen Toast erstellen
export function mkToast(message: string, type: ToastMsg['type'] = 'success'): ToastMsg {
  return { id: Date.now(), message, type }
}
