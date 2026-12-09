import { describe, it, expect } from 'vitest'
import { computeEU, calcEstGrenzsatzExaktMitSplitting } from '@/lib/tax/estimate2026'
import { fmt, fmtPct } from './format'
import {
  optDiagnose, optScenario, optTipText, optScenarioRows, optScenarioHighlight,
  buildOptView, optParamsFromInput, SCENARIO_EMPTY_HINT, type OptParams, type OptFmt,
} from './optView'
import { DEFAULT_KERN_INPUT, effHebesatz } from './kernView'

// Anker EU-Referenzfall 105.000 (ledig, Hebesatz 410, KiSt 9%, Soli+GewSt an): Gesamt-Ertragsteuer
// 48.984 (byte-treu zum Isolat). Der Optimizer ist reine Projektion darueber + die ungerundete
// Grenzrate (Top-Widget). optView darf NUR die Anzeige-Transforms (Differenzen, Rundung, Texte) auf
// die bereits bewiesene Engine anwenden.
const REF: OptParams = { verheiratet: false, soliOn: true, gewStOn: true, kiStSatz: 9, hebesatz: 410 }
const NATIVE_FMT: OptFmt = { fmt, fmtPct1: fmtPct }

/** Direkte Engine-Referenz fuer die Gesamt-Ertragsteuer (gegenrechnen, dass optScenario nur
 *  Differenzen bildet, keine eigene Mathematik). */
function ref(gewinn: number, p: OptParams): number {
  return computeEU({
    gewinn, hebesatz: effHebesatz(p.hebesatz), verheiratet: p.verheiratet,
    kiStSatz: p.kiStSatz, soliOn: p.soliOn, gewStOn: p.gewStOn, kinder: 0,
  }).ertragSteuer
}

describe('optScenario - reine Projektion ueber computeEU.ertragSteuer', () => {
  it('savedTax = Ertragsteuer(brutto) - Ertragsteuer(brutto-ausgabe)', () => {
    const sc = optScenario(105000, 10000, REF)
    expect(sc.savedTax).toBe(ref(105000, REF) - ref(95000, REF))
    expect(sc.netCost).toBe(10000 - sc.savedTax)
    expect(sc.newGewinn).toBe(95000)
    expect(sc.effPct).toBe(Math.round((sc.savedTax / 10000) * 100))
    expect(sc.hasInput).toBe(true)
  })
  it('effPct ganzzahlig gerundet (byte-treu zum Oracle)', () => {
    const sc = optScenario(80000, 7000, REF)
    expect(Number.isInteger(sc.effPct)).toBe(true)
    expect(sc.effPct).toBe(Math.round((sc.savedTax / 7000) * 100))
  })
  it('ausgabe <= 0: kein Input, effPct 0', () => {
    const sc = optScenario(105000, 0, REF)
    expect(sc.hasInput).toBe(false)
    expect(sc.effPct).toBe(0)
    expect(sc.savedTax).toBe(0) // before == after
    expect(sc.newGewinn).toBe(105000)
  })
  it('ausgabe >= brutto: neuer Gewinn auf 0 geklemmt, savedTax = volle Steuer', () => {
    const sc = optScenario(40000, 50000, REF)
    expect(sc.newGewinn).toBe(0)
    expect(sc.savedTax).toBe(ref(40000, REF) - ref(0, REF))
    expect(sc.savedTax).toBe(ref(40000, REF)) // Ertragsteuer(0) = 0
    expect(sc.netCost).toBe(50000 - sc.savedTax)
  })
  it('Szenario rundet/rechnet NICHTS Eigenes - nur Engine-Differenz', () => {
    for (const g of [13000, 18000, 50000, 69879, 140000, 300000]) {
      for (const a of [1, 5000, 20000, g]) {
        const sc = optScenario(g, a, REF)
        expect(sc.savedTax).toBe(ref(g, REF) - ref(Math.max(g - a, 0), REF))
      }
    }
  })
})

describe('optDiagnose - 3 Tipps byte-treu zu _updateOptimizerTop', () => {
  it('Reihenfolge + Keys: grenz, threshold, tenk', () => {
    const tips = optDiagnose(105000, REF)
    expect(tips.map((t) => t.key)).toEqual(['grenz', 'threshold', 'tenk'])
  })
  it('grenz-Tip: zone-warn ab Grenzrate 42, sonst zone-ok; Wert = ungerundete Top-Widget-Rate', () => {
    const hi = optDiagnose(105000, REF)[0]
    expect(hi.kind).toBe('zone-warn')
    expect(hi.grenzRate).toBe(calcEstGrenzsatzExaktMitSplitting(105000, false))
    const lo = optDiagnose(40000, REF)[0]
    expect(lo.kind).toBe('zone-ok')
    expect(lo.grenzRate).toBe(calcEstGrenzsatzExaktMitSplitting(40000, false))
    expect(lo.grenzRate).toBeLessThan(42)
  })
  it('threshold-Tip: unter spitzX -> Abstand, ab spitzX -> Betrag darueber (ledig 69.879)', () => {
    const below = optDiagnose(50000, REF)[1]
    expect(below.below).toBe(true)
    expect(below.kind).toBe('threshold')
    expect(below.distToSpitz).toBe(69879 - 50000)
    const above = optDiagnose(105000, REF)[1]
    expect(above.below).toBe(false)
    expect(above.kind).toBe('zone-warn')
    expect(above.above42).toBe(105000 - 69879)
  })
  it('threshold-Tip verheiratet: spitzX = 139.758', () => {
    const verh: OptParams = { ...REF, verheiratet: true }
    const below = optDiagnose(100000, verh)[1]
    expect(below.below).toBe(true)
    expect(below.distToSpitz).toBe(139758 - 100000)
    const above = optDiagnose(150000, verh)[1]
    expect(above.below).toBe(false)
    expect(above.above42).toBe(150000 - 139758)
  })
  it('tenk-Tip == Szenario mit 10.000', () => {
    const tenk = optDiagnose(105000, REF)[2]
    const sc = optScenario(105000, 10000, REF)
    expect(tenk.netCost).toBe(sc.netCost)
    expect(tenk.effPct).toBe(sc.effPct)
  })
})

