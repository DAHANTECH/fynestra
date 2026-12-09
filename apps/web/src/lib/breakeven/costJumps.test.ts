import { describe, it, expect } from 'vitest'
import { costJumps, jumpFactor } from './costJumps'
import type { MatrixItem } from './monthMatrix'
import { defFirm } from './breakevenData'

// Datenbasis wie das Original-iframe (defFirm) -> MatrixItem.
function seededItems(): MatrixItem[] {
  return defFirm().map((d) => ({ id: d.name, name: d.name, category: d.cat, active: d.active, once: d.once, freq_override: '' as const, mkey: d.mkey }))
}
const sig = (items: MatrixItem[], pct: number) =>
  costJumps(items, pct).map((j) => `${j.name}|${j.pct}|${j.cur}|${j.med}`).sort()

function item(over: Partial<MatrixItem> & { mkey: string }): MatrixItem {
  return { id: over.id ?? over.mkey, name: over.name ?? over.mkey, category: over.category ?? 'X', active: over.active ?? true, once: over.once ?? false, freq_override: over.freq_override ?? '', mkey: over.mkey }
}

describe('jumpFactor', () => {
  it('clamps 20..100, Default 40 -> 1.4', () => {
    expect(jumpFactor(40)).toBeCloseTo(1.4)
    expect(jumpFactor(10)).toBeCloseTo(1.2) // < 20 -> 20
    expect(jumpFactor(200)).toBeCloseTo(2.0) // > 100 -> 100
    expect(jumpFactor(NaN)).toBeCloseTo(1.4)
  })
})

describe('costJumps', () => {
  it('Beispiel-KI springt bei jumpPct 40 (pct 200, med 100)', () => {
    const j = costJumps([item({ mkey: 'Beispiel KI 03', name: 'Beispiel-KI' })], 40)
    expect(j).toHaveLength(1)
    expect(j[0].cur).toBe(300)
    expect(j[0].med).toBe(100)
    expect(j[0].pct).toBe(200)
    expect(j[0].ci).toBe(5)
    expect(j[0].mon).toBe('Jun 2026')
  })

  it('once=true schliesst aus', () => {
    expect(costJumps([item({ mkey: 'Beispiel KI 03', once: true })], 40)).toHaveLength(0)
  })

  it('freq_override "once" schliesst aus (B4: override-bewusst, keine zweite Wahrheit)', () => {
    expect(costJumps([item({ mkey: 'Beispiel KI 03', once: false, freq_override: 'once' })], 40)).toHaveLength(0)
  })

  it('freq_override "mon" schlaegt ein gesetztes once-Flag (kein Ausschluss)', () => {
    expect(costJumps([item({ mkey: 'Beispiel KI 03', once: true, freq_override: 'mon' })], 40).length).toBeGreaterThan(0)
  })

  it('inaktiv schliesst aus', () => {
    expect(costJumps([item({ mkey: 'Beispiel KI 03', active: false })], 40)).toHaveLength(0)
  })

  it('hoehere Schwelle 100: Beispiel-KI-Peak bleibt (pct 200), Beispielsoftware faellt raus (pct 80 < 100)', () => {
    expect(costJumps([item({ mkey: 'Beispiel KI 03' })], 100)).toHaveLength(1)
    expect(costJumps([item({ mkey: 'Beispiel KI 10' })], 100)).toHaveLength(0)
  })

  it('< 3 Datenpunkte schliesst aus (Beispiel KI 40 m26 nur 1 Buchung)', () => {
    // Beispiel KI 40 m26 = [0,0,0,0,0,150] -> nur 1 Punkt
    expect(costJumps([item({ mkey: 'Beispiel KI 40' })], 40)).toHaveLength(0)
  })

  it('Custom-Posten (mkey "") -> kein Sprung', () => {
    expect(costJumps([item({ mkey: '' })], 40)).toHaveLength(0)
  })

  it('Differential (Beispieldaten): pct 20/40/70 -> Beispiel-KI/Beispielsoftware/Beispiel KI 06/Beispieltelefon', () => {
    const expected = [
      'Beispiel KI 03|200|300|100',
      'Beispiel KI 06|150|100|40',
      'Beispiel KI 10|80|90|50',
      'Beispiel Telco 08|75|35|20',
    ]
    expect(sig(seededItems(), 20)).toEqual(expected)
    expect(sig(seededItems(), 40)).toEqual(expected)
    expect(sig(seededItems(), 70)).toEqual(expected)
  })

  it('Differential mit Beispieldaten: pct 100 -> Beispiel-KI + Beispiel KI 06 (staerkste Peaks)', () => {
    expect(sig(seededItems(), 100)).toEqual(['Beispiel KI 03|200|300|100', 'Beispiel KI 06|150|100|40'])
  })

  it('hoehere Schwelle reduziert die Trefferzahl (monoton) ueber den erfundenen Datensatz', () => {
    const all: MatrixItem[] = [
      'Beispiel KI 03', 'Beispiel Buchhaltung 02', 'Beispiel Telco 08', 'Beispiel KI 06', 'Beispiel KI 40', 'Beispiel Tool 20', 'Beispiel KI 10',
    ].map((mk) => item({ mkey: mk }))
    const at20 = costJumps(all, 20).length
    const at40 = costJumps(all, 40).length
    const at100 = costJumps(all, 100).length
    expect(at20).toBeGreaterThanOrEqual(at40)
    expect(at40).toBeGreaterThanOrEqual(at100)
  })
})
