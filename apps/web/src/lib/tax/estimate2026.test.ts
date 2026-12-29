import { describe, it, expect } from 'vitest'
import {
  calcESt, calcEStMitSplitting, calcEstGrenzsatz, calcEstGrenzsatzExakt,
  calcEstGrenzsatzExaktMitSplitting, calcGewSt, calcSoli, calcKiSt,
  calcGFEst, calcNettoNachSteuern, calcBenoetigterGewinnFuerNetto,
  calcBenoetigtesGfBruttoFuerNetto, calcGmbH, computeGmbhKorp, computeGmbhKorpTop,
  findBruttoFuerZielNetto,
  getZoneInfo, pvBeitragssatz, calcKvPv, computeEU, computeGmbH,
  computeUmsatz, estimateUstMon,
} from './estimate2026'

// Alle Erwartungswerte sind aus den §32a-2026-Formeln des Isolats handverifiziert.
// Referenzfall (Gewinn 105.000, Hebesatz 410, ledig, KiSt 9%, Soli+GewSt an) deckt
// sich mit dem realen Isolat-Render (ertragSteuer 48.984, GKV 14.571/Jahr).

describe('calcESt §32a 2026 - Knickpunkte', () => {
  it('Zone 1: Grundfreibetrag steuerfrei', () => {
    expect(calcESt(0)).toBe(0)
    expect(calcESt(12348)).toBe(0)
    expect(calcESt(12349)).toBe(0) // gerundet noch 0
  })
  it('Zone 2: Eingangsprogression', () => {
    expect(calcESt(15000)).toBe(Math.round((914.51 * ((15000 - 12348) / 10000) + 1400) * ((15000 - 12348) / 10000)))
    expect(calcESt(17799)).toBe(Math.round((914.51 * ((17799 - 12348) / 10000) + 1400) * ((17799 - 12348) / 10000)))
  })
  it('Zone 3: mittlere Progression', () => {
    expect(calcESt(20000)).toBe(1571)
    expect(calcESt(69878)).toBe(Math.round((173.1 * ((69878 - 17799) / 10000) + 2397) * ((69878 - 17799) / 10000) + 1034.87))
  })
  it('Zone 4: Spitzensteuersatz 42%', () => {
    expect(calcESt(70000)).toBe(18264)
    expect(calcESt(105000)).toBe(32964) // Referenzfall
    expect(calcESt(277825)).toBe(Math.round(0.42 * 277825 - 11135.63))
  })
  it('Zone 5: Reichensteuersatz 45% ab 277.826', () => {
    expect(calcESt(277826)).toBe(Math.round(0.45 * 277826 - 19470.38))
    expect(calcESt(300000)).toBe(115530)
  })
  it('monoton steigend ueber die Knickpunkte', () => {
    for (let g = 0; g < 400000; g += 2500) expect(calcESt(g + 100)).toBeGreaterThanOrEqual(calcESt(g))
  })
})

describe('calcEstGrenzsatz', () => {
  it('flache Zonen: 0 unter GFB, 42 / 45 in Spitzen-/Reichenzone', () => {
    expect(calcEstGrenzsatz(10000)).toBe(0)
    expect(calcEstGrenzsatz(105000)).toBe(42)
    expect(calcEstGrenzsatz(300000)).toBe(45)
  })
  it('Progressionszone liefert Wert zwischen 14 und 42', () => {
    const g = calcEstGrenzsatz(40000)
    expect(g).toBeGreaterThan(14)
    expect(g).toBeLessThan(42)
  })
})

