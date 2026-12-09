import type { ReactNode } from 'react'

interface PageContainerProps {
  title: string
  description?: string
  actions?: ReactNode
  children?: ReactNode
  /** true = kein max-w-[1200px] - für Arbeitsansichten, die die volle
   * verfügbare Breite brauchen (z.B. Belegprüfung: PDF-Splitansicht + Liste,
   * Fachregel "wächst mit der Browsergröße mit"). Ein `max-w-none`
   * am Kind-Element allein reicht dafür nicht - es bleibt vom breitenbegrenzten
   * Elternelement hier eingeschnürt. */
  fullBleed?: boolean
}

export function PageContainer({ actions, children, fullBleed }: PageContainerProps) {
  return (
    <div className={`flex flex-col gap-6 ${fullBleed ? '' : 'max-w-[1200px]'}`}>
      {actions && (
        <div className="flex items-center justify-end gap-2 shrink-0">
          {actions}
        </div>
      )}

      {/* Page Content (entfaellt bei Header-only Seiten, z.B. full-bleed iframe) */}
      {children && <div>{children}</div>}
    </div>
  )
}
