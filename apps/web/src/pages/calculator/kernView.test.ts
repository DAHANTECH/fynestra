import { describe, it, expect } from 'vitest'
import {
  computeEU, computeGmbH, computeUmsatz, estimateUstMon, getZoneInfo, calcKvPv,
  calcBenoetigterGewinnFuerNetto, calcBenoetigtesGfBruttoFuerNetto, calcGFEst, calcNettoNachSteuern,
} from '@/lib/tax/estimate2026'
import { fmt, fmtM, fmtPct } from './format'
import {
  kernResult, buildKernView, buildUmsatzView, effHebesatz, effVstQuote, effectiveGewinn,
  reverseResult, WUNSCH_NETTO_MIN, nettoUmsatz, gfSweetSpot, bilanzInfo, sparrateView,
  BILANZ_SCHWELLE_EU, HEBESATZ_STAEDTE, type KernInput,
} from './kernView'

// Anker: EU-Referenzfall 105.000 (ledig, Hebesatz 410, KiSt 9%, Soli+GewSt an) deckt sich
// mit dem Isolat-Render (ertragSteuer 48.984, nettoMon 4.668). GmbH-Referenz: GF-Gehalt
// 45.000 -> corpTax 18.105 (thesauriert). Die kernView-Projektion darf NUR Anzeige-Transforms
// (max(0,..), /12, Leer-Regel, USt-Zusammenfuehrung, Formatierung) auf die bereits bewiesene
// Engine anwenden. B2 Slice 2: ohne Umsatz greift die USt-Auto-Schaetzung (ustSatz 19% Default),
// die Headline-Ruecklage ist daher GESAMT inkl. USt (= Oracle rlTotalMonthly).

const EU_REF: KernInput = {
  gewinn: 105000, hebesatz: 410, rechtsform: 'eu', gfGehalt: 0,
  verheiratet: false, kinder: 0, kiStSatz: 9, soliOn: true, gewStOn: true,
  umsatz: 0, ausgaben: 0, ustSatz: 19, vstQuote: 100, bnMode: 'netto', ustManual: 0,
}
const GMBH_REF: KernInput = {
  gewinn: 105000, hebesatz: 410, rechtsform: 'gmbh', gfGehalt: 45000,
  verheiratet: false, kinder: 0, kiStSatz: 9, soliOn: true, gewStOn: true,
  umsatz: 0, ausgaben: 0, ustSatz: 19, vstQuote: 100, bnMode: 'netto', ustManual: 0,
}
// USt-Auto-Schaetzung im Referenzfall (Gewinn 105k, 19%): round(105000*0,19/12) = 1.663 /Mon.
const UST_REF_MON = estimateUstMon(105000, 19)
const NBSP = ' '

describe('format - byte-treu zum Isolat (fmt/fmtM/fmtPct)', () => {
  it('fmt: Tausenderpunkt + geschütztes Leerzeichen + Euro', () => {
    expect(fmt(48984)).toBe(`48.984${NBSP}€`)
    expect(fmt(0)).toBe(`0${NBSP}€`)
    expect(fmt(1234.6)).toBe(`1.235${NBSP}€`) // Math.round
  })
  it('fmtM: Monats-Suffix', () => {
    expect(fmtM(4082)).toBe(`4.082${NBSP}€/Mon`)
  })
  it('fmtPct: eine Nachkommastelle, Komma statt Punkt', () => {
    expect(fmtPct(42)).toBe(`42,0${NBSP}%`)
    expect(fmtPct(0)).toBe(`0,0${NBSP}%`)
    expect(fmtPct(46.7)).toBe(`46,7${NBSP}%`)
  })
})

describe('kernResult EU - reine Anzeige-Transforms auf computeEU', () => {
  const eng = computeEU({ gewinn: 105000, hebesatz: 410, verheiratet: false, kiStSatz: 9, soliOn: true, gewStOn: true, kinder: 0 })
  const res = kernResult(EU_REF)
  it('übernimmt die Engine-Steuerwerte unverändert', () => {
    if (res.mode !== 'eu') throw new Error('EU erwartet')
    expect(res.est).toBe(eng.est)
    expect(res.gewSt).toBe(eng.gewSt)
    expect(res.soli).toBe(eng.soli)
    expect(res.kiSt).toBe(eng.kiSt)
    expect(res.ertragSteuer).toBe(48984)
  })
  it('Gesamt-Rücklage inkl. USt-Auto-Schätzung = round((ertragSteuer + ustY)/12); Netto USt-frei', () => {
    if (res.mode !== 'eu') throw new Error('EU erwartet')
    expect(res.ust.mon).toBe(UST_REF_MON) // 1663 (Auto-Schätzung, kein Umsatz)
    expect(res.ust.auto).toBe(true)
    expect(res.monatsRuecklage).toBe(Math.round((48984 + UST_REF_MON * 12) / 12)) // 5745
    expect(res.nettoMon).toBe(Math.max(0, eng.nettoMon)) // 4668 (USt zählt nicht gegen Netto)
    expect(res.nettoEmpty).toBe(false)
  })
  it('Zone + effektive Quote + KV (auf den Gewinn bezogen)', () => {
    if (res.mode !== 'eu') throw new Error('EU erwartet')
    expect(res.zone.grenz).toBe(42)
    expect(res.zone.effRate).toBeCloseTo((48984 / 105000) * 100, 6)
    expect(res.kv.gesJahr).toBe(14989)
    expect(Math.round(res.kv.gesMon)).toBe(1249)
  })
})