describe('calcEstGrenzsatzExakt (ungerundet, Top-Widget / Optimizer)', () => {
  it('flache Zonen identisch zur gerundeten Variante', () => {
    expect(calcEstGrenzsatzExakt(10000)).toBe(0)
    expect(calcEstGrenzsatzExakt(105000)).toBe(42)
    expect(calcEstGrenzsatzExakt(300000)).toBe(45)
  })
  it('Zone 2 byte-treu UNGERUNDET (Divergenz zur gerundeten calcEstGrenzsatz)', () => {
    // 15.000: y=0,2652 -> roh (2*914,51*0,2652+1400)/100 = 18,8505... -> Anzeige 18,9 %.
    const y = (15000 - 12348) / 10000
    expect(calcEstGrenzsatzExakt(15000)).toBeCloseTo((2 * 914.51 * y + 1400) / 100, 10)
    // Die gerundete Variante rundet in Zone 2 auf ganze Prozent -> 19. Hier MUSS es abweichen.
    expect(calcEstGrenzsatzExakt(15000)).not.toBe(calcEstGrenzsatz(15000))
    expect(calcEstGrenzsatzExakt(15000).toFixed(1)).toBe('18.9')
    expect(calcEstGrenzsatz(15000).toFixed(1)).toBe('19.0')
  })
  it('Zone 3 byte-treu UNGERUNDET (roh, Cap 100)', () => {
    const z = (50000 - 17799) / 10000
    expect(calcEstGrenzsatzExakt(50000)).toBeCloseTo((2 * 173.1 * z + 2397) / 100, 10)
  })
  it('Knickpunkte: 42 ab 69.879, 45 ab 277.826', () => {
    expect(calcEstGrenzsatzExakt(69878)).toBeLessThan(42)
    expect(calcEstGrenzsatzExakt(69879)).toBe(42)
    expect(calcEstGrenzsatzExakt(277825)).toBe(42)
    expect(calcEstGrenzsatzExakt(277826)).toBe(45)
  })
  it('Splitting: Tarif auf den halben Gewinn', () => {
    expect(calcEstGrenzsatzExaktMitSplitting(30000, true)).toBe(calcEstGrenzsatzExakt(15000))
    expect(calcEstGrenzsatzExaktMitSplitting(30000, false)).toBe(calcEstGrenzsatzExakt(30000))
  })
})

describe('calcEStMitSplitting', () => {
  it('ledig = Grundtarif', () => {
    expect(calcEStMitSplitting(105000, false)).toBe(calcESt(105000))
  })
  it('verheiratet = Tarif auf halben Gewinn x2', () => {
    expect(calcEStMitSplitting(105000, true)).toBe(calcESt(Math.round(105000 / 2)) * 2)
    expect(calcEStMitSplitting(105000, true)).toBeLessThan(calcESt(105000)) // Splitting entlastet
  })
})

describe('calcGewSt', () => {
  it('Freibetrag 24.500, 3,5% x Hebesatz', () => {
    expect(calcGewSt(105000, 410, true)).toBe(11552) // Referenzfall
    expect(calcGewSt(24500, 410, true)).toBe(0)
    expect(calcGewSt(10000, 410, true)).toBe(0) // unter Freibetrag
  })
  it('inaktiv -> 0', () => {
    expect(calcGewSt(105000, 410, false)).toBe(0)
  })
})

describe('calcSoli 2026 - Freigrenze 20.350 + Milderungszone', () => {
  it('unter Freigrenze -> 0', () => {
    expect(calcSoli(20350, true)).toBe(0)
    expect(calcSoli(20351, true)).toBe(0) // Milderungszone faengt bei ~0 an
  })
  it('Milderungszone: min(5,5% ESt, 11,9% Ueberschuss)', () => {
    expect(calcSoli(32964, true)).toBe(1501) // Referenzfall
  })
  it('hohe ESt: voller Soli 5,5%', () => {
    expect(calcSoli(115530, true)).toBe(Math.round(115530 * 0.055))
  })
  it('inaktiv -> 0', () => {
    expect(calcSoli(32964, false)).toBe(0)
  })
})

describe('calcKiSt', () => {
  it('8% / 9% / nicht Mitglied', () => {
    expect(calcKiSt(32964, 9)).toBe(2967) // Referenzfall
    expect(calcKiSt(32964, 8)).toBe(Math.round(32964 * 0.08))
    expect(calcKiSt(32964, 0)).toBe(0)
  })
})

describe('calcGFEst (GmbH-Geschaeftsfuehrergehalt)', () => {
  it('summiert ESt+Soli+KiSt auf das Gehalt', () => {
    const r = calcGFEst(45000, 9, true, false)
    expect(r.est).toBe(calcESt(45000))
    expect(r.total).toBe(r.est + r.soli + r.kiSt)
  })
})

