import { describe, it, expect } from 'vitest'
import { lazy } from 'react'
import type { ModuleManifest, NavSectionId } from './types'
import {
  deriveNavEntries, deriveRouteDefs, assertRegistryIntegrity,
  isModuleReachable, SECTION_LABEL, SECTION_ORDER,
} from './derive'
import { MODULES } from './registry'

const Dummy = lazy(() => Promise.resolve({ default: () => null }))

function mod(over: Partial<ModuleManifest>): ModuleManifest {
  return {
    id: 'x', label: 'X', route: 'x', icon: null, navSection: 'STEUER_ABGABE',
    requiredTier: 'basis', enabled: true, status: 'ready', component: Dummy, ...over,
  }
}

describe('isModuleReachable (Option b)', () => {
  it('erreichbar bei passendem Tier UND enabled', () => {
    expect(isModuleReachable(mod({ requiredTier: 'basis', enabled: true }), 'basis')).toBe(true)
  })
  it('Status filtert NICHT - stub bleibt erreichbar', () => {
    expect(isModuleReachable(mod({ status: 'stub', enabled: true }), 'basis')).toBe(true)
  })
  it('nicht erreichbar wenn deaktiviert', () => {
    expect(isModuleReachable(mod({ enabled: false }), 'basis')).toBe(false)
  })
  it('nicht erreichbar wenn Tier zu niedrig', () => {
    expect(isModuleReachable(mod({ requiredTier: 'pro', enabled: true }), 'basis')).toBe(false)
  })
})

describe('deriveRouteDefs', () => {
  it('gibt alle erreichbaren Routen zurueck, inkl. Module ohne Nav', () => {
    const reg = [mod({ id: 'a', route: 'a', navSection: 'STEUER_ABGABE' }),
                 mod({ id: 'b', route: 'b', navSection: null })]
    const routes = deriveRouteDefs(reg, 'basis')
    expect(routes.map(r => r.path).sort()).toEqual(['a', 'b'])
  })
  it('stub-Routen bleiben erreichbar (Option b)', () => {
    const reg = [mod({ id: 'a', route: 'a', status: 'stub' })]
    expect(deriveRouteDefs(reg, 'basis').map(r => r.path)).toEqual(['a'])
  })
  it('filtert deaktivierte Module raus', () => {
    const reg = [mod({ id: 'a', route: 'a', enabled: true }),
                 mod({ id: 'b', route: 'b', enabled: false })]
    expect(deriveRouteDefs(reg, 'basis').map(r => r.path)).toEqual(['a'])
  })
  it('filtert Module ueber dem aktuellen Tier raus', () => {
    const reg = [mod({ id: 'a', route: 'a', requiredTier: 'basis' }),
                 mod({ id: 'b', route: 'b', requiredTier: 'pro' })]
    expect(deriveRouteDefs(reg, 'basis').map(r => r.path)).toEqual(['a'])
    expect(deriveRouteDefs(reg, 'pro').map(r => r.path).sort()).toEqual(['a', 'b'])
  })
})

describe('deriveNavEntries', () => {
  it('gruppiert nach Sektion mit Headern, ueberspringt navSection=null', () => {
    const reg = [
      mod({ id: 'd', label: 'Dash', route: 'dashboard', navSection: 'UEBERBLICK' }),
      mod({ id: 'm', label: 'Match', route: 'documents', navSection: 'EINNAHMEN_AUSGABEN' }),
      mod({ id: 'bk', label: 'Bank', route: 'bookings', navSection: null }),
    ]
    const nav = deriveNavEntries(reg, 'basis')
    // bookings (navSection null) darf nicht erscheinen
    expect(JSON.stringify(nav)).not.toContain('Bank')
    expect(nav.map(e => e.type)).toEqual(['section', 'item', 'section', 'item'])
    expect(nav.map(e => e.label)).toEqual(['ÜBERBLICK', 'Dash', 'EINNAHMEN & AUSGABEN', 'Match'])
    const items = nav.filter(e => e.type === 'item')
    expect(items.map(i => (i as { path: string }).path)).toEqual(['/dashboard', '/documents'])
  })
  it('Badge-Variante: stub-Module erscheinen in der Nav und tragen status mit', () => {
    const reg = [mod({ id: 's', label: 'Stub', route: 's', navSection: 'UEBERBLICK', status: 'stub' })]
    const items = deriveNavEntries(reg, 'basis').filter(e => e.type === 'item')
    expect(items).toHaveLength(1)
    expect((items[0] as { status: string }).status).toBe('stub')
  })
  it('deaktivierte Module erscheinen nicht in der Nav', () => {
    const reg = [mod({ id: 'a', label: 'A', route: 'a', navSection: 'UEBERBLICK', enabled: false })]
    expect(deriveNavEntries(reg, 'basis')).toEqual([])
  })
  it('filtert Module ueber dem Tier raus', () => {
    const reg = [mod({ id: 'a', label: 'A', route: 'a', navSection: 'UEBERBLICK', requiredTier: 'pro' })]
    expect(deriveNavEntries(reg, 'basis')).toEqual([])
  })
})