describe('kernResult GmbH - Transforms auf computeGmbH', () => {
  const eng = computeGmbH({ gewinn: 105000, hebesatz: 410, gfGehalt: 45000, verheiratet: false, kiStSatz: 9, soliOn: true, kinder: 0 })
  const res = kernResult(GMBH_REF)
  it('Körperschaftsebene unverändert; Monatsrücklage = round((corpTax+GF-ESt+ustY)/12)', () => {
    if (res.mode !== 'gmbh') throw new Error('GmbH erwartet')
    expect(res.gmbhGewinn).toBe(60000)
    expect(res.corpTax).toBe(18105)
    expect(res.gfEst.total).toBe(eng.gfEst.total)
    expect(res.ust.mon).toBe(UST_REF_MON) // USt-Schätzung auf den GESAMT-Gewinn, nicht gmbhGewinn
    expect(res.monatsRuecklage).toBe(Math.round((eng.corpTax + eng.gfEst.total + UST_REF_MON * 12) / 12))
  })
  it('GF-Netto = max(0, engine.gfNettoMon); Zone + KV auf das GF-Gehalt', () => {
    if (res.mode !== 'gmbh') throw new Error('GmbH erwartet')
    expect(res.gfNettoMon).toBe(Math.max(0, eng.gfNettoMon))
    expect(res.zone).toMatchObject({ zone: getZoneInfo(45000).zone, grenz: getZoneInfo(45000).grenz })
    expect(res.kv.gesJahr).toBe(calcKvPv(45000, 0, false).gesJahr)
    expect(res.showKv).toBe(true)
  })
})

describe('kernResult - Schalter + Edge Cases', () => {
  it('EU GewSt aus -> gewSt 0', () => {
    const res = kernResult({ ...EU_REF, gewStOn: false })
    if (res.mode !== 'eu') throw new Error('EU erwartet')
    expect(res.gewSt).toBe(0)
  })
  it('EU Gewinn 0 -> hasResult false, alles 0, nettoEmpty', () => {
    const res = kernResult({ ...EU_REF, gewinn: 0 })
    if (res.mode !== 'eu') throw new Error('EU erwartet')
    expect(res.hasResult).toBe(false)
    expect(res.ertragSteuer).toBe(0)
    expect(res.monatsRuecklage).toBe(0)
    expect(res.nettoEmpty).toBe(true)
  })
  it('GmbH GF-Gehalt 0 -> showKv false, GF-Netto leer, voller Gewinn in der GmbH', () => {
    const res = kernResult({ ...GMBH_REF, gfGehalt: 0 })
    if (res.mode !== 'gmbh') throw new Error('GmbH erwartet')
    expect(res.showKv).toBe(false)
    expect(res.nettoEmpty).toBe(true)
    expect(res.gmbhGewinn).toBe(105000)
    expect(res.gfEst.total).toBe(0)
  })
  // Codex-P2: GmbH mit GF-Gehalt aber ohne Gewinn trägt echte GF-ESt/Rücklage - nicht verstecken.
  it('GmbH Gewinn 0 + GF-Gehalt 45.000 -> hasResult true, echte GF-ESt/Rücklage', () => {
    const res = kernResult({ ...GMBH_REF, gewinn: 0, gfGehalt: 45000 })
    if (res.mode !== 'gmbh') throw new Error('GmbH erwartet')
    expect(res.hasResult).toBe(true)
    expect(res.gmbhGewinn).toBe(0)
    expect(res.corpTax).toBe(0)
    expect(res.gfEst.total).toBeGreaterThan(0)
    expect(res.monatsRuecklage).toBe(Math.round(res.gfEst.total / 12))
    const v = buildKernView({ ...GMBH_REF, gewinn: 0, gfGehalt: 45000 })
    expect(v.hasResult).toBe(true)
    expect(v.ruecklageStr).not.toBe('-')
    // GKV & Steuerzone IMMER sichtbar (Fachregel): die View zeigt die echten
    // Zone-/KV-Werte auch bei gewinn=0 (Zone des GF-Gehalts; KV-Mindestbeitrag), nicht
    // mehr den Oracle-Platzhalter. Die kernResult-Ebene (res.showKv) bleibt unverändert.
    expect(v.showZone).toBe(true)
    expect(v.showKv).toBe(true)
  })
})