describe('calcNettoNachSteuern + Reverse', () => {
  it('Referenzfall: Netto = Gewinn - alle Ertragsteuern', () => {
    const netto = calcNettoNachSteuern(105000, false, 9, true, true, 410)
    expect(netto).toBe(105000 - 32964 - 11552 - 1501 - 2967) // = 56016
  })
  it('Reverse ist Inverse (auf Rundung genau)', () => {
    const ziel = 4000
    const g = calcBenoetigterGewinnFuerNetto(ziel * 12, false, 9, true, true, 410)
    const nettoJahr = calcNettoNachSteuern(g, false, 9, true, true, 410)
    expect(Math.abs(nettoJahr - ziel * 12)).toBeLessThanOrEqual(2)
  })
})

describe('calcBenoetigtesGfBruttoFuerNetto (GmbH-GF-Brutto-Reverse)', () => {
  it('GF-Brutto - GF-ESt ist (auf Rundung genau) das Ziel-Jahresnetto', () => {
    const zielMon = 4000
    const brutto = calcBenoetigtesGfBruttoFuerNetto(zielMon * 12, 9, true, false)
    const netto = brutto - calcGFEst(brutto, 9, true, false).total
    // 60 Bisektions-Iterationen auf [zielJahr, zielJahr*3] -> Restfenster vernachlaessigbar.
    expect(Math.abs(netto - zielMon * 12)).toBeLessThanOrEqual(2)
  })
  it('byte-treu: lo=zielJahr, hi=zielJahr*3, 60 Iter, kein break - exakt nachgerechnet', () => {
    // Referenz: dieselbe Schleife wie rlCalcReverse (GmbH) Schritt fuer Schritt nachgebildet.
    const zielJahr = 3500 * 12
    let lo = zielJahr, hi = zielJahr * 3
    for (let j = 0; j < 60; j++) {
      const m = (lo + hi) / 2
      const n = m - calcGFEst(m, 8, false, true).total
      if (n < zielJahr) lo = m; else hi = m
    }
    expect(calcBenoetigtesGfBruttoFuerNetto(zielJahr, 8, false, true)).toBe(Math.round((lo + hi) / 2))
  })
  it('verheiratet (Splitting) braucht weniger Brutto als ledig fuer dasselbe Netto', () => {
    const zielJahr = 5000 * 12
    const ledig = calcBenoetigtesGfBruttoFuerNetto(zielJahr, 0, true, false)
    const verh = calcBenoetigtesGfBruttoFuerNetto(zielJahr, 0, true, true)
    expect(verh).toBeLessThan(ledig)
  })
})

describe('calcGmbH', () => {
  it('Referenzfall 105.000 / Hebesatz 410', () => {
    const r = calcGmbH(105000, 410)
    expect(r.kst).toBe(15750)
    expect(r.soliKst).toBe(866)
    expect(r.gewStGmbH).toBe(15068)
    expect(r.corpTax).toBe(31684)
    expect(r.divTax).toBe(18329)
    expect(r.soliDiv).toBe(1008)
    expect(r.totalDistributed).toBe(51021)
  })
  it('GewSt OHNE Freibetrag (anders als EU)', () => {
    const r = calcGmbH(24500, 410)
    expect(r.gewStGmbH).toBeGreaterThan(0)
  })
  it('falsy Hebesatz (0/NaN) faellt auf 438 zurueck - byte-treu zum Isolat', () => {
    expect(calcGmbH(105000, 0)).toEqual(calcGmbH(105000, 438))
    expect(calcGmbH(105000, NaN)).toEqual(calcGmbH(105000, 438))
    expect(calcGmbH(105000, undefined as unknown as number)).toEqual(calcGmbH(105000, 438))
  })
})