describe('optTipText - Wortlaut byte-treu (native Formatierung)', () => {
  it('grenz zone-warn', () => {
    const tip = optDiagnose(105000, REF)[0]
    expect(optTipText(tip, NATIVE_FMT)).toBe(
      `Du bist in der Spitzensteuerzone (42 %). Jeder weitere Euro Gewinn kostet dich ${fmtPct(tip.grenzRate ?? 0)} Steuern.`,
    )
  })
  it('grenz zone-ok', () => {
    const tip = optDiagnose(40000, REF)[0]
    expect(optTipText(tip, NATIVE_FMT)).toBe(`Grenzrate: ${fmtPct(tip.grenzRate ?? 0)}. Du bist noch unter der 42%-Spitzenzone.`)
  })
  it('threshold below', () => {
    const tip = optDiagnose(50000, REF)[1]
    expect(optTipText(tip, NATIVE_FMT)).toBe(
      `Noch ${fmt(69879 - 50000)} bis zur 42%-Spitzenzone - danach kostet jeder Euro Gewinn 42 Cent Steuern.`,
    )
  })
  it('threshold above', () => {
    const tip = optDiagnose(105000, REF)[1]
    expect(optTipText(tip, NATIVE_FMT)).toBe(
      `${fmt(105000 - 69879)} deines Gewinns werden mit 42 % besteuert. Steuerwirksame Ausgaben lohnen sich besonders.`,
    )
  })
  it('tenk: "10.000 EUR"-Literal == fmt(10000), effPct ganzzahlig + Leerzeichen-%', () => {
    const tip = optDiagnose(105000, REF)[2]
    expect(optTipText(tip, NATIVE_FMT)).toBe(
      `${fmt(10000)} Betriebsausgabe kostet netto nur ${fmt(tip.netCost ?? 0)} (${tip.effPct} % Steuerersparnis).`,
    )
  })
})

describe('optScenarioRows + Highlight', () => {
  it('vier Zeilen mit Vorzeichen-Prefix byte-treu', () => {
    const sc = optScenario(105000, 10000, REF)
    const rows = optScenarioRows(sc, NATIVE_FMT)
    expect(rows.map((r) => r.lbl)).toEqual(['Ausgabe (brutto):', 'Steuerersparnis:', 'Nettokosten:', 'Neuer Gewinn:'])
    expect(rows[0].valStr).toBe(`- ${fmt(sc.ausgabe)}`)
    expect(rows[1].valStr).toBe(`+ ${fmt(sc.savedTax)}`)
    expect(rows[2].valStr).toBe(`= ${fmt(sc.netCost)}`)
    expect(rows[3].valStr).toBe(fmt(sc.newGewinn))
  })
  it('leeres Szenario: keine Zeilen, kein Highlight', () => {
    const sc = optScenario(105000, 0, REF)
    expect(optScenarioRows(sc, NATIVE_FMT)).toEqual([])
    expect(optScenarioHighlight(sc, NATIVE_FMT)).toBe('')
  })
  it('Highlight-Satz byte-treu', () => {
    const sc = optScenario(105000, 10000, REF)
    expect(optScenarioHighlight(sc, NATIVE_FMT)).toBe(
      `Du kaufst ${fmt(sc.ausgabe)} und zahlst effektiv nur ${fmt(sc.netCost)} (${sc.effPct} % Steuerersparnis).`,
    )
  })
})

describe('buildOptView', () => {
  it('brutto <= 0 -> nicht sichtbar (wie verstecktes Oracle-Panel)', () => {
    expect(buildOptView(0, 10000, REF).visible).toBe(false)
    expect(buildOptView(-5, 10000, REF).visible).toBe(false)
  })
  it('brutto > 0 -> 3 Tipps + Szenario-Zeilen + Highlight', () => {
    const v = buildOptView(105000, 10000, REF)
    expect(v.visible).toBe(true)
    expect(v.tips).toHaveLength(3)
    expect(v.scenarioRows).toHaveLength(4)
    expect(v.scenarioEmpty).toBe(false)
    expect(v.scenarioHighlight).toContain('Du kaufst')
  })
  it('brutto > 0, ausgabe 0 -> scenarioEmpty, Hinweis-Konstante', () => {
    const v = buildOptView(105000, 0, REF)
    expect(v.visible).toBe(true)
    expect(v.scenarioEmpty).toBe(true)
    expect(v.scenarioRows).toEqual([])
    expect(SCENARIO_EMPTY_HINT).toBe('Betrag eingeben um Steuerersparnis zu berechnen')
  })
})

describe('optParamsFromInput', () => {
  it('reicht den geteilten Kern-Parameter-Schnitt durch (eine Wahrheit)', () => {
    const p = optParamsFromInput({ ...DEFAULT_KERN_INPUT, verheiratet: true, kiStSatz: 8, hebesatz: 500, soliOn: false, gewStOn: false })
    expect(p).toEqual({ verheiratet: true, soliOn: false, gewStOn: false, kiStSatz: 8, hebesatz: 500 })
  })
})
