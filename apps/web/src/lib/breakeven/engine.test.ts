import { describe, it, expect } from 'vitest'
import {
  ANR35_FAKTOR,
  firmYearSum,
  privLiving,
  kvMon,
  privMon,
  calcErtragSteuer,
  gewinnForNet,
  umsForNet,
  thresholds,
  ustFaktor,
  ustVonNetto,
  bruttoVonNetto,
  calcMargeFromVk,
  type FirmCost,
  type PrivCost,
  type BreakEvenTaxParams,
} from './engine'

const P: BreakEvenTaxParams = {
  verheiratet: false,
  kinder: 0,
  kiStSatz: 0,
  soliOn: true,
  gewStOn: true,
  hebesatz: 410,
}

const FIRM: FirmCost[] = [
  { active: true, m24: 100, m25: 200, m26: 300 },
  { active: false, m24: 999, m25: 999, m26: 999 }, // inaktiv -> zaehlt nicht
  { active: true, m24: 50, m25: 60, m26: 70 },
]
const PRIV: PrivCost[] = [
  { active: true, amt: 1000 },
  { active: false, amt: 500 }, // inaktiv -> zaehlt nicht
  { active: true, amt: 250 },
]

describe('firmYearSum / privLiving', () => {
  it('summiert nur aktive Posten je Jahr (m24/m25/m26)', () => {
    expect(firmYearSum(FIRM, '24')).toBe(150)
    expect(firmYearSum(FIRM, '25')).toBe(260)
    expect(firmYearSum(FIRM, '26')).toBe(370)
  })
  it('privLiving summiert nur aktive private Ausgaben', () => {
    expect(privLiving(PRIV)).toBe(1250)
  })
  it('leere Listen ergeben 0', () => {
    expect(firmYearSum([], '26')).toBe(0)
    expect(privLiving([])).toBe(0)
  })
})

describe('kvMon / privMon', () => {
  it('kvMon haengt nur an der Kinderzahl (BBG-gedeckelt)', () => {
    // calcKvPv(120000) -> bmgMon = BBG 5812.5; kinderlos pvSatz 4.2, kg=false -> KV 14.0+2.69
    expect(kvMon(0)).toBeGreaterThan(0)
    // mehr Kinder -> niedrigerer PV-Satz -> niedrigerer (oder gleicher) Beitrag
    expect(kvMon(5)).toBeLessThan(kvMon(0))
  })
  it('privMon = kvMon + privLiving', () => {
    expect(privMon(PRIV, 0)).toBeCloseTo(kvMon(0) + 1250, 6)
  })
})

describe('calcErtragSteuer (§35-Anrechnung)', () => {
  it('netto = gewinn - sum, sum = est + gewSt + soli + kiSt', () => {
    const r = calcErtragSteuer(120000, P)
    expect(r.sum).toBe(r.est + r.gewSt + r.soli + r.kiSt)
    expect(r.netto).toBe(120000 - r.sum)
  })
  it('§35-Anrechnung mindert die ESt und ist auf estTariflich gedeckelt', () => {
    const r = calcErtragSteuer(120000, P)
    expect(r.anrechnung).toBeLessThanOrEqual(r.estTariflich)
    expect(r.est).toBe(r.estTariflich - r.anrechnung)
    expect(r.est).toBeGreaterThanOrEqual(0)
    expect(ANR35_FAKTOR).toBe(4.0)
  })
  it('Gewinn <= 0 -> alles 0, netto 0, effRate 0', () => {
    const r = calcErtragSteuer(-5000, P)
    expect(r.sum).toBe(0)
    expect(r.netto).toBe(0)
    expect(r.effRate).toBe(0)
  })
  it('GewSt aus -> keine Anrechnung', () => {
    const r = calcErtragSteuer(120000, { ...P, gewStOn: false })
    expect(r.gewSt).toBe(0)
    expect(r.anrechnung).toBe(0)
  })
})

describe('gewinnForNet (Bisektion, inverse)', () => {
  it('liefert 0 fuer ungueltiges/<=0 Ziel', () => {
    expect(gewinnForNet(0, P)).toBe(0)
    expect(gewinnForNet(-100, P)).toBe(0)
  })
  it('rund-trip: calcErtragSteuer(gewinnForNet(z)).netto ~= z', () => {
    const z = 60000
    const g = gewinnForNet(z, P)
    expect(calcErtragSteuer(g, P).netto).toBeCloseTo(z, -1) // +-~5 € durch Rundung
    expect(g).toBeGreaterThan(z) // Brutto-Gewinn > Netto-Ziel
  })
})

describe('umsForNet / thresholds', () => {
  it('umsForNet = (fMon*12 + gewinnForNet(netMon*12)) / (mPct/100)', () => {
    const fMon = 5000
    const netMon = 4000
    const mPct = 70
    const expected = (fMon * 12 + gewinnForNet(netMon * 12, P)) / (mPct / 100)
    expect(umsForNet(netMon, fMon, mPct, P)).toBeCloseTo(expected, 6)
  })
  it('thresholds: u1 = Firmenkosten/Jahr / Marge', () => {
    const t = thresholds({ firm: FIRM, priv: PRIV, year: '26', margePct: 70, wunschMon: 8000, kinder: 0, params: P })
    const fM = firmYearSum(FIRM, '26')
    expect(t.u1).toBeCloseTo((fM * 12) / 0.7, 6)
    expect(t.u3).toBeGreaterThan(t.u2) // Wunsch (8000) > Privat-Bedarf hier
  })
})

describe('calcMargeFromVk (Marge-Rechner)', () => {
  it('netto: (VK - Wareneinsatz) / VK', () => {
    expect(calcMargeFromVk(100, 19, 40, 'netto')).toBeCloseTo(60, 6)
  })
  it('brutto: VK erst auf netto rechnen', () => {
    // 119 brutto bei 19% -> 100 netto, - 40 WE -> 60 % Marge
    expect(calcMargeFromVk(119, 19, 40, 'brutto')).toBeCloseTo(60, 6)
  })
  it('ungueltig -> null (VK<=0, WE<0, dm<=0, NaN)', () => {
    expect(calcMargeFromVk(0, 19, 40, 'netto')).toBeNull()
    expect(calcMargeFromVk(100, 19, -1, 'netto')).toBeNull()
    expect(calcMargeFromVk(100, 19, 100, 'netto')).toBeNull() // dm=0
    expect(calcMargeFromVk(NaN, 19, 40, 'netto')).toBeNull()
  })
  it('dm=100 ist gueltig (Owner: Marge bis 100 %, z.B. Wareneinsatz 0)', () => {
    expect(calcMargeFromVk(100, 19, 0, 'netto')).toBeCloseTo(100, 6)
  })
})

describe('USt-Helfer', () => {
  it('ustFaktor / ustVonNetto / bruttoVonNetto', () => {
    expect(ustFaktor(19)).toBeCloseTo(1.19, 6)
    expect(ustVonNetto(1000, 19)).toBeCloseTo(190, 6)
    expect(bruttoVonNetto(1000, 19)).toBeCloseTo(1190, 6)
    expect(ustFaktor(0)).toBe(1)
    expect(ustVonNetto(1000, 0)).toBe(0)
  })
})