describe('computeGmbhKorp (GmbH-Unternehmensebene, Progressions-Compare-Linie)', () => {
  it('Referenzfall 105.000 / Hebesatz 410: KSt+SoliK ungerundet, GewSt gerundet ohne Freibetrag', () => {
    const r = computeGmbhKorp(105000, true, 410)
    expect(r.kst).toBe(15750) // 105.000 * 0,15
    expect(r.soliK).toBeCloseTo(866.25, 6) // 15.750 * 0,055 - UNGERUNDET
    expect(r.gewSt).toBe(15068) // round(105.000 * 0,035 * 410 / 100) = round(15.067,5)
    expect(r.gesamt).toBeCloseTo(31684.25, 6)
    expect(r.effRate).toBeCloseTo((31684.25 / 105000) * 100, 6)
  })

  it('gewinn <= 0 -> alles 0 (byte-treu zum Oracle-Gate)', () => {
    expect(computeGmbhKorp(0, true, 410)).toEqual({ kst: 0, soliK: 0, gewSt: 0, gesamt: 0, effRate: 0 })
    expect(computeGmbhKorp(-100, true, 410)).toEqual({ kst: 0, soliK: 0, gewSt: 0, gesamt: 0, effRate: 0 })
  })

  it('gewStOn=false -> keine GewSt (nur KSt + SoliK)', () => {
    const r = computeGmbhKorp(105000, false, 410)
    expect(r.gewSt).toBe(0)
    expect(r.gesamt).toBeCloseTo(15750 + 866.25, 6)
  })

  it('GewSt OHNE 24.500-Freibetrag (anders als EU): schon bei kleinem Gewinn > 0', () => {
    expect(computeGmbhKorp(20000, true, 410).gewSt).toBeGreaterThan(0)
  })

  it('rechnet roh mit dem Hebesatz - KEIN 0->438-Fallback hier (der liegt in progView)', () => {
    expect(computeGmbhKorp(105000, true, 0).gewSt).toBe(0) // 3,5% * 0 = 0, kein 438-Fallback
  })

  it('NICHT identisch zu calcGmbH().corpTax: kst/soliK ungerundet vs. gerundet', () => {
    // Bei 105.000 ist soliK = 866,25 (nicht ganzzahlig) -> calcGmbH rundet auf 866, hier 866,25.
    const korp = computeGmbhKorp(105000, true, 410)
    const voll = calcGmbH(105000, 410)
    expect(korp.gewSt).toBe(voll.gewStGmbH) // GewSt-Pfad identisch (beide round, ohne Freibetrag)
    expect(korp.gesamt).not.toBe(voll.corpTax) // Gesamt divergiert um die soliK-Rundung
    expect(korp.gesamt - voll.corpTax).toBeCloseTo(0.25, 6)
  })
})

describe('computeGmbhKorpTop (GmbH-Unternehmensebene, Progressions-TOP-Widget gmbh/compare)', () => {
  it('Referenzfall 105.000 / Hebesatz 410: KSt gerundet, GewSt MIT Freibetrag, KEIN SoliK', () => {
    const r = computeGmbhKorpTop(105000, true, 410)
    expect(r.kst).toBe(15750) // round(105.000 * 0,15)
    expect(r.gewSt).toBe(11552) // round(max(0, 105.000-24.500) * 0,035 * 410 / 100) = round(11.551,75)
    expect(r.gesamt).toBe(27302) // 15.750 + 11.552, OHNE SoliK
    expect(r.effRate).toBeCloseTo((27302 / 105000) * 100, 6)
  })

  it('gewinn <= 0 -> alles 0 (byte-treu zum Oracle-Gate _calcGmbhKorp)', () => {
    expect(computeGmbhKorpTop(0, true, 410)).toEqual({ kst: 0, gewSt: 0, gesamt: 0, effRate: 0 })
    expect(computeGmbhKorpTop(-100, true, 410)).toEqual({ kst: 0, gewSt: 0, gesamt: 0, effRate: 0 })
  })

  it('gewStOn=false -> nur KSt (keine GewSt, kein SoliK)', () => {
    const r = computeGmbhKorpTop(105000, false, 410)
    expect(r.gewSt).toBe(0)
    expect(r.gesamt).toBe(15750)
  })

  it('GewSt MIT 24.500-Freibetrag: unter dem Freibetrag keine GewSt (anders als Wiki)', () => {
    expect(computeGmbhKorpTop(20000, true, 410).gewSt).toBe(0) // 20.000 < 24.500 -> 0
    expect(computeGmbhKorp(20000, true, 410).gewSt).toBeGreaterThan(0) // Wiki: ohne Freibetrag > 0
  })

  it('⚠️ ABGRENZUNG zu computeGmbhKorp (Wiki): gerundet+Freibetrag+keinSoliK vs. ungerundet+keinFreibetrag+SoliK', () => {
    const top = computeGmbhKorpTop(105000, true, 410)
    const wiki = computeGmbhKorp(105000, true, 410)
    expect(top.gewSt).not.toBe(wiki.gewSt) // 11.552 (mit Freibetrag) vs 15.068 (ohne)
    expect(top.gesamt).not.toBeCloseTo(wiki.gesamt, 2) // 27.302 vs 31.684,25 - deutliche Divergenz
    expect(wiki.gesamt - top.gesamt).toBeGreaterThan(4000)
  })

  it('rechnet roh mit dem Hebesatz - KEIN 0->438-Fallback hier (der liegt in progView)', () => {
    expect(computeGmbhKorpTop(105000, true, 0).gewSt).toBe(0) // 3,5% * 0 = 0
  })
})