// Codex-P1: leerer/0-Hebesatz fällt byte-treu zu renderRuecklagen auf 438% zurück.
describe('effHebesatz - Fallback 438 (byte-treu zum Oracle)', () => {
  it('0 / leer -> 438, sonst unverändert', () => {
    expect(effHebesatz(0)).toBe(438)
    expect(effHebesatz(410)).toBe(410)
  })
  it('EU: Hebesatz 0 rechnet mit 438 (nicht 0 -> keine zu niedrige GewSt)', () => {
    const res = kernResult({ ...EU_REF, hebesatz: 0 })
    if (res.mode !== 'eu') throw new Error('EU erwartet')
    expect(res.gewSt).toBe(computeEU({ gewinn: 105000, hebesatz: 438, verheiratet: false, kiStSatz: 9, soliOn: true, gewStOn: true, kinder: 0 }).gewSt)
    expect(res.gewSt).toBeGreaterThan(0)
    expect(buildKernView({ ...EU_REF, hebesatz: 0 }).cards.find((c) => c.key === 'gewst')!.sub).toContain('Hebesatz 438%')
  })
  it('GmbH: Hebesatz 0 rechnet mit 438', () => {
    const res = kernResult({ ...GMBH_REF, hebesatz: 0 })
    if (res.mode !== 'gmbh') throw new Error('GmbH erwartet')
    expect(res.gewSt).toBe(computeGmbH({ gewinn: 105000, hebesatz: 438, gfGehalt: 45000, verheiratet: false, kiStSatz: 9, soliOn: true, kinder: 0 }).gewSt)
  })
})

describe('buildKernView - formatierte, render-fertige Sicht', () => {
  it('EU-Referenz: Headline inkl. USt + USt zuerst, dann 4 Ertragsteuer-Karten', () => {
    const v = buildKernView(EU_REF)
    expect(v.ruecklageStr).toBe(`5.745${NBSP}€/Mon`) // inkl. USt-Auto-Schätzung
    expect(v.ruecklageHint).toBe('ESt + GewSt + Soli + KiSt + USt')
    expect(v.nettoStr).toBe(`4.668${NBSP}€/Mon`)
    expect(v.nettoLabel).toBe('Netto verfügbar / Monat')
    const keys = v.cards.map((c) => c.key)
    expect(keys).toEqual(['ust', 'est', 'gewst', 'soli', 'kist'])
    const ust = v.cards.find((c) => c.key === 'ust')!
    expect(ust.monStr).toBe(`${UST_REF_MON.toLocaleString('de-DE')}${NBSP}€/Mon`)
    const est = v.cards.find((c) => c.key === 'est')!
    expect(est.yearStr).toBe(`32.964${NBSP}€`)
  })
  it('EU: USt-Schätz-Warnhinweis sichtbar ohne Umsatz', () => {
    const v = buildKernView(EU_REF)
    expect(v.ustHint).toContain('Schätzung')
    expect(v.ustHint).toContain('19%')
  })
  it('EU: Soli/GewSt aus + KiSt keine -> USt + ESt-Karte', () => {
    const v = buildKernView({ ...EU_REF, soliOn: false, gewStOn: false, kiStSatz: 0 })
    expect(v.cards.map((c) => c.key)).toEqual(['ust', 'est'])
  })
  it('EU: KiSt-Karte hängt an Mitgliedschaft, nicht am Betrag (gewinn<GFB -> KiSt 0 sichtbar)', () => {
    const v = buildKernView({ ...EU_REF, gewinn: 10000, kiStSatz: 9 }) // unter GFB -> est=0, kiSt=0
    const kist = v.cards.find((c) => c.key === 'kist')
    expect(kist).toBeDefined()
    expect(kist!.yearStr).toBe(fmt(0))
  })
  it('EU Gewinn 0 -> Platzhalter "-" + hasResult false', () => {
    const v = buildKernView({ ...EU_REF, gewinn: 0 })
    expect(v.hasResult).toBe(false)
    expect(v.ruecklageStr).toBe('-')
    expect(v.nettoStr).toBe('-')
  })
  it('GmbH-Referenz: USt + Corp.- + GF-ESt-Karten, GF-Netto-Label, KV sichtbar', () => {
    const v = buildKernView(GMBH_REF)
    expect(v.nettoLabel).toBe('GF Netto / Monat')
    expect(v.ruecklageHint).toBe('Corp. Steuern + GF-ESt + USt')
    const keys = v.cards.map((c) => c.key)
    expect(keys).toEqual(['ust', 'kst', 'gewst', 'solikst', 'gfest'])
    expect(v.showKv).toBe(true)
    const corp = v.cards.find((c) => c.key === 'kst')!
    expect(corp.yearStr).toBe(fmt(9000))
  })
  it('GmbH Soli aus -> keine Soli-auf-KSt-Karte (USt bleibt erste Karte)', () => {
    const v = buildKernView({ ...GMBH_REF, soliOn: false })
    expect(v.cards.map((c) => c.key)).toEqual(['ust', 'kst', 'gewst', 'gfest'])
  })
})