// PRD 7.5 Z.602: eine Sektions-Umgruppierung darf NUR navSection/SECTION_*
// beruehren. Diese Invariante fixiert, dass SECTION_ORDER exakt die
// NavSectionId-Union abdeckt und deriveNavEntries in SECTION_ORDER-Reihenfolge
// ausgibt - bricht, sobald jemand eine Sektion ergaenzt ohne SECTION_ORDER zu pflegen.
describe('navSection-Invariante', () => {
  it('SECTION_ORDER deckt exakt die NavSectionId-Union (SECTION_LABEL-Keys) ab', () => {
    const labelKeys = Object.keys(SECTION_LABEL).sort()
    const orderKeys = [...SECTION_ORDER].sort()
    expect(orderKeys).toEqual(labelKeys)
    expect(new Set(SECTION_ORDER).size).toBe(SECTION_ORDER.length) // keine Duplikate
  })
  it('deriveNavEntries gibt Sektionen in SECTION_ORDER-Reihenfolge aus', () => {
    // je ein sichtbares Modul pro Sektion, absichtlich in verdrehter Array-Reihenfolge
    const reg: ModuleManifest[] = [...SECTION_ORDER].reverse().map((s, i) =>
      mod({ id: `m${i}`, label: `M${i}`, route: `m${i}`, navSection: s }),
    )
    const sectionLabels = deriveNavEntries(reg, 'basis')
      .filter(e => e.type === 'section')
      .map(e => e.label)
    expect(sectionLabels).toEqual(SECTION_ORDER.map((s: NavSectionId) => SECTION_LABEL[s]))
  })
})

describe('assertRegistryIntegrity', () => {
  it('wirft bei doppelter Route', () => {
    const reg = [mod({ id: 'a', route: 'dup' }), mod({ id: 'b', route: 'dup' })]
    expect(() => assertRegistryIntegrity(reg)).toThrow(/doppelte Route/i)
  })
  it('wirft bei Nav-Modul ohne Icon', () => {
    const reg = [mod({ id: 'a', route: 'a', navSection: 'STEUER_ABGABE', icon: null })]
    expect(() => assertRegistryIntegrity(reg)).toThrow(/Icon/i)
  })
  it('akzeptiert eine gueltige Registry', () => {
    const reg = [mod({ id: 'a', route: 'a', navSection: null, icon: null })]
    expect(() => assertRegistryIntegrity(reg)).not.toThrow()
  })
})

describe('echte MODULES-Registry', () => {
  it('ist integer (keine doppelten Routen, Nav-Module haben Icons)', () => {
    expect(() => assertRegistryIntegrity(MODULES)).not.toThrow()
  })
  it('liefert 25 Routen (20 Nav + 5 route-only) und 20 Nav-Items im Tier basis', () => {
    expect(deriveRouteDefs(MODULES, 'basis')).toHaveLength(25)
    const navItems = deriveNavEntries(MODULES, 'basis').filter(e => e.type === 'item')
    expect(navItems).toHaveLength(20)
  })
  it('Golden: exakte Routen-Reihenfolge', () => {
    expect(deriveRouteDefs(MODULES, 'basis').map(r => r.path)).toEqual([
      'dashboard', 'finanz-cockpit', 'reports', 'expenses', 'fahrten', 'revenue', 'rechnung-erstellen', 'documents', 'belegpruefung', 'receipts', 'klaerung',
      'tax-calendar', 'jahresendrechner', 'umsatzsteuer-voranmeldung', 'euer', 'bwa', 'steuerpaket', 'tax', 'einnahmen-klaerung', 'import', 'quick-access', 'calculator', 'breakeven', 'settings', 'bookings',
    ])
  })
  it('Golden: exakte Nav-Items (Pfad + Label + status) in Reihenfolge', () => {
    const items = deriveNavEntries(MODULES, 'basis')
      .filter(e => e.type === 'item')
      .map(e => ({
        path: (e as { path: string }).path,
        label: (e as { label: string }).label,
        status: (e as { status: string }).status,
      }))
    expect(items).toEqual([
      { path: '/dashboard',    label: 'Finanz-Cockpit',        status: 'ready' },
      { path: '/reports',      label: 'Auswertungen',          status: 'ready' },
      { path: '/expenses',     label: 'Ausgaben',              status: 'ready' },
      { path: '/fahrten',      label: 'Fahrten & Tankbelege',  status: 'ready' },
      { path: '/revenue',      label: 'Kunden & Rechnungen',   status: 'ready' },
      { path: '/documents',    label: 'Belege',                status: 'ready' },
      { path: '/belegpruefung', label: 'Belegprüfung',         status: 'ready' },
      { path: '/tax-calendar', label: 'Steuerkalender',        status: 'ready' },
      { path: '/jahresendrechner', label: 'Jahresendrechner', status: 'ready' },
      { path: '/umsatzsteuer-voranmeldung', label: 'USt-Voranmeldung', status: 'ready' },
      { path: '/euer',         label: 'EÜR',                   status: 'stub' },
      { path: '/bwa',          label: 'Betriebswirtschaftliche Auswertung', status: 'stub' },
      { path: '/steuerpaket',  label: 'Steuerpaket',           status: 'ready' },
      { path: '/tax',          label: 'Abgeben & Abschluss',   status: 'ready' },
      { path: '/einnahmen-klaerung', label: 'Einnahmen-Klärung', status: 'ready' },
      { path: '/import',       label: 'Daten importieren',     status: 'ready' },
      { path: '/quick-access', label: 'Schnellzugriff',         status: 'ready' },
      { path: '/calculator',   label: 'Finanzrechner',         status: 'ready' },
      { path: '/breakeven',    label: 'Fixkosten & Break-Even', status: 'ready' },
      { path: '/settings',     label: 'Einstellungen',         status: 'ready' },
    ])
  })
  it('Golden: exakte Sektions-Reihenfolge (5 Sektionen)', () => {
    const sections = deriveNavEntries(MODULES, 'basis')
      .filter(e => e.type === 'section')
      .map(e => e.label)
    expect(sections).toEqual(['ÜBERBLICK', 'EINNAHMEN & AUSGABEN', 'STEUER & ABGABE', 'TOOLS', 'EINSTELLUNGEN'])
  })
})