describe('findBruttoFuerZielNetto (Top-Widget Ziel-Netto-Eingang, byte-treu zu _findBrutto)', () => {
  it('netto < 1 -> 0 (byte-treu zum Oracle-Gate)', () => {
    expect(findBruttoFuerZielNetto(0, false, 9, true, true, 410)).toBe(0)
    expect(findBruttoFuerZielNetto(0.5, false, 9, true, true, 410)).toBe(0)
  })

  it('Inverse: das gefundene Brutto liefert (auf Rundung genau) das Ziel-Jahresnetto', () => {
    const zielJahr = 4000 * 12
    const brutto = findBruttoFuerZielNetto(zielJahr, false, 9, true, true, 410)
    const netto = calcNettoNachSteuern(brutto, false, 9, true, true, 410)
    expect(Math.abs(netto - zielJahr)).toBeLessThanOrEqual(2)
  })

  it('byte-treu: lo=netto, hi=netto*3, 60 Iter MIT early break, max(0,...)-Netto - exakt nachgerechnet', () => {
    const zielJahr = 3500 * 12
    const verh = false, ki = 9, soliOn = true, gewStOn = true, heb = 410
    let lo = zielJahr, hi = zielJahr * 3
    for (let i = 0; i < 60; i++) {
      const mid = (lo + hi) / 2
      const est = calcEStMitSplitting(mid, verh)
      const gewSt = calcGewSt(mid, heb, gewStOn)
      const soli = calcSoli(est, soliOn)
      const kiSt = calcKiSt(est, ki)
      const netto = Math.max(0, mid - (est + gewSt + soli + kiSt))
      if (Math.abs(netto - zielJahr) < 0.5) break
      if (netto < zielJahr) lo = mid
      else hi = mid
    }
    expect(findBruttoFuerZielNetto(zielJahr, verh, ki, soliOn, gewStOn, heb)).toBe(Math.round((lo + hi) / 2))
  })

  it('verheiratet (Splitting) braucht weniger Brutto als ledig fuer dasselbe Ziel-Netto', () => {
    const zielJahr = 5000 * 12
    const ledig = findBruttoFuerZielNetto(zielJahr, false, 9, true, true, 410)
    const verh = findBruttoFuerZielNetto(zielJahr, true, 9, true, true, 410)
    expect(verh).toBeLessThan(ledig)
  })
})

describe('getZoneInfo', () => {
  it('Zonen + Grenzsteuersatz', () => {
    expect(getZoneInfo(10000)).toMatchObject({ zone: 1, grenz: 0 })
    expect(getZoneInfo(105000)).toMatchObject({ zone: 4, grenz: 42, name: 'Spitzensteuersatz' })
    expect(getZoneInfo(300000)).toMatchObject({ zone: 5, grenz: 45 })
  })
})

describe('calcKvPv 2026', () => {
  it('Referenzfall 105.000, kinderlos: BBG gedeckelt', () => {
    const r = calcKvPv(105000, 0, false)
    expect(r.bmgMon).toBe(5812.5) // BBG-Deckel
    expect(r.gesJahr).toBe(14989) // Rechenannahme: 14,0% + 3,29% KV, 4,20% PV kinderlos
    expect(Math.round(r.gesMon)).toBe(1249)
  })
  it('Pflegesatz sinkt mit Kinderzahl', () => {
    expect(pvBeitragssatz(0)).toBe(4.2)
    expect(pvBeitragssatz(1)).toBe(3.6)
    expect(pvBeitragssatz(5)).toBe(2.6)
    expect(calcKvPv(105000, 3, false).pvMon).toBeLessThan(calcKvPv(105000, 0, false).pvMon)
  })
  it('Mindest-Bemessungsgrundlage greift bei kleinem Einkommen', () => {
    expect(calcKvPv(5000, 0, false).bmgMon).toBe(1318.33)
  })
})

