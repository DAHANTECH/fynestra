import { describe, it, expect } from 'vitest'
import { gmbhVergleich, GMBH_VERWALTUNG_JAHR } from './gmbhVergleich'
import type { Position } from './steuerTippsAdvice'
import type { BreakEvenTaxParams } from '@/lib/breakeven/engine'

const PARAMS: BreakEvenTaxParams = {
  verheiratet: false, kinder: 0, kiStSatz: 0, soliOn: true, gewStOn: true, hebesatz: 438,
}
const base: Position = {
  gewinnJahr: 0, grenzPct: 42, sparPct: 40, margePct: 35,
  firmMon: 5000, privMon: 4000, freiMon: 1000, netMon: 8000, umsMon: 18500, netto1000: 560, hebesatz: 438, gewStOn: true,
}

describe('gmbhVergleich (nur Engine-Aufrufe)', () => {
  it('hoher Gewinn (200k): GmbH-Steuer < EU-Steuer, baut auf, lohnt sich', () => {
    const r = gmbhVergleich({ ...base, gewinnJahr: 200000 }, PARAMS)
    expect(r.gmbh.steuer).toBeLessThan(r.eu.steuer)
    expect(r.gmbh.aufbau).toBeGreaterThan(0)
    expect(r.ersparnis).toBeGreaterThan(0)
    expect(r.verdikt).toBe('lohnt')
  })

  it('niedriger Gewinn (60k, alles als Gehalt noetig): kein Aufbau, lohnt nicht', () => {
    const r = gmbhVergleich({ ...base, gewinnJahr: 60000, privMon: 5000 }, PARAMS)
    // gfGehalt = min(60000+24000, 60000) = 60000 -> nichts thesauriert
    expect(r.gfGehalt).toBe(60000)
    expect(r.gmbh.aufbau).toBe(0)
    expect(r.verdikt).not.toBe('lohnt')
  })

  it('Struktur konsistent: Verwaltung = Konstante, privat = Gehalt − Personalsteuer', () => {
    const r = gmbhVergleich({ ...base, gewinnJahr: 110000 }, PARAMS)
    expect(r.gmbh.verwaltung).toBe(GMBH_VERWALTUNG_JAHR)
    expect(r.eu.privat).toBe(110000 - r.eu.steuer)
    expect(r.gmbh.privat).toBeGreaterThan(0)
    expect(r.gmbh.privat).toBeLessThanOrEqual(r.gfGehalt)
  })
})
