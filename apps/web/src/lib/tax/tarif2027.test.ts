import { afterEach, describe, expect, it } from 'vitest'
import {
  TARIFE, aktiverTarif, calcESt, calcEStGesetzlich, calcEStMitSplitting, calcGewSt, calcGewStGesetzlich,
  calcGmbH, calcKvPv, calcSoli, computeEU, getZoneInfo, pvBeitragssatz, setzeTarifjahr, tarifFuer,
} from './estimate2026'
import { rechne } from '../../pages/jahresendrechner/modell'
import { grundwerte } from '../../pages/jahresendrechner/hilfen'

// Sollwerte von Hand nach dem Wortlaut von § 32a Abs. 1 und 5 EStG (Fassung „ab dem Veranlagungszeitraum
// 2026“, für 2027 unverändert, Stand 29.12.2026) mit Dezimalarithmetik gerechnet, unabhängig von diesem Code:
//   Zone 2: (914,51 · y + 1.400) · y, y = (x − 12.348) / 10.000
//   Zone 3: (173,10 · z + 2.397) · z + 1.034,87, z = (x − 17.799) / 10.000
//   Zone 4: 0,42 · x − 11.135,63    Zone 5: 0,45 · x − 19.470,38
// „gesetzlich“ = Steuer abgerundet (§ 32a Abs. 1 Satz 6), „kaufm.“ = gerundet wie calcESt.
const T = TARIFE[2027]
const LEDIG: Array<[zone: number, zvE: number, roh: string, gesetzlich: number, kaufm: number]> = [
  [1, 0, '0', 0, 0],
  [1, 6000, '0', 0, 0],
  [1, 12348, '0 (Grundfreibetrag)', 0, 0],
  [2, 12349, 'y=0,0001: (0,091451+1400)·0,0001 = 0,14', 0, 0],
  [2, 15000, 'y=0,2652: (242,5281+1400)·0,2652 = 435,60', 435, 436],
  [2, 17799, 'y=0,5451: (498,5094+1400)·0,5451 = 1.034,87', 1034, 1035],
  [3, 17800, 'z=0,0001: (0,01731+2397)·0,0001+1034,87 = 1.035,11', 1035, 1035],
  [3, 40000, 'z=2,2201: (384,3053+2397)·2,2201+1034,87 = 7.209,63', 7209, 7210],
  [3, 69878, 'z=5,2079: (901,4875+2397)·5,2079+1034,87 = 18.213,06', 18213, 18213],
  [4, 69879, '0,42·69.879−11.135,63 = 18.213,55', 18213, 18214],
  [4, 105000, '0,42·105.000−11.135,63 = 32.964,37', 32964, 32964],
  [4, 277825, '0,42·277.825−11.135,63 = 105.550,87', 105550, 105551],
  [5, 277826, '0,45·277.826−19.470,38 = 105.551,32', 105551, 105551],
  [5, 400000, '0,45·400.000−19.470,38 = 160.529,62', 160529, 160530],
  [5, 1000000, '0,45·1.000.000−19.470,38 = 430.529,62', 430529, 430530],
]

afterEach(() => { setzeTarifjahr(2026) })

describe('Tarif 2027: Auswahl und Kennzeichnung', () => {
  it('bis 2026 gilt der Stand 2026, ab 2027 der Stand 2027', () => {
    expect(tarifFuer(2024)).toBe(TARIFE[2026])
    expect(tarifFuer(2026)).toBe(TARIFE[2026])
    expect(tarifFuer(2027)).toBe(TARIFE[2027])
  })
  it('Einkommensteuer 2027 ist als nicht amtlich gekennzeichnet und nutzt die Werte 2026', () => {
    expect(T.estStand).toBe(2026)
    expect(T.hinweis).toContain('noch nicht amtlich')
    for (const k of ['gfb', 'z2Ende', 'z3Ende', 'z4Ende', 'a2', 'b2', 'a3', 'b3', 'c3', 'c4', 'c5', 'soliFreigrenze'] as const) {
      expect(T[k]).toBe(TARIFE[2026][k])
    }
  })
  it('setzeTarifjahr schaltet den aktiven Tarif um', () => {
    expect(setzeTarifjahr(2027)).toBe(TARIFE[2027])
    expect(aktiverTarif().kvBbgMon).toBe(6375)
    setzeTarifjahr(2025)
    expect(aktiverTarif()).toBe(TARIFE[2026])
  })
})

describe('Tarif 2027: Einkommensteuer ledig, drei Werte je Zone (Handrechnung)', () => {
  for (const [zone, x, weg, gesetzlich, kaufm] of LEDIG) {
    it(`Zone ${zone}, zvE ${x}: ${weg}`, () => {
      expect(calcEStGesetzlich(x, T)).toBe(gesetzlich)
      expect(calcESt(x, T)).toBe(kaufm)
      expect(getZoneInfo(x, T).zone).toBe(zone)
    })
  }
})