describe('P5 - Chips/Balken-Projektion (monVal/barPct/ruecklageVal, reine Anzeige)', () => {
  it('ruecklageVal = monatsRuecklage (Zahl, 0 ohne Ergebnis)', () => {
    expect(buildKernView(EU_REF).ruecklageVal).toBe(kernResult(EU_REF).monatsRuecklage)
    expect(buildKernView({ ...EU_REF, gewinn: 0 }).ruecklageVal).toBe(0)
  })

  it('Karten-monVal = round(Jahresbetrag/12) bzw. ust.mon (eine Wahrheit mit monStr)', () => {
    const v = buildKernView(EU_REF)
    const res = kernResult(EU_REF)
    if (res.mode !== 'eu') throw new Error('EU erwartet')
    expect(v.cards.find((c) => c.key === 'ust')!.monVal).toBe(res.ust.mon)
    expect(v.cards.find((c) => c.key === 'est')!.monVal).toBe(Math.round(res.est / 12))
    // monVal deckt sich mit dem gerenderten monStr (fmtM).
    const est = v.cards.find((c) => c.key === 'est')!
    expect(est.monStr).toBe(fmtM(est.monVal))
  })

  it('manuelle USt ist eine Datenquelle fuer USt-Karte und Gesamtruecklage, solange Umsatz inaktiv ist', () => {
    const input: KernInput = { ...EU_REF, ustManual: 1250 }
    const res = kernResult(input)
    if (res.mode !== 'eu') throw new Error('EU erwartet')
    expect(res.ust.mon).toBe(1250)
    expect(res.ust.year).toBe(15000)
    expect(res.ust.auto).toBe(false)
    expect(res.monatsRuecklage).toBe(Math.round((res.ertragSteuer + 15000) / 12))
    const v = buildKernView(input)
    const ustCard = v.cards.find((c) => c.key === 'ust')!
    expect(ustCard.monVal).toBe(1250)
    expect(ustCard.monStr).toBe(fmtM(1250))
    expect(ustCard.yearStr).toBe(fmt(15000))
    expect(v.ruecklageStr).toBe(fmtM(res.monatsRuecklage))
  })

  it('barPct = Anteil an der Summe der Karten-monVal, summiert ~100%', () => {
    const v = buildKernView(EU_REF)
    const total = v.cards.reduce((s, c) => s + c.monVal, 0)
    for (const c of v.cards) {
      expect(c.barPct).toBeCloseTo((c.monVal / total) * 100, 6)
    }
    expect(v.cards.reduce((s, c) => s + c.barPct, 0)).toBeCloseTo(100, 6)
    // jeder Anteil im gueltigen Bereich [0, 100]
    for (const c of v.cards) expect(c.barPct).toBeGreaterThanOrEqual(0)
    for (const c of v.cards) expect(c.barPct).toBeLessThanOrEqual(100)
  })

  it('GmbH: barPct ebenfalls konsistent + summiert ~100%', () => {
    const v = buildKernView(GMBH_REF)
    const total = v.cards.reduce((s, c) => s + c.monVal, 0)
    expect(v.cards.reduce((s, c) => s + c.barPct, 0)).toBeCloseTo(100, 6)
    expect(v.cards.every((c) => c.barPct === (c.monVal / total) * 100)).toBe(true)
  })

  it('Summe der monVal = 0 (Gewinn 0) -> alle barPct = 0, kein NaN', () => {
    const v = buildKernView({ ...EU_REF, gewinn: 0, ustSatz: 19 })
    // USt-Karte existiert immer, traegt hier aber 0; ohne Gewinn keine weiteren Karten.
    expect(v.cards.reduce((s, c) => s + c.monVal, 0)).toBe(0)
    for (const c of v.cards) expect(c.barPct).toBe(0)
    expect(v.ruecklageVal).toBe(0)
  })
})

