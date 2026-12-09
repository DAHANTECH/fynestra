import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useModulAktiv } from './useModulZustand'

/**
 * Zeigt den Modul-Inhalt nur, solange das Modul eingeschaltet ist.
 *
 * Die Route bleibt beim Abschalten registriert - sonst müsste der Router neu
 * gebaut werden, wofür bisher ein Neuladen der Seite nötig war. Stattdessen
 * hängt hier ein Wächter davor, der den Laufzeit-Zustand beobachtet. Schaltet
 * jemand das Modul ab, während die Seite offen ist, wechselt die Ansicht
 * sofort auf diesen Hinweis - ohne Sprung, ohne Neuladen.
 */
export function ModulWaechter({
  modulId, modulLabel, children,
}: {
  modulId: string
  modulLabel: string
  children: ReactNode
}) {
  const aktiv = useModulAktiv(modulId)
  if (aktiv) return <>{children}</>

  return (
    <div style={{ padding: '32px 0', maxWidth: 640 }}>
      <h2 style={{ fontSize: 18, fontWeight: 600, color: 'var(--color-text-primary)', margin: 0 }}>
        {modulLabel} ist abgeschaltet
      </h2>
      <p style={{ color: 'var(--color-text-muted)', fontSize: 14, marginTop: 12, lineHeight: 1.6 }}>
        Dieser Bereich wurde für diese Instanz ausgeschaltet. Es gehen dabei keine Daten
        verloren - beim Wiedereinschalten ist alles unverändert da.
      </p>
      <p style={{ marginTop: 16 }}>
        <Link
          to="/settings?tab=module"
          style={{ fontSize: 14, color: 'var(--color-text-primary)', textDecoration: 'underline' }}
        >
          In den Einstellungen wieder einschalten
        </Link>
      </p>
    </div>
  )
}