describe('Tarif 2027: Einkommensteuer verheiratet, Splitting (Handrechnung)', () => {
  // § 32a Abs. 5: das Doppelte der Steuer auf die Hälfte des gemeinsamen zvE. Gemeinsames zvE = 2 · zvE
  // der Ledig-Tabelle, also Steuer = 2 · Ledig-Steuer; Zone am halben Einkommen.
  for (const [zone, x, weg, , kaufm] of LEDIG) {
    it(`Zone ${zone}, gemeinsam ${2 * x}: 2 · (${weg})`, () => {
      setzeTarifjahr(2027)
      expect(calcEStMitSplitting(2 * x, true)).toBe(2 * kaufm)
      const r = computeEU({ gewinn: 2 * x, hebesatz: 400, verheiratet: true, kiStSatz: 0, soliOn: true, gewStOn: false, kinder: 1 })
      expect(r.est).toBe(2 * kaufm)
      expect(r.zone.zone).toBe(zone)
    })
  }
})

describe('Solidaritätszuschlag: Freigrenze bei Zusammenveranlagung doppelt (§ 3 Abs. 3 Nr. 1 SolZG)', () => {
  it('ledig 30.000 ESt: min(5,5 % = 1.650; 11,9 % · 9.650 = 1.148,35) = 1.148', () => {
    expect(calcSoli(30000, true, false, T)).toBe(1148)
  })
  it('verheiratet 30.000 ESt liegt unter 40.700: kein Soli', () => {
    expect(calcSoli(30000, true, true, T)).toBe(0)
  })
  it('verheiratet 50.000 ESt: min(2.750; 11,9 % · 9.300 = 1.106,70) = 1.107', () => {
    expect(calcSoli(50000, true, true, T)).toBe(1107)
  })
  it('computeEU verheiratet 80.000: ESt 14.420 unter 40.700, Soli 0', () => {
    setzeTarifjahr(2027)
    const r = computeEU({ gewinn: 80000, hebesatz: 400, verheiratet: true, kiStSatz: 0, soliOn: true, gewStOn: false, kinder: 0 })
    expect(r.est).toBe(14420)
    expect(r.soli).toBe(0)
  })
})

describe('Tarif 2027: Kranken- und Pflegeversicherung (amtliche Werte 2027)', () => {
  it('Mindestbemessung 1.376,67 €: KV 16,9 % = 232,66; PV kinderlos 4,2 % = 57,82', () => {
    const r = calcKvPv(10000, 0, false, T)
    expect(r.bmgMon).toBe(1376.67)
    expect(r.kvSatz).toBeCloseTo(16.9, 10)
    expect(r.kvMon).toBe(232.66) // 1.376,67 · 0,169 = 232,657
    expect(r.pvMon).toBe(57.82) // 1.376,67 · 0,042 = 57,820
  })
  it('60.000 €: 5.000 €/Monat, KV 845,00, PV 210,00, Jahr 12.660', () => {
    const r = calcKvPv(60000, 0, false, T)
    expect(r.kvMon).toBe(845)
    expect(r.pvMon).toBe(210)
    expect(r.gesJahr).toBe(12660)
  })
  it('über den Grenzen: KV 6.375 €, PV 6.075 € (§ 55 Abs. 2 SGB XI, JAEG § 6 Abs. 7)', () => {
    const r = calcKvPv(120000, 1, false, T)
    expect(r.bmgMon).toBe(6375)
    expect(r.pvBmgMon).toBe(6075)
    expect(r.kvMon).toBe(1077.38) // 6.375 · 0,169 = 1.077,375 -> kaufmännisch 1.077,38
    expect(r.pvMon).toBe(218.7) // 6.075 · 0,036
  })
  it('PV-Sätze 2027 nach Kinderzahl: 4,2 / 3,6 / 3,35 / 3,1 / 2,85 / 2,6', () => {
    expect([0, 1, 2, 3, 4, 5, 7].map(k => pvBeitragssatz(k, T))).toEqual([4.2, 3.6, 3.35, 3.1, 2.85, 2.6, 2.6])
  })
  it('2026 bleibt unverändert: BBG 5.812,50 für KV und PV', () => {
    const r = calcKvPv(120000, 0, false, TARIFE[2026])
    expect(r.bmgMon).toBe(5812.5)
    expect(r.pvBmgMon).toBe(5812.5)
  })
})

describe('Tarif 2027: Gewerbe- und Körperschaftsteuer unverändert', () => {
  it('Gewinn 60.000, Hebesatz 400: Messbetrag ⌊35.500 · 3,5 %⌋ = 1.242, GewSt 4.968', () => {
    expect(calcGewStGesetzlich(60000, 400, T)).toEqual({ messbetrag: 1242, gewst: 4968 })
    expect(calcGewSt(60000, 400, true, T)).toBe(4970) // 35.500 · 0,035 · 4 ungerundeter Messbetrag
  })
  it('KSt 15 % bis VZ 2027 (§ 23 Abs. 1 Nr. 1 KStG)', () => {
    setzeTarifjahr(2027)
    expect(calcGmbH(100000, 400).kst).toBe(15000)
  })
})

describe('Jahresendrechner: Folgejahr mit dem Tarif des Folgejahres', () => {
  it('Planjahr 2026 rechnet 2027 mit Tarif 2027 (Einkommensteuer-Stand 2026)', () => {
    const r = rechne(grundwerte(2026))
    expect(r.tarif.jahr).toBe(2026)
    expect(r.tarifFolgejahr.jahr).toBe(2027)
    expect(r.tarifFolgejahr.estStand).toBe(2026)
  })
})