describe('Umsatz-Sektion (B2 Slice 2) - Gewinn-Sync + USt aus dem Umsatz-Rechner', () => {
  // 200k Umsatz / 60k Ausgaben / 19% / 100% Vorsteuer -> Gewinn 140k, USt-Zahllast 2.217/Mon.
  const UMSATZ_EU: KernInput = { ...EU_REF, gewinn: 999999 /* wird ignoriert */, umsatz: 200000, ausgaben: 60000, ustSatz: 19, vstQuote: 100 }

  it('aktiver Umsatz-Rechner leitet den Gewinn ab und ignoriert input.gewinn (eine Wahrheit)', () => {
    expect(effectiveGewinn(UMSATZ_EU)).toBe(140000)
    const res = kernResult(UMSATZ_EU)
    if (res.mode !== 'eu') throw new Error('EU erwartet')
    const eng = computeEU({ gewinn: 140000, hebesatz: 410, verheiratet: false, kiStSatz: 9, soliOn: true, gewStOn: true, kinder: 0 })
    expect(res.ertragSteuer).toBe(eng.ertragSteuer)
  })
  it('USt aus computeUmsatz (NICHT Auto-Schätzung); Headline inkl. dieser USt', () => {
    const res = kernResult(UMSATZ_EU)
    const box = computeUmsatz({ umsatz: 200000, ausgaben: 60000, ustSatz: 19, vstQuote: 1 })
    expect(res.ust.mon).toBe(box.ustMon) // 2217
    expect(res.ust.auto).toBe(false) // exakter Wert, kein Schätz-Hinweis
    if (res.mode !== 'eu') throw new Error('EU erwartet')
    expect(res.monatsRuecklage).toBe(Math.round((res.ertragSteuer + box.ustMon * 12) / 12))
    expect(buildKernView(UMSATZ_EU).ustHint).toBe('') // kein Warnhinweis bei exaktem Umsatz
  })
  it('Umsatz-Rechner hat Vorrang vor manuellem USt-Wert', () => {
    const input: KernInput = { ...UMSATZ_EU, ustManual: 9999 }
    const res = kernResult(input)
    const box = computeUmsatz({ umsatz: 200000, ausgaben: 60000, ustSatz: 19, vstQuote: 1 })
    expect(res.ust.mon).toBe(box.ustMon)
    expect(res.ust.mon).not.toBe(9999)
    expect(buildKernView(input).cards.find((c) => c.key === 'ust')!.monVal).toBe(box.ustMon)
  })
  it('buildUmsatzView spiegelt die Box-Werte (byte-treu zu rlUmsatzResult)', () => {
    const v = buildUmsatzView(UMSATZ_EU)
    expect(v.aktiv).toBe(true)
    expect(v.gewinnStr).toBe(fmt(140000))
    expect(v.ustKollektiertStr).toBe(fmt(38000))
    expect(v.vorsteuerStr).toBe(fmt(11400))
    expect(v.ustNettoStr).toBe(fmt(26600))
    expect(v.ustMonStr).toBe(fmtM(2217))
  })
  it('negativer Roh-Gewinn ohne Zahllast (vstQuote 100): Box zeigt negativ, kein Ergebnis', () => {
    const input: KernInput = { ...EU_REF, umsatz: 50000, ausgaben: 80000, vstQuote: 100 }
    expect(buildUmsatzView(input).gewinnStr).toBe(fmt(-30000))
    expect(effectiveGewinn(input)).toBe(0) // max(0, umsatz-ausgaben)
    expect(kernResult(input).ust.mon).toBe(0) // Vorsteuer-Überhang -> Zahllast 0
    expect(kernResult(input).hasResult).toBe(false) // nichts zurückzulegen -> Platzhalter
  })
  // Codex-P1: positive USt-Zahllast trotz 0 Gewinn (umsatz<ausgaben + vstQuote<100) darf NICHT
  // versteckt werden - das Oracle rendert sie (rlTotalMonthly > 0).
  it('positive USt trotz 0 Gewinn (vstQuote<100): Ergebnis + USt-Karte sichtbar', () => {
    const input: KernInput = { ...EU_REF, umsatz: 50000, ausgaben: 80000, ustSatz: 19, vstQuote: 50 }
    const res = kernResult(input)
    expect(effectiveGewinn(input)).toBe(0)
    expect(res.ust.mon).toBe(158) // max(0, 9500 - 7600)=1900 -> round(1900/12)
    expect(res.hasResult).toBe(true) // sichtbar machen (nicht '-')
    expect(res.monatsRuecklage).toBe(158) // round((0 + 1896)/12)
    const v = buildKernView(input)
    expect(v.ruecklageStr).toBe(fmtM(158))
    expect(v.cards.find((c) => c.key === 'ust')!.monStr).toBe(fmtM(158))
    // GKV & Steuerzone IMMER sichtbar (Fachregel): echte Zone-1-/Mindest-KV-Werte
    // auch bei gewinn=0, nicht mehr der Oracle-Platzhalter.
    expect(v.showKv).toBe(true)
    expect(v.showZone).toBe(true)
  })
  it('effVstQuote: 0 / leer fällt byte-treu auf 0,5 zurück (Oracle-Quirk), sonst pct/100', () => {
    expect(effVstQuote(100)).toBe(1)
    expect(effVstQuote(50)).toBe(0.5)
    expect(effVstQuote(0)).toBe(0.5) // 0/100 || 0.5
    expect(effVstQuote(NaN)).toBe(0.5)
  })
  it('GmbH: USt-Schätzung auf den GESAMT-Gewinn, in der Headline inkl.', () => {
    const res = kernResult({ ...GMBH_REF, umsatz: 300000, ausgaben: 0, ustSatz: 19, vstQuote: 100 })
    if (res.mode !== 'gmbh') throw new Error('GmbH erwartet')
    const box = computeUmsatz({ umsatz: 300000, ausgaben: 0, ustSatz: 19, vstQuote: 1 })
    expect(res.ust.mon).toBe(box.ustMon)
    expect(res.monatsRuecklage).toBe(Math.round((res.corpTax + res.gfEst.total + box.ustMon * 12) / 12))
  })
})

