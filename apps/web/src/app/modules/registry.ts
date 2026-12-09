import { Car } from 'lucide-react'
import { lazy } from 'react'
import {
  LayoutDashboard, BarChart3, Building2, Users, Folder,
  Calendar, Package, Receipt, Calculator, Settings, FileText, FilePlus2, FileSpreadsheet, Scale,
  ListChecks, Upload,
} from 'lucide-react'
import type { ModuleManifest } from './types'

// Einzige Wahrheit fuer Module. Dashboard zeigt das Finanz-Cockpit; finanz-cockpit,
// invoice-create, receipts, classification und bookings bleiben route-only Drilldown-Ziele.
// Reihenfolge bestimmt die Nav-Reihenfolge innerhalb einer Sektion.
//
// requiredTier durchgaengig 'basis' (keine Tier-Regression). Alle enabled.
export const MODULES: ModuleManifest[] = [
  // ÜBERBLICK
  { id: 'dashboard',    label: 'Finanz-Cockpit',        route: 'dashboard',    icon: LayoutDashboard, navSection: 'UEBERBLICK',         requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/finanz-cockpit')) },
  { id: 'finanz-cockpit', label: 'Finanz-Cockpit',      route: 'finanz-cockpit', icon: null,          navSection: null,                 requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/finanz-cockpit')) },
  { id: 'reports',      label: 'Auswertungen',          route: 'reports',      icon: BarChart3,       navSection: 'UEBERBLICK',         requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/reports')) },
  // EINNAHMEN & AUSGABEN
  { id: 'expenses',     label: 'Ausgaben',              route: 'expenses',     icon: Building2,       navSection: 'EINNAHMEN_AUSGABEN', requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/expenses')) },
  { id: 'fahrten', label: 'Fahrten & Tankbelege', route: 'fahrten', icon: Car, navSection: 'EINNAHMEN_AUSGABEN', requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/fahrten')) },
  { id: 'revenue',      label: 'Kunden & Rechnungen',   route: 'revenue',      icon: Users,           navSection: 'EINNAHMEN_AUSGABEN', requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/revenue')) },
  { id: 'invoice-create', label: 'Rechnung erstellen',  route: 'rechnung-erstellen', icon: FilePlus2,  navSection: null,                 requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/invoice-create')) },
  { id: 'documents',    label: 'Belege',                route: 'documents',    icon: Folder,          navSection: 'EINNAHMEN_AUSGABEN', requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/documents')), tabs: [{ id: 'bankzuordnung', status: 'ready' }, { id: 'belegerfassung', status: 'ready' }, { id: 'datev-zuordnung', status: 'stub' }, { id: 'klaerung', status: 'ready' }, { id: 'export', status: 'ready' }] },
  { id: 'belegpruefung', label: 'Belegprüfung',         route: 'belegpruefung', icon: Receipt,        navSection: 'EINNAHMEN_AUSGABEN', requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/belegpruefung')) },
  // Umbenannt am 2026-08-13: erfasst Belege und verknüpft sie mit Buchungen,
  // prüft aber nichts. Der frühere Titel kollidierte mit dem Modul darüber.
  { id: 'receipts',     label: 'Belegerfassung',        route: 'receipts',     icon: null,            navSection: null,                 requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/receipts')) },
  { id: 'classification', label: 'Belegklärung',        route: 'klaerung',     icon: null,            navSection: null,                 requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/classification')) },
  // STEUER & ABGABE
  { id: 'tax-calendar', label: 'Steuerkalender',        route: 'tax-calendar', icon: Calendar,        navSection: 'STEUER_ABGABE',      requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/tax-calendar')) },
  { id: 'jahresendrechner', label: 'Jahresendrechner', route: 'jahresendrechner', icon: Calculator, navSection: 'STEUER_ABGABE', requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/jahresendrechner')) },
  { id: 'uva',          label: 'USt-Voranmeldung',      route: 'umsatzsteuer-voranmeldung', icon: FileSpreadsheet, navSection: 'STEUER_ABGABE', requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/uva')) },
  { id: 'euer',         label: 'EÜR',                   route: 'euer',         icon: FileText,        navSection: 'STEUER_ABGABE',      requiredTier: 'basis', enabled: true, status: 'stub',  component: lazy(() => import('@/pages/euer')) },
  { id: 'bwa',          label: 'Betriebswirtschaftliche Auswertung', route: 'bwa', icon: BarChart3,   navSection: 'STEUER_ABGABE',      requiredTier: 'basis', enabled: true, status: 'stub',  component: lazy(() => import('@/pages/bwa')) },
  { id: 'steuerpaket',  label: 'Steuerpaket',           route: 'steuerpaket',  icon: Package,        navSection: 'STEUER_ABGABE',      requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/steuerpaket')) },
  { id: 'tax',          label: 'Abgeben & Abschluss',   route: 'tax',          icon: Receipt,         navSection: 'STEUER_ABGABE',      requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/tax')) },
  { id: 'einnahmen-klaerung', label: 'Einnahmen-Klärung', route: 'einnahmen-klaerung', icon: ListChecks, navSection: 'STEUER_ABGABE',      requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/einnahmen-klaerung')) },
  // TOOLS
  { id: 'import',       label: 'Daten importieren',     route: 'import',       icon: Upload,          navSection: 'TOOLS',              requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/import')) },
  { id: 'quick-access', label: 'Schnellzugriff',         route: 'quick-access', icon: Package,         navSection: 'TOOLS',              requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/quick-access')) },
  { id: 'calculator',   label: 'Finanzrechner',         route: 'calculator',   icon: Calculator,      navSection: 'TOOLS',              requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/calculator')) },
  { id: 'breakeven',    label: 'Fixkosten & Break-Even', route: 'breakeven',   icon: Scale,           navSection: 'TOOLS',              requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/breakeven')) },
  // EINSTELLUNGEN
  { id: 'settings',     label: 'Einstellungen',         route: 'settings',     icon: Settings,        navSection: 'EINSTELLUNGEN',      requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/settings')) },
  // Route ohne Nav-Eintrag (KPI-Drilldown-Ziel)
  { id: 'bookings',     label: 'Bankbewegungen',        route: 'bookings',     icon: null,            navSection: null,                 requiredTier: 'basis', enabled: true, status: 'ready', component: lazy(() => import('@/pages/bookings')) },
]
