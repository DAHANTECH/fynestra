import { useState, createContext, useContext } from 'react'
import { Outlet } from 'react-router-dom'
import { Sidebar } from './Sidebar'
import { Topbar } from './Topbar'
import { DemoBanner } from './DemoBanner'
import { isDemo } from '@/lib/api/client'
import { useAppStore } from '@/app/store/appStore'
import { setzeTarifjahr } from '@/lib/tax/estimate2026'

// Ermöglicht Child-Seiten (z.B. Finanzrechner) die Sidebar zu steuern
export const SidebarContext = createContext<{ setCollapsed: (v: boolean) => void }>({
  setCollapsed: () => {},
})

export function useSidebarControl() {
  return useContext(SidebarContext)
}

export function AppShell() {
  const [collapsed, setCollapsed] = useState(false)
  // Rechner rechnen mit dem Tarif des gewählten Jahres; vor dem Rendern der Seiten setzen.
  setzeTarifjahr(useAppStore(s => s.selectedYear))

  return (
    <SidebarContext.Provider value={{ setCollapsed }}>
      {isDemo && <DemoBanner />}
      {/* Monolith-Layout: flex ohne overflow-hidden - Main bekommt flex:1 min-w-0 */}
      <div className="flex min-h-screen bg-[var(--color-surface-raised)]">
        <Sidebar collapsed={collapsed} onToggle={() => setCollapsed(c => !c)} />
        <div className="flex flex-1 flex-col min-w-0">
          <Topbar />
          <main className="flex-1 overflow-auto p-6">
            <Outlet />
          </main>
        </div>
      </div>
    </SidebarContext.Provider>
  )
}