const REV_ARROW = String.fromCharCode(0x21b3)

describe('reverseResult (Wunsch-Netto -> benoetigter Gewinn/GF-Brutto, B2 Slice 3)', () => {
  it('Gate: Ziel-Netto < 100 €/Mon -> kein Ergebnis, kein Seed, leerer Hint', () => {
    for (const z of [0, 1, 50, WUNSCH_NETTO_MIN - 1]) {
      const r = reverseResult(EU_REF, z)
      expect(r.hasResult).toBe(false)
      expect(r.patch).toEqual({})
      expect(r.hintText).toBe('')
    }
  })

  it('EU ohne Umsatz-Rechner: seedet den Gewinn, Hint = rlRevResult-Text byte-treu', () => {
    const zielMon = 5000
    const r = reverseResult(EU_REF, zielMon)
    const benGewinn = calcBenoetigterGewinnFuerNetto(zielMon * 12, false, 9, true, true, 410)
    const steuern = benGewinn - calcNettoNachSteuern(benGewinn, false, 9, true, true, 410)
    expect(r.hasResult).toBe(true)
    expect(r.patch).toEqual({ gewinn: benGewinn, umsatz: 0 })
    expect(r.hintText).toBe(
      `${REV_ARROW} Ziel-Modus (EU): ${fmtM(Math.round(benGewinn / 12))} Gewinn/Mon benötigt (${fmtPct((steuern / benGewinn) * 100)} Steuern)`,
    )
    // Seed-Konsistenz: das nach dem Seed angezeigte Netto/Mon trifft das Ziel (Bisektion).
    const seeded = kernResult({ ...EU_REF, ...r.patch })
    if (seeded.mode !== 'eu') throw new Error('EU erwartet')
    expect(Math.abs(seeded.nettoMon - zielMon)).toBeLessThanOrEqual(1)
  })

  it('EU mit aktivem Umsatz-Rechner (Ausgaben > 0): rechnet Umsatz = Gewinn + Ausgaben zurueck', () => {
    const zielMon = 4000
    const base: KernInput = { ...EU_REF, ausgaben: 30000 }
    const r = reverseResult(base, zielMon)
    const benGewinn = calcBenoetigterGewinnFuerNetto(zielMon * 12, false, 9, true, true, 410)
    const steuern = benGewinn - calcNettoNachSteuern(benGewinn, false, 9, true, true, 410)
    expect(r.patch).toEqual({ umsatz: benGewinn + 30000, gewinn: benGewinn })
    // Voller String (faengt den /Mon/Mon-Regress): der Umsatz-Hinweis endet auf fmtM (single €/Mon),
    // KEIN doppeltes /Mon (bewusst sauberer als das Oracle).
    expect(r.hintText).toBe(
      `${REV_ARROW} Ziel-Modus (EU): ${fmtM(Math.round(benGewinn / 12))} Gewinn/Mon benötigt (${fmtPct((steuern / benGewinn) * 100)} Steuern), Umsatz: ${fmtM(Math.round((benGewinn + 30000) / 12))}`,
    )
    // effectiveGewinn aus dem geseedeten Umsatz == benGewinn (eine Wahrheit).
    expect(effectiveGewinn({ ...base, ...r.patch })).toBe(benGewinn)
  })

  it('GmbH: seedet das GF-Jahresbrutto, Hint nennt die ESt+Soli-Quote', () => {
    const zielMon = 4000
    const r = reverseResult(GMBH_REF, zielMon)
    const gfBrutto = calcBenoetigtesGfBruttoFuerNetto(zielMon * 12, 9, true, false)
    const gfEst = calcGFEst(gfBrutto, 9, true, false)
    expect(r.patch).toEqual({ gfGehalt: gfBrutto })
    expect(r.hintText).toBe(
      `${REV_ARROW} Ziel-Modus (GmbH): ${fmtM(Math.round(gfBrutto / 12))} GF-Gehalt brutto (${fmtPct((gfEst.total / gfBrutto) * 100)} ESt+Soli)`,
    )
    // Seed-Konsistenz: GF-Netto/Mon nach dem Seed trifft das Ziel.
    const seeded = kernResult({ ...GMBH_REF, ...r.patch })
    if (seeded.mode !== 'gmbh') throw new Error('GmbH erwartet')
    expect(Math.abs(seeded.gfNettoMon - zielMon)).toBeLessThanOrEqual(1)
  })

  it('Hebesatz-Fallback im EU-Reverse: leerer Hebesatz rechnet byte-treu mit 438', () => {
    const zielMon = 3000
    const r0 = reverseResult({ ...EU_REF, hebesatz: 0 }, zielMon)
    const r438 = reverseResult({ ...EU_REF, hebesatz: 438 }, zielMon)
    expect(r0.patch).toEqual(r438.patch)
  })

  it('EU mit vorab gesetztem Umsatz aber ohne Ausgaben: Seed bleibt sichtbar (umsatz -> 0)', () => {
    // Adversarial-Edge: umsatz>0 + ausgaben=0 wuerde sonst via effectiveGewinn den Gewinn-Seed
    // ueberstimmen. reverseResult setzt umsatz auf 0, damit der geseedete Gewinn die Wahrheit ist.
    const zielMon = 6000
    const base: KernInput = { ...EU_REF, umsatz: 200000, ausgaben: 0 }
    const r = reverseResult(base, zielMon)
    const benGewinn = calcBenoetigterGewinnFuerNetto(zielMon * 12, false, 9, true, true, 410)
    expect(r.patch).toEqual({ gewinn: benGewinn, umsatz: 0 })
    expect(effectiveGewinn({ ...base, ...r.patch })).toBe(benGewinn)
  })
})