describe('computeEU (High-Level, spiegelt renderRuecklagen)', () => {
  it('Referenzfall 105.000 deckt sich mit dem Isolat-Render', () => {
    const r = computeEU({ gewinn: 105000, hebesatz: 410, verheiratet: false, kiStSatz: 9, soliOn: true, gewStOn: true, kinder: 0 })
    expect(r.est).toBe(32964)
    expect(r.gewSt).toBe(11552)
    expect(r.soli).toBe(1501)
    expect(r.kiSt).toBe(2967)
    expect(r.ertragSteuer).toBe(48984)
    expect(r.nettoJahr).toBe(56016)
    expect(r.nettoMon).toBe(4668)
    expect(r.zone.grenz).toBe(42)
    expect(r.kv.gesJahr).toBe(14989)
  })
  it('Gewinn 0 -> alles 0, Netto 0', () => {
    const r = computeEU({ gewinn: 0, hebesatz: 410, verheiratet: false, kiStSatz: 9, soliOn: true, gewStOn: true, kinder: 0 })
    expect(r.ertragSteuer).toBe(0)
    expect(r.nettoMon).toBe(0)
  })
})

describe('computeGmbH (High-Level, spiegelt renderRuecklagenGmbH)', () => {
  const ref = { gewinn: 105000, hebesatz: 410, gfGehalt: 45000, verheiratet: false, kiStSatz: 9, soliOn: true, kinder: 0 }
  it('Koerperschaftsebene auf gmbhGewinn = Gewinn - GF-Gehalt', () => {
    const r = computeGmbH(ref)
    expect(r.gmbhGewinn).toBe(60000)
    expect(r.kst).toBe(9000) // 15%
    expect(r.soliKst).toBe(495) // 5,5% auf KSt (soliOn)
    expect(r.gewSt).toBe(8610) // 3,5% x 410, OHNE Freibetrag
    expect(r.corpTax).toBe(18105)
  })
  it('GF-Gehalt traegt eigene ESt; Struktur stimmig', () => {
    const r = computeGmbH(ref)
    expect(r.gfEst.est).toBe(calcESt(45000))
    expect(r.totalTax).toBe(r.corpTax + r.gfEst.total)
    expect(r.gfNetto).toBe(45000 - r.gfEst.total)
    expect(r.gfNettoMon).toBe(Math.round(r.gfNetto / 12))
  })
  it('soliKst respektiert soliOn; GewSt faellt immer an (kein Freibetrag/Schalter)', () => {
    expect(computeGmbH({ ...ref, soliOn: false }).soliKst).toBe(0)
    expect(computeGmbH({ ...ref, gfGehalt: 0 }).gewSt).toBeGreaterThan(0) // voller Gewinn in der GmbH
  })
  it('Zone + KV beziehen sich auf das GF-GEHALT, nicht den Gewinn', () => {
    const r = computeGmbH(ref)
    expect(r.zone).toEqual(getZoneInfo(45000))
    expect(r.kv).toEqual(calcKvPv(45000, 0, false))
  })
})

