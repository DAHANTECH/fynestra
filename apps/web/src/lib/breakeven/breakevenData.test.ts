import { describe, it, expect } from 'vitest'
import {
  FIRM_VAL, FIRM_MONTHLY, FIRM_LAST, FIRM_VST, FIRM_BUDGET, PRIV_SEED, PRIV_LAST, MON,
  defFirm, defPriv, type CostCtrl,
} from './breakevenData'

const CTRLS: CostCtrl[] = ['pflicht', 'delivery', 'revenue', 'nice']

describe('breakevenData (erfundene Beispieldaten)', () => {
  it('Anzahlen: 48 Firmen, 43 Monats-Matrizen, 9 Privat', () => {
    expect(FIRM_VAL).toHaveLength(48)
    expect(Object.keys(FIRM_MONTHLY)).toHaveLength(43)
    expect(PRIV_SEED).toHaveLength(9)
    expect(MON).toHaveLength(12)
  })

  it('Monats-Matrizen: m25 = 12 Werte, m26 = 6 Werte', () => {
    for (const [k, v] of Object.entries(FIRM_MONTHLY)) {
      expect(v.m25, k).toHaveLength(12)
      expect(v.m26, k).toHaveLength(6)
    }
  })

  it('jeder FIRM_MONTHLY-Schluessel existiert in FIRM_VAL', () => {
    const names = new Set(FIRM_VAL.map((f) => f.name))
    for (const k of Object.keys(FIRM_MONTHLY)) expect(names.has(k), k).toBe(true)
  })

  it('ctrl-Werte gueltig + Namen eindeutig', () => {
    expect(FIRM_VAL.every((f) => CTRLS.includes(f.ctrl))).toBe(true)
    expect(new Set(FIRM_VAL.map((f) => f.name)).size).toBe(48)
  })

  it('FIRM_VST: genau 6 DE-Anbieter mit Vorsteuer', () => {
    expect(Object.keys(FIRM_VST)).toHaveLength(6)
    expect(FIRM_VST['Beispiel Buchhaltung 02']).toBe(true)
  })

  it('defFirm(): 48 Seeds, mkey = name, vst/ctrl uebernommen', () => {
    const seeds = defFirm()
    expect(seeds).toHaveLength(48)
    expect(seeds.every((s) => s.mkey === s.name)).toBe(true)
    expect(seeds.filter((s) => s.vst)).toHaveLength(6)
    expect(seeds.find((s) => s.name === 'Beispiel KI 40')?.last).toBe('2026-06-01')
    expect(seeds.every((s) => s.once === false)).toBe(true)
  })

  it('defPriv(): 9 Seeds, Auto-Posten mit Datum', () => {
    const p = defPriv()
    expect(p).toHaveLength(9)
    expect(p.find((x) => x.name === 'Auto - Versicherung')?.last).toBe('2026-05-01')
    expect(p.find((x) => x.name === 'Miete / Wohnen')?.amt).toBe(850)
  })

  it('Stichproben exakte Werte', () => {
    expect(FIRM_VAL.find((f) => f.name === 'Beispiel KI 40')?.m26).toBe(98)
    expect(FIRM_VAL.find((f) => f.name === 'Beispiel Entwicklung 01')?.m25).toBe(750)
    expect(FIRM_MONTHLY['Beispiel Entwicklung 01'].m25[2]).toBe(1600)
    expect(FIRM_MONTHLY['Beispiel Buchhaltung 02'].m25[7]).toBe(22)
    expect(FIRM_MONTHLY['Beispiel KI 40'].m26[5]).toBe(80)
    expect(FIRM_LAST['Beispiel KI 03']).toBe('2026-06-01')
    expect(PRIV_LAST['Auto - Kfz-Steuer']).toBe('2026-02-01')
  })

  it('Beispielkosten: Budget (m26) + Ist-Verlauf (FIRM_MONTHLY.m26) der variablen Posten', () => {

    expect(FIRM_VAL.find((f) => f.name === 'Beispiel KI 03')?.m26).toBe(24)
    expect(FIRM_VAL.find((f) => f.name === 'Beispiel KI 06')?.m26).toBe(30)
    expect(FIRM_VAL.find((f) => f.name === 'Beispiel KI 40')?.m26).toBe(98)

    expect(FIRM_MONTHLY['Beispiel KI 03'].m26).toEqual([100, 100, 100, 100, 100, 300])
    expect(FIRM_MONTHLY['Beispiel KI 06'].m26).toEqual([40, 40, 40, 40, 100, 0])
    expect(FIRM_MONTHLY['Beispiel KI 40'].m26).toEqual([0, 0, 0, 0, 0, 80])
  })

  it('FIRM_BUDGET: genau die 3 variablen KI-Posten, alle in FIRM_VAL (mkey-Join valide)', () => {
    expect(Object.keys(FIRM_BUDGET).sort()).toEqual(['Beispiel KI 03', 'Beispiel KI 06', 'Beispiel KI 40'])
    const names = new Set(FIRM_VAL.map((f) => f.name))
    for (const k of Object.keys(FIRM_BUDGET)) expect(names.has(k), k).toBe(true)
  })
})