// ---- P4: Brutto/Netto-Umsatz-Umschalter ----
describe('nettoUmsatz (Brutto->Netto byte-treu)', () => {
  it('netto-Modus: Eingabe ist bereits netto', () => {
    expect(nettoUmsatz({ ...EU_REF, umsatz: 200000, ustSatz: 19, bnMode: 'netto' })).toBe(200000)
  })
  it('brutto-Modus 19%: rechnet die USt heraus (round)', () => {
    // 238.000 brutto / 1,19 = 200.000 netto
    expect(nettoUmsatz({ ...EU_REF, umsatz: 238000, ustSatz: 19, bnMode: 'brutto' })).toBe(200000)
  })
  it('brutto-Modus 7%', () => {
    expect(nettoUmsatz({ ...EU_REF, umsatz: 107000, ustSatz: 7, bnMode: 'brutto' })).toBe(Math.round(107000 / 1.07))
  })
  it('brutto-Modus mit ustSatz 0 faellt auf netto zurueck (kein Div-by-0-Quirk)', () => {
    expect(nettoUmsatz({ ...EU_REF, umsatz: 100000, ustSatz: 0, bnMode: 'brutto' })).toBe(100000)
  })
  it('effectiveGewinn nutzt den Netto-Umsatz im Brutto-Modus', () => {
    // 238.000 brutto -> 200.000 netto, - 60.000 Ausgaben = 140.000 Gewinn
    expect(effectiveGewinn({ ...EU_REF, umsatz: 238000, ausgaben: 60000, ustSatz: 19, bnMode: 'brutto' })).toBe(140000)
  })
  it('buildUmsatzView zeigt den Netto-Umsatz im Brutto-Modus', () => {
    const v = buildUmsatzView({ ...EU_REF, umsatz: 238000, ausgaben: 0, ustSatz: 19, bnMode: 'brutto' })
    expect(v.umsatzStr).toBe(fmt(200000))
  })
})

