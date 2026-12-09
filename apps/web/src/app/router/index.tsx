import { createBrowserRouter, Navigate, Outlet } from 'react-router-dom'
import { Suspense, createElement } from 'react'
import { AppShell } from '@/app/layout/AppShell'
import { RouteError } from '@/app/router/RouteError'
import { MODULES } from '@/app/modules/registry'
import { ModulFehlerGrenze } from '@/app/modules/ModulFehlerGrenze'
import { ModulWaechter } from '@/app/modules/ModulWaechter'
import { deriveRouteDefs, assertRegistryIntegrity } from '@/app/modules/derive'
import { getCurrentTier } from '@/app/modules/tier'
import { ROUTES } from '@/app/routes'

// Fail-fast bei Registry-Fehlern (doppelte Route, Nav-Modul ohne Icon).
assertRegistryIntegrity(MODULES)

function PageLoader() {
  return (
    <div className="flex items-center justify-center h-32">
      <div className="text-sm" style={{ color: 'var(--color-text-muted)' }}>
        Lädt…
      </div>
    </div>
  )
}

/**
 * Auffangseite für Pfade, die es in dieser Instanz nicht (mehr) gibt.
 *
 * Andere Module verlinken fest auf Routen wie /documents. Ist das Zielmodul
 * abgeschaltet, existiert die Route nicht mehr und der Link liefe ins Leere.
 * Diese Seite sagt stattdessen, was los ist. Die Alternative wäre, jeden
 * modulübergreifenden Link im ganzen Projekt zu prüfen - deutlich mehr
 * Eingriff in fremde Module bei gleichem Nutzen für den Nutzer.
 */
function BereichNichtVerfuegbar() {
  return (
    <div style={{ padding: '32px 0', maxWidth: 640 }}>
      <h2 style={{ fontSize: 18, fontWeight: 600, color: 'var(--color-text-primary)', margin: 0 }}>
        Dieser Bereich ist nicht verfügbar
      </h2>
      <p style={{ color: 'var(--color-text-muted)', fontSize: 14, marginTop: 12, lineHeight: 1.6 }}>
        Die aufgerufene Seite gehört zu einem Modul, das in dieser Instanz abgeschaltet ist
        oder nicht existiert. Unter Einstellungen, Reiter Module, lässt sich prüfen, welche
        Bereiche aktiv sind.
      </p>
    </div>
  )
}

function SuspenseLayout() {
  return (
    <Suspense fallback={<PageLoader />}>
      <Outlet />
    </Suspense>
  )
}

const routeDefs = deriveRouteDefs(MODULES, getCurrentTier())

export const router = createBrowserRouter([
  {
    path: '/',
    element: <AppShell />,
    children: [
      { index: true, element: <Navigate to={ROUTES.dashboard} replace /> },
      {
        element: <SuspenseLayout />,
        // Faengt Render-/Lazy-Import-Fehler der Seiten (z.B. "Failed to fetch dynamically
        // imported module" nach Server-Update) -> freundliche Karte mit "Neu laden" statt
        // der Roh-Fehlerseite. AppShell/Navigation bleiben erhalten.
        errorElement: <RouteError />,
        // Jede Modul-Route bekommt eine eigene Fehlergrenze: bricht ein Modul
        // beim Rendern, bleibt die übrige Anwendung stehen, statt dass der
        // ganze React-Baum abräumt (Stabilitäts-Gate 4).
        children: routeDefs.map(r => ({
          path: r.path,
          element: (
            // key ist hier Pflicht: ohne ihn hält React beim Wechsel auf eine
            // andere Modulroute dieselbe Grenzen-Instanz und damit deren
            // Fehlerzustand. Ein einmal gebrochenes Modul würde dann auch alle
            // später aufgerufenen Module als fehlerhaft anzeigen - das Gegenteil
            // von Isolation.
            <ModulFehlerGrenze key={r.id} modulId={r.id} modulLabel={r.label}>
              <ModulWaechter modulId={r.id} modulLabel={r.label}>
                {createElement(r.component)}
              </ModulWaechter>
            </ModulFehlerGrenze>
          ),
        })).concat([{ path: '*', element: <BereichNichtVerfuegbar /> }]),
      },
    ],
  },
], { basename: import.meta.env.BASE_URL.replace(/\/$/, '') || '/' })
