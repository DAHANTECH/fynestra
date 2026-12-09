import type { ComponentType, LazyExoticComponent } from 'react'
import type { LucideIcon } from 'lucide-react'

// Lazy-geladene Seiten-Komponente einer Route. ComponentType<any> statt
// <unknown>, weil Seiten eigene (engere) Props-Signaturen haben und unter
// `tsc -b` sonst wegen Props-Kontravarianz nicht zuweisbar sind. Route-
// Komponenten werden ohne Props gerendert (createElement(component)).
export type RouteComponent = LazyExoticComponent<ComponentType<any>>

// Tiers aufsteigend: ein hoeheres Tier schaltet alles frei, was ein
// niedrigeres freischaltet. Reihenfolge in tier.ts (TIER_ORDER).
export type Tier = 'basis' | 'pro'

// Sidebar-Gruppen. null = Modul hat eine Route,
// erscheint aber NICHT im Menue (z.B. bookings als KPI-Drilldown-Ziel).
export type NavSectionId = 'UEBERBLICK' | 'EINNAHMEN_AUSGABEN' | 'STEUER_ABGABE' | 'TOOLS' | 'EINSTELLUNGEN'

// Status eines Moduls oder Tabs: 'ready' = real tragfaehig, 'stub' = ehrlicher
// Platzhalter (Route erreichbar, Datenbasis noch nicht real).
export type ModuleStatus = 'ready' | 'stub'

export interface ModuleManifest {
  id: string                       // stabile id, z.B. 'dashboard'
  label: string                    // Sidebar-Label
  route: string                    // Pfad ohne fuehrenden Slash, z.B. 'dashboard'
  icon: LucideIcon | null          // null bei Modulen ohne Nav-Eintrag
  navSection: NavSectionId | null  // null = nicht im Menue
  requiredTier: Tier
  enabled: boolean                 // false = Modul komplett deaktiviert (nicht erreichbar)
  component: RouteComponent
  status: ModuleStatus
  tabs?: { id: string; status: ModuleStatus }[]  // optionale Sub-Tabs (z.B. documents: bankzuordnung ready, archiv stub)
}

// Aus Sidebar.tsx hierher verschoben, damit deriveNavEntries sie erzeugen kann.
// status erlaubt der Sidebar ein "kommt noch"-Badge bei stub-Modulen.
export interface NavItem    { type: 'item';    path: string; label: string; icon: LucideIcon; status: ModuleStatus }
export interface NavSection { type: 'section'; label: string }
export type NavEntry = NavItem | NavSection