describe('computeUmsatz - byte-treu zu renderUmsatzRechner (netto-Modus)', () => {
  it('Referenz 200k Umsatz / 60k Ausgaben / 19% / 100% Vorsteuer', () => {
    const r = computeUmsatz({ umsatz: 200000, ausgaben: 60000, ustSatz: 19, vstQuote: 1 })
    expect(r.gewinn).toBe(140000)
    expect(r.ustKollektiert).toBe(38000) // round(200000*19/100)
    expect(r.vorsteuer).toBe(11400) // round(60000*1*19/100)
    expect(r.ustNetto).toBe(26600) // 38000 - 11400
    expect(r.ustMon).toBe(2217) // round(26600/12) = round(2216,67)
  })
  it('halbe Vorsteuerquote senkt den Abzug, erhoeht die Zahllast', () => {
    const r = computeUmsatz({ umsatz: 200000, ausgaben: 60000, ustSatz: 19, vstQuote: 0.5 })
    expect(r.vorsteuer).toBe(5700) // round(60000*0,5*19/100)
    expect(r.ustNetto).toBe(32300)
    expect(r.ustMon).toBe(2692) // round(32300/12)
  })
  it('ermaessigter Satz 7%', () => {
    const r = computeUmsatz({ umsatz: 100000, ausgaben: 40000, ustSatz: 7, vstQuote: 1 })
    expect(r.gewinn).toBe(60000)
    expect(r.ustKollektiert).toBe(7000)
    expect(r.vorsteuer).toBe(2800)
    expect(r.ustNetto).toBe(4200)
    expect(r.ustMon).toBe(350)
  })
  it('negativer Gewinn bleibt negativ (Box-Anzeige); Zahllast unter Vorsteuer-Ueberhang = 0', () => {
    const r = computeUmsatz({ umsatz: 50000, ausgaben: 80000, ustSatz: 19, vstQuote: 1 })
    expect(r.gewinn).toBe(-30000) // umsatz - ausgaben, NICHT geklemmt
    expect(r.ustNetto).toBe(0) // max(0, 9500 - 15200)
    expect(r.ustMon).toBe(0)
  })
  it('kein Umsatz -> alles 0', () => {
    const r = computeUmsatz({ umsatz: 0, ausgaben: 0, ustSatz: 19, vstQuote: 1 })
    expect(r).toMatchObject({ gewinn: 0, ustKollektiert: 0, vorsteuer: 0, ustNetto: 0, ustMon: 0 })
  })
})

describe('estimateUstMon - byte-treu zur USt-Auto-Schaetzung (renderRuecklagen)', () => {
  it('Faustformel round(gewinn * ustSatz/100 / 12)', () => {
    expect(estimateUstMon(105000, 19)).toBe(1663) // round(19950/12) = round(1662,5)
    expect(estimateUstMon(105000, 7)).toBe(613) // round(7350/12) = round(612,5)
    expect(estimateUstMon(60000, 19)).toBe(950) // round(11400/12)
  })
  it('gewinn <= 0 -> 0 (keine Schaetzung)', () => {
    expect(estimateUstMon(0, 19)).toBe(0)
    expect(estimateUstMon(-5000, 19)).toBe(0)
  })
})

describe('Splitting bei Tarifzone und Grenzsatz', () => {
  // Handrechnung § 32a Abs. 5 EStG: Zone und Grenzsatz am halben Einkommen ablesen.
  // 105.000 verheiratet -> 52.500: z = (52.500 - 17.799) / 10.000 = 3,4701;
  // Grenzsatz = (2 * 173,10 * 3,4701 + 2.397) / 100 = 35,98 % -> Anzeige 36,0 (Zone 3).
  it('EU: 105.000 verheiratet zeigt Zone 3 / 36 %, ledig Zone 4 / 42 %', () => {
    const basis = { gewinn: 105000, hebesatz: 410, kiStSatz: 0, soliOn: true, gewStOn: true, kinder: 2 }
    const ledig = computeEU({ ...basis, verheiratet: false })
    const verheiratet = computeEU({ ...basis, verheiratet: true })
    expect(ledig.zone.zone).toBe(4)
    expect(ledig.grenzsatz).toBe(42)
    expect(verheiratet.zone).toEqual({ zone: 3, name: 'Obere Progression', grenz: 36 })
    expect(verheiratet.grenzsatz).toBe(36)
    expect(verheiratet.est).toBe(calcEStMitSplitting(105000, true))
  })
  // GF-Gehalt 80.000 verheiratet -> 40.000: z = 2,2201; (2 * 173,10 * 2,2201 + 2.397) / 100 = 31,66 -> 31,7.
  it('GmbH: GF-Gehalt 80.000 verheiratet zeigt Zone 3 / 31,7 %', () => {
    const r = computeGmbH({ gewinn: 150000, hebesatz: 410, gfGehalt: 80000, verheiratet: true, kiStSatz: 0, soliOn: true, kinder: 0 })
    expect(r.zone).toEqual({ zone: 3, name: 'Obere Progression', grenz: 31.7 })
    expect(computeGmbH({ gewinn: 150000, hebesatz: 410, gfGehalt: 80000, verheiratet: false, kiStSatz: 0, soliOn: true, kinder: 0 }).zone.zone).toBe(4)
  })
})