// ---- P4: Wunsch-Netto-Reverse im Brutto-Modus (Codex-P4-Fix) ----
describe('reverseResult Brutto-Modus seedet bnMode-korrekt', () => {
  it('netto-Modus: Umsatz-Seed = benGewinn + Ausgaben (unveraendert)', () => {
    const base: KernInput = { ...EU_REF, umsatz: 200000, ausgaben: 60000, ustSatz: 19, bnMode: 'netto' }
    const r = reverseResult(base, 5000)
    const benGewinn = calcBenoetigterGewinnFuerNetto(5000 * 12, false, 9, true, true, 410)
    expect(r.patch.umsatz).toBe(benGewinn + 60000)
    // effektiver Gewinn aus dem Seed == benGewinn (eine Wahrheit)
    expect(effectiveGewinn({ ...base, ...r.patch })).toBe(benGewinn)
  })
  it('brutto-Modus: Seed wird mit USt aufgeschlagen -> effGewinn trifft benGewinn (±1)', () => {
    const base: KernInput = { ...EU_REF, umsatz: 238000, ausgaben: 60000, ustSatz: 19, bnMode: 'brutto' }
    const r = reverseResult(base, 5000)
    const benGewinn = calcBenoetigterGewinnFuerNetto(5000 * 12, false, 9, true, true, 410)
    // Seed ist der BRUTTO-Umsatz (groesser als der Netto-Wert)
    expect(r.patch.umsatz!).toBeGreaterThan(benGewinn + 60000)
    // entscheidend: der abgeleitete Gewinn trifft das Ziel (kein erneutes Herausrechnen)
    expect(Math.abs(effectiveGewinn({ ...base, ...r.patch }) - benGewinn)).toBeLessThanOrEqual(1)
  })
})

// ---- P4: GF-Sweet-Spot-Ampel ----
describe('gfSweetSpot (byte-treu rlUpdateSweetSpot)', () => {
  it('<=0 -> neutral ohne Info-Button', () => {
    expect(gfSweetSpot(0)).toEqual({ status: 'neutral', text: 'GF-Jahresgehalt eingeben, um ESt-Zone zu sehen', showInfo: false })
  })
  it('Sweet-Spot-Grenze 36.000 -> gruen', () => {
    expect(gfSweetSpot(36000).status).toBe('green')
    expect(gfSweetSpot(36000).showInfo).toBe(true)
    expect(gfSweetSpot(30000).text).toContain('Gehalt bis 36.000 €/Jahr')
  })
  it('36.001 -> gelb', () => {
    expect(gfSweetSpot(36001).status).toBe('yellow')
  })
  it('60.000 -> gelb, 60.001 -> rot', () => {
    expect(gfSweetSpot(60000).status).toBe('yellow')
    expect(gfSweetSpot(60001).status).toBe('red')
  })
})

// ---- P4: Bilanzierungspflicht ----
describe('bilanzInfo (§141 AO / §238 HGB)', () => {
  it('EU unter 80k -> inaktiv', () => {
    expect(bilanzInfo({ ...EU_REF, gewinn: 79999, umsatz: 0 })).toEqual({ active: false, title: 'Bilanzierungspflicht ab 80.000 EUR Gewinn!', variant: 'eu' })
  })
  it('EU ab 80k -> aktiv', () => {
    expect(bilanzInfo({ ...EU_REF, gewinn: BILANZ_SCHWELLE_EU, umsatz: 0 }).active).toBe(true)
  })
  it('EU-Schwelle nutzt den effektiven Gewinn (Umsatz-Rechner)', () => {
    // Umsatz 150k - Ausgaben 50k = 100k Gewinn >= 80k -> aktiv
    expect(bilanzInfo({ ...EU_REF, umsatz: 150000, ausgaben: 50000 }).active).toBe(true)
  })
  it('GmbH -> immer aktiv mit §238-Titel', () => {
    expect(bilanzInfo({ ...GMBH_REF, gewinn: 0, gfGehalt: 0, umsatz: 0 })).toEqual({ active: true, title: 'GmbH: Immer bilanzierungspflichtig!', variant: 'gmbh' })
  })
})

// ---- P4: Sparquote / Sparrate ----
describe('sparrateView (byte-treu rlCalcSparrate)', () => {
  it('netto<=0 oder sq<=0 -> nicht sichtbar', () => {
    expect(sparrateView(0, 50).show).toBe(false)
    expect(sparrateView(5000, 0).show).toBe(false)
  })
  it('invest = round(netto*sq/100)', () => {
    const v = sparrateView(5000, 50)
    expect(v.investStr).toBe('= 2.500 €/Mon')
    expect(v.hintTone).toBe('amber')
  })
  it('sq>=70 -> gruen', () => {
    expect(sparrateView(5000, 70).hintTone).toBe('green')
  })
  it('sq<50 -> rot', () => {
    expect(sparrateView(5000, 40).hintTone).toBe('red')
  })
})

// ---- P4: Hebesatz-Staedte ----
describe('HEBESATZ_STAEDTE', () => {
  it('enthaelt die Oracle-Optionen inkl. doppeltem 490 (Muenchen/Duesseldorf)', () => {
    expect(HEBESATZ_STAEDTE).toHaveLength(11)
    expect(HEBESATZ_STAEDTE[0]).toEqual({ label: 'Schnitt (438%)', value: 438 })
    expect(HEBESATZ_STAEDTE.filter((s) => s.value === 490)).toHaveLength(2)
  })
})
