import { describe, expect, it, beforeEach, afterEach, vi } from 'vitest'
import { lazy } from 'react'
import {
  _setzeZustandFuerTest, istModulAktiv, alleModulZustaende, ladeModulZustand,
  type ModulLaufzeit,
} from './runtime'
import { isModuleReachable, deriveRouteDefs } from './derive'
import type { ModuleManifest } from './types'

const Dummy = lazy(async () => ({ default: () => null }))

function modul(over: Partial<ModuleManifest> = {}): ModuleManifest {
  return {
    id: 'a', label: 'A', route: 'a', icon: null, navSection: null,
    requiredTier: 'basis', enabled: true, status: 'ready', component: Dummy, ...over,
  }
}

function laufzeit(over: Partial<ModulLaufzeit> = {}): ModulLaufzeit {
  return { id: 'a', titel: 'A', aktiv: true, kern: false, sperrt_api: true, ...over }
}

beforeEach(() => {
  _setzeZustandFuerTest(null)
})

describe('Laufzeit-Zustand der Module', () => {
  it('gilt ohne geladenen Zustand als aktiv (fail-open)', () => {
    // Sonst würde ein nicht erreichbares Backend die Navigation leerräumen.
    expect(istModulAktiv('beliebig')).toBe(true)
  })

  it('gilt als aktiv, wenn das Modul im Backend gar nicht geführt wird', () => {
    // Module ohne Backend-Eintrag (dashboard, settings) sind nicht schaltbar.
    _setzeZustandFuerTest([laufzeit({ id: 'documents' })])
    expect(istModulAktiv('dashboard')).toBe(true)
  })

  it('übernimmt den abgeschalteten Zustand aus dem Backend', () => {
    _setzeZustandFuerTest([laufzeit({ id: 'documents', aktiv: false })])
    expect(istModulAktiv('documents')).toBe(false)
  })

  it('liefert ohne geladenen Zustand eine leere Liste', () => {
    expect(alleModulZustaende()).toEqual([])
  })
})

describe('Zusammenspiel mit der statischen Registry', () => {
  it('macht ein abgeschaltetes Modul unerreichbar', () => {
    _setzeZustandFuerTest([laufzeit({ id: 'a', aktiv: false })])
    expect(isModuleReachable(modul(), 'basis')).toBe(false)
  })

  it('lässt ein eingeschaltetes Modul erreichbar', () => {
    _setzeZustandFuerTest([laufzeit({ id: 'a', aktiv: true })])
    expect(isModuleReachable(modul(), 'basis')).toBe(true)
  })

  it('kann ein im Build deaktiviertes Modul nicht per Laufzeit aktivieren', () => {
    // enabled=false heisst "nicht ausgeliefert" - der Laufzeit-Schalter darf
    // das nicht aushebeln, sonst zeigte die Navigation auf nichts.
    _setzeZustandFuerTest([laufzeit({ id: 'a', aktiv: true })])
    expect(isModuleReachable(modul({ enabled: false }), 'basis')).toBe(false)
  })

  it('hebelt die Tier-Sperre nicht aus', () => {
    _setzeZustandFuerTest([laufzeit({ id: 'a', aktiv: true })])
    expect(isModuleReachable(modul({ requiredTier: 'pro' }), 'basis')).toBe(false)
  })

  it('behält die Route eines abgeschalteten Moduls', () => {
    // Absicht: Bliebe die Route weg, müsste der Router bei jedem Schalten neu
    // gebaut werden - dafür war ein Neuladen der Seite nötig, und die ganze
    // Anwendung sprang kurz weg. Jetzt bleibt die Route, und der ModulWaechter
    // zeigt beim Aufruf, dass der Bereich aus ist.
    _setzeZustandFuerTest([laufzeit({ id: 'b', aktiv: false })])
    const routen = deriveRouteDefs(
      [modul({ id: 'a', route: 'a' }), modul({ id: 'b', route: 'b' })],
      'basis',
    )
    expect(routen.map(r => r.path)).toEqual(['a', 'b'])
  })

  it('entfernt ein im Build deaktiviertes Modul dagegen ganz aus den Routen', () => {
    // enabled=false heisst "gar nicht ausgeliefert" - dafür braucht es keine
    // Route und keinen Waechter.
    _setzeZustandFuerTest(null)
    const routen = deriveRouteDefs(
      [modul({ id: 'a', route: 'a' }), modul({ id: 'b', route: 'b', enabled: false })],
      'basis',
    )
    expect(routen.map(r => r.path)).toEqual(['a'])
  })

  it('nimmt ein abgeschaltetes Modul aus der Navigation', () => {
    // Die Navigation folgt weiterhin dem Laufzeit-Zustand - dort SOLL der
    // Eintrag verschwinden.
    _setzeZustandFuerTest([laufzeit({ id: 'b', aktiv: false })])
    expect(isModuleReachable(modul({ id: 'b' }), 'basis')).toBe(false)
    expect(isModuleReachable(modul({ id: 'a' }), 'basis')).toBe(true)
  })

  it('gibt id und label für die Fehlergrenze mit', () => {
    const routen = deriveRouteDefs([modul({ id: 'a', label: 'Belege', route: 'a' })], 'basis')
    expect(routen[0]).toMatchObject({ id: 'a', label: 'Belege', path: 'a' })
  })
})

describe('Startpfad: ladeModulZustand darf nie werfen', () => {
  // Kritisch, weil main.tsx auf diesen Aufruf wartet, BEVOR es App rendert.
  // Wirft er, rendert die Anwendung nie und der Nutzer sieht dauerhaft eine
  // leere Seite. Der Build und die Typprüfung fangen das nicht.
  const originalFetch = globalThis.fetch

  afterEach(() => {
    globalThis.fetch = originalFetch
    _setzeZustandFuerTest(null)
  })

  it('überlebt einen Netzwerkfehler und lässt alles aktiv', async () => {
    globalThis.fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'))
    await expect(ladeModulZustand()).resolves.toBeUndefined()
    expect(istModulAktiv('documents')).toBe(true)
  })

  it('überlebt einen Abbruch durch die Frist', async () => {
    globalThis.fetch = vi.fn().mockRejectedValue(
      Object.assign(new Error('signal timed out'), { name: 'TimeoutError' }),
    )
    await expect(ladeModulZustand()).resolves.toBeUndefined()
    expect(istModulAktiv('documents')).toBe(true)
  })

  it('überlebt eine Fehlerantwort des Servers', async () => {
    globalThis.fetch = vi.fn().mockResolvedValue({ ok: false, status: 500 } as Response)
    await expect(ladeModulZustand()).resolves.toBeUndefined()
    expect(istModulAktiv('documents')).toBe(true)
  })

  it('überlebt eine Antwort, die kein Array ist', async () => {
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true, json: async () => ({ kaputt: true }),
    } as unknown as Response)
    await expect(ladeModulZustand()).resolves.toBeUndefined()
    expect(istModulAktiv('documents')).toBe(true)
  })

  it('überlebt unlesbares JSON', async () => {
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true, json: async () => { throw new SyntaxError('Unexpected token') },
    } as unknown as Response)
    await expect(ladeModulZustand()).resolves.toBeUndefined()
    expect(istModulAktiv('documents')).toBe(true)
  })

  it('übernimmt eine gültige Antwort', async () => {
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => [laufzeit({ id: 'documents', aktiv: false })],
    } as unknown as Response)
    await ladeModulZustand()
    expect(istModulAktiv('documents')).toBe(false)
  })
})
