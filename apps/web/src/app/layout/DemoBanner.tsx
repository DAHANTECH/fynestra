import { useEffect, useState } from 'react'
import { ApiError, DEMO_MESSAGE } from '@/lib/api/client'

export function DemoBanner() {
  const [blocked, setBlocked] = useState(false)
  useEffect(() => {
    const show = () => setBlocked(true)
    // Einige bestehende Klickhandler erwarten keine abgewiesene Mutation.
    // Nur unsere Demo-Sperre behandeln, andere Fehler bleiben sichtbar.
    const rejected = (event: PromiseRejectionEvent) => {
      if (event.reason instanceof ApiError && event.reason.message === DEMO_MESSAGE) {
        event.preventDefault()
        show()
      }
    }
    window.addEventListener('fynestra-demo-blocked', show)
    window.addEventListener('unhandledrejection', rejected)
    return () => {
      window.removeEventListener('fynestra-demo-blocked', show)
      window.removeEventListener('unhandledrejection', rejected)
    }
  }, [])
  return (
    <aside className="sticky top-0 z-[60] border-b border-gray-300 bg-white px-4 py-2 text-center text-sm text-gray-900">
      Demo mit erfundenen Daten, Änderungen werden nicht gespeichert, AGPL-3.0,{' '}
      <a className="underline" href="https://github.com/DAHANTECH/fynestra" target="_blank" rel="noopener noreferrer">Quellcode auf GitHub</a>
      {blocked && <p role="status">{DEMO_MESSAGE}</p>}
    </aside>
  )
}
