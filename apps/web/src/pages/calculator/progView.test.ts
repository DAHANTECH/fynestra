import { describe, it, expect } from 'vitest'
import { computeEU, calcEStMitSplitting, computeGmbhKorp, calcEstGrenzsatzExaktMitSplitting } from '@/lib/tax/estimate2026'
import { fmt, fmtM, fmtPct } from './format'
import {
  progCurve, progDot, progResult, buildProgView, progParamsFromInput,
  progGmbhCurve, progGmbhDot, progGmbhInfo, progGmbhInfoText, buildProgGmbhView,
  progGrenzCurve, progGesamtCurve, progShowGesamt, progSpitzX, progGrenzDot, progGesamtDot,
  progTopLabelSpecs, spreadLabels, buildProgTopView, PROG_TOP_LABEL_OFFSET,
  progGmbhTopCurve, progGmbhTopDot, progGmbhTopResult, gmbhTopResultRows, progGmbhTopInfoText,
  progCompareResult, compareResultRows, progCompareInfo, buildCompareInfoView, compareInfoValStrings,
  flattenGridCells, progZielNettoBrutto, NATIVE_TOP_FMT,
  PROG_MAX_X, PROG_STEPS, PROG_MILESTONES, type ProgParams, type GmbhInfoFmt, type ProgTopLabel,
} from './progView'
import { DEFAULT_KERN_INPUT, type KernInput } from './kernView'

// Anker EU-Referenzfall 105.000 (ledig, Hebesatz 410, KiSt 9%, Soli+GewSt an): deckt sich byte-treu
// mit dem Isolat (ESt 32.964, Gesamt-Ertragsteuer 48.984, Netto 56.016 / 4.668 Mon, effektiver
// Gesamtsatz 46,7%, effektiver ESt-Satz fuer den Dot 31,4%). progView darf NUR die Anzeige-Transforms
// (Kurven-Assembly, max(0,..), /12, Gating, Formatierung) auf die bereits bewiesene Engine anwenden.
const REF: ProgParams = { verheiratet: false, soliOn: true, gewStOn: true, kiStSatz: 9, hebesatz: 410 }

describe('progCurve', () => {
  it('liefert 201 Stuetzstellen mit g = round(i * MAX_X / STEPS)', () => {
    const c = progCurve(false)
    expect(c).toHaveLength(PROG_STEPS + 1)
    expect(c[0].g).toBe(0)
    expect(c[0].estRate).toBe(0) // g=0 -> 0 (byte-treu, keine Division durch 0)
    expect(c[1].g).toBe(1500)
    expect(c[200].g).toBe(PROG_MAX_X)
    for (let i = 0; i <= PROG_STEPS; i++) expect(c[i].g).toBe(Math.round((i * PROG_MAX_X) / PROG_STEPS))
  })

  it('estRate = calcEStMitSplitting(g)/g*100 (reiner ESt-Satz, byte-treu zur Engine)', () => {
    for (const vh of [false, true]) {
      const c = progCurve(vh)
      for (const i of [1, 9, 42, 100, 200]) {
        const g = c[i].g
        expect(c[i].estRate).toBeCloseTo((calcEStMitSplitting(g, vh) / g) * 100, 10)
      }
    }
  })

  it('unter dem Grundfreibetrag ist der ESt-Satz 0', () => {
    const c = progCurve(false)
    const below = c.find((p) => p.g > 0 && p.g < 12348)! // erste Stuetzstelle 1.500 < GFB
    expect(below.estRate).toBe(0)
  })

  it('Splitting (verheiratet) senkt den Satz an einer mittleren Stelle', () => {
    const single = progCurve(false)
    const married = progCurve(true)
    const idx = 40 // g = 60.000
    expect(married[idx].estRate).toBeLessThan(single[idx].estRate)
  })

  it('Milestones sind die ESt-Knicke GFB/Zone2/Spitzensatz', () => {
    expect(PROG_MILESTONES.map((m) => m.x)).toEqual([12348, 17799, 69878])
  })
})

describe('progDot', () => {
  it('null ausserhalb 0 < gewinn <= MAX_X (byte-treu zum Oracle-Gate)', () => {
    expect(progDot(0, false)).toBeNull()
    expect(progDot(-100, false)).toBeNull()
    expect(progDot(PROG_MAX_X + 1, false)).toBeNull()
    expect(progDot(400000, false)).toBeNull()
  })

  it('Rate = reiner ESt-Satz am gewaehlten Gewinn', () => {
    const d = progDot(105000, false)
    expect(d).not.toBeNull()
    expect(d!.rate).toBeCloseTo((32964 / 105000) * 100, 6) // 31,4%
    expect(progDot(PROG_MAX_X, false)).not.toBeNull() // genau am Rand -> Dot vorhanden
  })
})

describe('progResult', () => {
  it('Referenzfall 105.000: ESt/Gesamt/Netto byte-treu', () => {
    const r = progResult(105000, REF)
    expect(r.hasResult).toBe(true)
    expect(r.est).toBe(32964)
    expect(r.gewSt).toBe(11552)
    expect(r.soli).toBe(1501)
    expect(r.kiSt).toBe(2967)
    expect(r.gesamt).toBe(48984)
    expect(r.netto).toBe(56016)
    expect(r.nettoMon).toBe(4668)
    expect(r.effRate).toBeCloseTo((48984 / 105000) * 100, 6)
  })

  it('gesamt/netto deckt sich mit computeEU (kein zweiter Rechenweg)', () => {
    for (const g of [1500, 20000, 70000, 105000, 280000]) {
      const eu = computeEU({ gewinn: g, hebesatz: 410, verheiratet: false, kiStSatz: 9, soliOn: true, gewStOn: true, kinder: 0 })
      const r = progResult(g, REF)
      expect(r.gesamt).toBe(eu.ertragSteuer)
      expect(r.netto).toBe(Math.max(0, g - eu.ertragSteuer))
      expect(r.nettoMon).toBe(Math.round(Math.max(0, g - eu.ertragSteuer) / 12))
    }
  })

  it('Zeilen-Gating folgt dem Oracle (GewSt/Soli/KiSt nur wenn aktiv), Reihenfolge stabil', () => {
    const full = progResult(105000, REF)
    expect(full.rows.map((r) => r.key)).toEqual(['est', 'gewst', 'soli', 'kist', 'gesamt', 'netto'])

    const bare = progResult(105000, { verheiratet: false, soliOn: false, gewStOn: false, kiStSatz: 0, hebesatz: 410 })
    expect(bare.rows.map((r) => r.key)).toEqual(['est', 'gesamt', 'netto'])
    // gesamt = nur ESt, wenn GewSt/Soli/KiSt aus
    expect(bare.gesamt).toBe(bare.est)
  })

  it('hasResult-Gate: gewinn <= 0 -> false', () => {
    expect(progResult(0, REF).hasResult).toBe(false)
    expect(progResult(105000, REF).hasResult).toBe(true)
  })

  it('Hebesatz 0 faellt auf 438 zurueck (GewSt byte-treu)', () => {
    const r0 = progResult(105000, { ...REF, hebesatz: 0 })
    const eu438 = computeEU({ gewinn: 105000, hebesatz: 438, verheiratet: false, kiStSatz: 9, soliOn: true, gewStOn: true, kinder: 0 })
    expect(r0.gewSt).toBe(eu438.gewSt)
  })
})

describe('buildProgView', () => {
  it('Platzhalter bei gewinn <= 0 (kein Panel, kein Dot)', () => {
    const v = buildProgView(0, REF)
    expect(v.hasResult).toBe(false)
    expect(v.title).toBe('Gewinn mit Slider wählen')
    expect(v.rows).toEqual([])
    expect(v.dotPctStr).toBeNull()
  })

  it('Referenzfall: Titel + Zeilen + Dot-Label formatiert via format.ts', () => {
    const v = buildProgView(105000, REF)
    expect(v.hasResult).toBe(true)
    expect(v.title).toBe(`Für ${fmt(105000)} Jahresgewinn:`)
    const byKey = Object.fromEntries(v.rows.map((r) => [r.key, r.valStr]))
    expect(byKey.est).toBe(fmt(32964))
    expect(byKey.gewst).toBe(fmt(11552))
    expect(byKey.soli).toBe(fmt(1501))
    expect(byKey.kist).toBe(fmt(2967))
    expect(byKey.gesamt).toBe(`${fmt(48984)} (${fmtPct((48984 / 105000) * 100)})`)
    expect(byKey.netto).toBe(`${fmt(56016)} (${fmtM(4668)})`)
    // Dot zeigt den reinen ESt-Satz (31,4%), NICHT den Gesamtsatz (46,7%)
    expect(v.dotPctStr).toBe(fmtPct((32964 / 105000) * 100))
    // total-Flag nur fuer Gesamt + Netto
    expect(v.rows.filter((r) => r.total).map((r) => r.key)).toEqual(['gesamt', 'netto'])
  })

  it('Dot-Label null bei gewinn > MAX_X, Panel bleibt sichtbar', () => {
    const v = buildProgView(400000, REF)
    expect(v.hasResult).toBe(true)
    expect(v.dotPctStr).toBeNull()
  })
})

describe('progParamsFromInput', () => {
  it('uebernimmt die geteilten Steuer-Parameter aus dem Kern-Input (eine Wahrheit)', () => {
    const input: KernInput = { ...DEFAULT_KERN_INPUT, verheiratet: true, soliOn: false, gewStOn: false, kiStSatz: 8, hebesatz: 350 }
    expect(progParamsFromInput(input)).toEqual({ verheiratet: true, soliOn: false, gewStOn: false, kiStSatz: 8, hebesatz: 350 })
  })
})

// ---- GmbH-Compare-Linie (B2 Slice 9) ----
describe('progGmbhCurve', () => {
  it('liefert 201 GmbH-Stuetzstellen mit g = round(i * MAX_X / STEPS)', () => {
    const c = progGmbhCurve(REF)
    expect(c).toHaveLength(PROG_STEPS + 1)
    expect(c[0].g).toBe(0)
    expect(c[0].effRate).toBe(0) // g=0 -> 0 (byte-treu, keine Division durch 0)
    expect(c[1].g).toBe(1500)
    expect(c[70].g).toBe(105000)
    expect(c[200].g).toBe(PROG_MAX_X)
  })

  it('effRate = computeGmbhKorp(g, gewStOn, effHebesatz).effRate (byte-treu zur Engine)', () => {
    const c = progGmbhCurve(REF) // hebesatz 410 (kein Fallback noetig)
    for (const i of [1, 40, 70, 140, 200]) {
      const g = c[i].g
      expect(c[i].effRate).toBeCloseTo(computeGmbhKorp(g, true, 410).effRate, 10)
    }
  })

  it('Hebesatz 0 faellt auf 438 zurueck (GewSt byte-treu)', () => {
    const c0 = progGmbhCurve({ ...REF, hebesatz: 0 })
    expect(c0[70].effRate).toBeCloseTo(computeGmbhKorp(105000, true, 438).effRate, 10)
  })

  it('gewStOn=false -> niedrigerer Satz (nur KSt + SoliK, keine GewSt)', () => {
    const mit = progGmbhCurve(REF)
    const ohne = progGmbhCurve({ ...REF, gewStOn: false })
    expect(ohne[70].effRate).toBeLessThan(mit[70].effRate)
  })
})

describe('progGmbhDot', () => {
  it('null ausserhalb 0 < gewinn <= MAX_X (byte-treu zum Oracle-Gate)', () => {
    expect(progGmbhDot(0, REF)).toBeNull()
    expect(progGmbhDot(-100, REF)).toBeNull()
    expect(progGmbhDot(PROG_MAX_X + 1, REF)).toBeNull()
    expect(progGmbhDot(PROG_MAX_X, REF)).not.toBeNull() // genau am Rand -> Dot vorhanden
  })

  it('rate = GmbH-Unternehmenssteuersatz am gewaehlten Gewinn', () => {
    const d = progGmbhDot(105000, REF)
    expect(d).not.toBeNull()
    expect(d!.rate).toBeCloseTo(computeGmbhKorp(105000, true, 410).effRate, 10)
  })
})

describe('progGmbhInfo', () => {
  it('null bei gewinn <= 0 (Oracle blendet das Info-Panel aus)', () => {
    expect(progGmbhInfo(0, REF)).toBeNull()
    expect(progGmbhInfo(-5, REF)).toBeNull()
  })

  it('Referenzfall 105.000: EU/GmbH/Abgeltung byte-treu', () => {
    const info = progGmbhInfo(105000, REF)!
    expect(info.brutto).toBe(105000)
    expect(info.euGesamt).toBe(48984) // = progResult.gesamt (computeEU)
    expect(info.euEffRate).toBeCloseTo((48984 / 105000) * 100, 6)
    expect(info.gmbhGesamt).toBeCloseTo(31684.25, 6)
    expect(info.gmbhEffRate).toBeCloseTo((31684.25 / 105000) * 100, 6)
    expect(info.diff).toBeCloseTo(48984 - 31684.25, 6)
    expect(info.abgeltung).toBeCloseTo((105000 - 31684.25) * 0.26375, 6)
    expect(info.gmbhGesamtMitAbg).toBeCloseTo(31684.25 + (105000 - 31684.25) * 0.26375, 6)
    expect(info.diffMitAusschuettung).toBeCloseTo(48984 - (31684.25 + (105000 - 31684.25) * 0.26375), 6)
    // Bei 105k spart die GmbH bei Vollausschuettung NICHT (EU-Gesamt < GmbH-mit-Abgeltung)
    expect(info.diffMitAusschuettung).toBeLessThan(0)
  })

  it('euGesamt deckt sich mit computeEU (kein zweiter Rechenweg)', () => {
    for (const g of [20000, 70000, 105000, 280000]) {
      const eu = computeEU({ gewinn: g, hebesatz: 410, verheiratet: false, kiStSatz: 9, soliOn: true, gewStOn: true, kinder: 0 })
      expect(progGmbhInfo(g, REF)!.euGesamt).toBe(eu.ertragSteuer)
    }
  })
})

describe('progGmbhInfoText', () => {
  // Mock-Formatter macht die Template-Struktur sichtbar (ohne format.ts-NBSP).
  const F: GmbhInfoFmt = { fmt: (n) => `${Math.round(n)}E`, fmtPct1: (n) => `${n.toFixed(1)}P` }

  it('baut den byte-treuen Info-Satz mit injiziertem Formatter (GmbH-spart-Zweig)', () => {
    const info = progGmbhInfo(105000, REF)!
    const t = progGmbhInfoText(info, F)
    expect(t).toContain(`Bei ${F.fmt(105000)} Gewinn:`)
    expect(t).toContain(`EU zahlt ${F.fmt(info.euGesamt)} (${F.fmtPct1(info.euEffRate)}) Steuern.`)
    expect(t).toContain(`GmbH zahlt auf Unternehmensebene nur ${F.fmt(info.gmbhGesamt)} (${F.fmtPct1(info.gmbhEffRate)}).`)
    expect(t).toContain(`Vorteil GmbH (Unternehmensebene): ${F.fmt(info.diff)}/Jahr.`)
    expect(t).toContain(`Abgeltungsteuer (26,375%) dazu → GmbH gesamt: ${F.fmt(info.gmbhGesamtMitAbg)}`)
    expect(t).toContain(`(GmbH spart ${F.fmt(-info.diffMitAusschuettung)}).`)
    // korrekte Umlaute (Regel 0b), kein ae-Quirk
    expect(t).toContain('Ausschüttung')
    expect(t).toContain('§34a-ähnlich')
    expect(t).not.toContain('Ausschuettung')
  })

  it('EU-spart-Zweig bei kleinem Gewinn (Abgeltung dreht den Vergleich)', () => {
    // Bei kleinem Gewinn ist EU oft guenstiger bei Vollausschuettung -> diffMitAusschuettung > 0.
    const info = progGmbhInfo(30000, REF)!
    const t = progGmbhInfoText(info, F)
    if (info.diffMitAusschuettung > 0) {
      expect(t).toContain(`(EU spart ${F.fmt(info.diffMitAusschuettung)}).`)
    } else {
      expect(t).toContain('GmbH spart')
    }
  })

  it('native Formatierung (format.ts) erzeugt € + NBSP via buildProgGmbhView', () => {
    const v = buildProgGmbhView(105000, REF)
    expect(v.infoText).toContain(`Bei ${fmt(105000)} Gewinn:`)
    expect(v.infoText).toContain(fmtPct((48984 / 105000) * 100)) // "46,7 %"
  })
})

describe('buildProgGmbhView', () => {
  it('liefert Kurve (201), Dot und Info-Text bei Gewinn > 0', () => {
    const v = buildProgGmbhView(105000, REF)
    expect(v.curve).toHaveLength(PROG_STEPS + 1)
    expect(v.dot).not.toBeNull()
    expect(v.dot!.rate).toBeCloseTo(computeGmbhKorp(105000, true, 410).effRate, 10)
    expect(v.infoText).not.toBeNull()
  })

  it('kein Dot/Info bei gewinn <= 0, Kurve bleibt (201 Punkte ab 0)', () => {
    const v = buildProgGmbhView(0, REF)
    expect(v.dot).toBeNull()
    expect(v.infoText).toBeNull()
    expect(v.curve).toHaveLength(PROG_STEPS + 1)
  })
})

// ===========================================================================================
//  Top-Widget eu-Modus (B2 Slice 10): Grenz-/Gesamtlast-Kurve + 42%-Zone + Anti-Kollision
// ===========================================================================================

describe('progGrenzCurve', () => {
  it('201 Stuetzstellen, rate = calcEstGrenzsatzExaktMitSplitting (byte-treu, beide Splitting-Werte)', () => {
    for (const vh of [false, true]) {
      const c = progGrenzCurve(vh)
      expect(c).toHaveLength(PROG_STEPS + 1)
      expect(c[0].g).toBe(0)
      for (let i = 0; i <= PROG_STEPS; i++) {
        const g = Math.round((i * PROG_MAX_X) / PROG_STEPS)
        expect(c[i].g).toBe(g)
        expect(c[i].rate).toBe(calcEstGrenzsatzExaktMitSplitting(g, vh))
      }
    }
  })

  it('Spitzensatz-Zonen: 42% (Zone 4) und 45% (Zone 5) ledig', () => {
    const c = progGrenzCurve(false)
    expect(c.find((pt) => pt.g === 90000)!.rate).toBe(42) // > 69.878
    expect(c[200].rate).toBe(45) // 300.000 > 277.825
  })
})

describe('progGesamtCurve', () => {
  it('201 Stuetzstellen, rate = computeEU.ertragSteuer/g*100 (g=0 -> 0)', () => {
    const c = progGesamtCurve(REF)
    expect(c).toHaveLength(PROG_STEPS + 1)
    expect(c[0].rate).toBe(0)
    const ref = c.find((pt) => pt.g === 105000)!
    const exp = computeEU({ gewinn: 105000, hebesatz: 410, verheiratet: false, kiStSatz: 9, soliOn: true, gewStOn: true, kinder: 0 }).ertragSteuer
    expect(ref.rate).toBeCloseTo((exp / 105000) * 100, 10) // == 46,7% eff Gesamt (REF-Anker)
  })

  it('Hebesatz 0 -> 438-Fallback byte-treu (effHebesatz), GewSt aktiv', () => {
    const heb0 = progGesamtCurve({ ...REF, hebesatz: 0 })
    const heb438 = progGesamtCurve({ ...REF, hebesatz: 438 })
    expect(heb0.find((p) => p.g === 105000)!.rate).toBeCloseTo(heb438.find((p) => p.g === 105000)!.rate, 10)
  })
})

describe('progShowGesamt', () => {
  it('byte-treu zu gewStOn || soliOn || kiStSatz > 0', () => {
    expect(progShowGesamt({ verheiratet: false, soliOn: false, gewStOn: false, kiStSatz: 0, hebesatz: 0 })).toBe(false)
    expect(progShowGesamt({ verheiratet: false, soliOn: true, gewStOn: false, kiStSatz: 0, hebesatz: 0 })).toBe(true)
    expect(progShowGesamt({ verheiratet: false, soliOn: false, gewStOn: true, kiStSatz: 0, hebesatz: 0 })).toBe(true)
    expect(progShowGesamt({ verheiratet: false, soliOn: false, gewStOn: false, kiStSatz: 9, hebesatz: 0 })).toBe(true)
  })
})

describe('progSpitzX', () => {
  it('ledig 69.879 / verheiratet 139.758 (byte-treu Z.7757)', () => {
    expect(progSpitzX(false)).toBe(69879)
    expect(progSpitzX(true)).toBe(139758)
  })
})

describe('progGrenzDot / progGesamtDot', () => {
  it('Dot nur bei 0 < gewinn <= MAX_X, sonst null', () => {
    expect(progGrenzDot(0, false)).toBeNull()
    expect(progGrenzDot(PROG_MAX_X + 1, false)).toBeNull()
    expect(progGrenzDot(105000, false)!.rate).toBe(calcEstGrenzsatzExaktMitSplitting(105000, false))
    expect(progGesamtDot(0, REF)).toBeNull()
    expect(progGesamtDot(105000, REF)!.rate).toBeCloseTo(46.65, 1) // 48.984 / 105.000 * 100
  })
})

describe('spreadLabels (Anti-Kollision, byte-treu _drawChart Z.7787-7797)', () => {
  it('sortiert nach y und spreizt auf mind. 12px', () => {
    const inp: ProgTopLabel[] = [
      { role: 'eff', y: 100, text: 'a' },
      { role: 'grenz', y: 105, text: 'b' },
      { role: 'gesamt', y: 95, text: 'c' },
    ]
    const out = spreadLabels(inp, 18, 34, 200)
    // sortiert: gesamt(95), eff(100), grenz(105) -> 95, dann 100 (>=12? 100-95=5 -> 107), 105 -> 119
    expect(out.map((l) => l.role)).toEqual(['gesamt', 'eff', 'grenz'])
    expect(out[0].y).toBe(95)
    expect(out[1].y).toBe(107) // 95 + 12
    expect(out[2].y).toBe(119) // 107 + 12
  })

  it('klemmt in [padT+8, H-padB-2] NACH dem Spreizen', () => {
    const inp: ProgTopLabel[] = [{ role: 'eff', y: -50, text: 'x' }, { role: 'grenz', y: 999, text: 'y' }]
    const out = spreadLabels(inp, 18, 34, 200)
    expect(out[0].y).toBe(26) // max(18+8, ...) = 26
    expect(out[1].y).toBe(164) // min(200-34-2, ...) = 164
  })

  it('mutiert die Eingabe nicht (reine Funktion)', () => {
    const inp: ProgTopLabel[] = [{ role: 'eff', y: 100, text: 'a' }, { role: 'grenz', y: 101, text: 'b' }]
    spreadLabels(inp, 18, 34, 200)
    expect(inp[0].y).toBe(100)
    expect(inp[1].y).toBe(101)
  })

  it('Offsets byte-treu: eff -7, gesamt +14, grenz +14', () => {
    expect(PROG_TOP_LABEL_OFFSET).toEqual({ eff: -7, gesamt: 14, grenz: 14 })
  })
})

describe('progTopLabelSpecs', () => {
  it('eff + grenz immer, gesamt nur bei showGesamt (Push-Reihenfolge eff, gesamt, grenz)', () => {
    const withGes = progTopLabelSpecs(105000, REF)
    expect(withGes.map((s) => s.role)).toEqual(['eff', 'gesamt', 'grenz'])
    const noExtra: ProgParams = { verheiratet: false, soliOn: false, gewStOn: false, kiStSatz: 0, hebesatz: 0 }
    const noGes = progTopLabelSpecs(105000, noExtra)
    expect(noGes.map((s) => s.role)).toEqual(['eff', 'grenz'])
  })

  it('leere Liste bei gewinn <= 0 oder > MAX_X', () => {
    expect(progTopLabelSpecs(0, REF)).toEqual([])
    expect(progTopLabelSpecs(PROG_MAX_X + 1, REF)).toEqual([])
  })

  it('Texte: eff/grenz = pct(rate), gesamt = pct(rate) + " ges." (injizierter Formatter)', () => {
    const ofmt = (n: number) => n.toFixed(1) + '%' // Oracle-Punkt-Format
    const specs = progTopLabelSpecs(105000, REF, ofmt)
    const eff = specs.find((s) => s.role === 'eff')!
    const ges = specs.find((s) => s.role === 'gesamt')!
    const gr = specs.find((s) => s.role === 'grenz')!
    expect(eff.text).toBe(ofmt(eff.rate))
    expect(ges.text).toBe(ofmt(ges.rate) + ' ges.')
    expect(gr.text).toBe(ofmt(gr.rate))
    expect(gr.rate).toBe(calcEstGrenzsatzExaktMitSplitting(105000, false)) // 42
  })

  it('Default-Formatter ist fmtPct (Komma + NBSP, native Anzeige)', () => {
    const specs = progTopLabelSpecs(105000, REF)
    const gr = specs.find((s) => s.role === 'grenz')!
    expect(gr.text).toBe(fmtPct(gr.rate)) // "42,0 %"
  })
})

describe('buildProgTopView', () => {
  it('liefert Grenz-Kurve (201), Gesamt-Kurve nur bei showGesamt, Dots + Specs', () => {
    const v = buildProgTopView(105000, REF)
    expect(v.grenzCurve).toHaveLength(PROG_STEPS + 1)
    expect(v.gesamtCurve).toHaveLength(PROG_STEPS + 1)
    expect(v.showGesamt).toBe(true)
    expect(v.spitzX).toBe(69879)
    expect(v.grenzDot).not.toBeNull()
    expect(v.gesamtDot).not.toBeNull()
    expect(v.labelSpecs.map((s) => s.role)).toEqual(['eff', 'gesamt', 'grenz'])
  })

  it('ohne Extra-Steuern: keine Gesamt-Kurve/-Dot, Specs ohne gesamt', () => {
    const noExtra: ProgParams = { verheiratet: false, soliOn: false, gewStOn: false, kiStSatz: 0, hebesatz: 0 }
    const v = buildProgTopView(105000, noExtra)
    expect(v.gesamtCurve).toEqual([])
    expect(v.gesamtDot).toBeNull()
    expect(v.grenzCurve).toHaveLength(PROG_STEPS + 1) // Grenz-Kurve bleibt
    expect(v.labelSpecs.map((s) => s.role)).toEqual(['eff', 'grenz'])
  })

  it('gewinn <= 0: keine Dots/Specs, Kurven bleiben', () => {
    const v = buildProgTopView(0, REF)
    expect(v.grenzDot).toBeNull()
    expect(v.gesamtDot).toBeNull()
    expect(v.labelSpecs).toEqual([])
    expect(v.grenzCurve).toHaveLength(PROG_STEPS + 1)
  })
})

// ==== B2 Slice 11: Top-Widget gmbh-/compare-Modus + 5-Spalten-Tabelle + Ziel-Netto ====

describe('progGmbhTopCurve / progGmbhTopDot (Top-GmbH, computeGmbhKorpTop)', () => {
  it('201 Stuetzstellen, effRate via Top-GmbH (gerundet, GewSt mit Freibetrag)', () => {
    const c = progGmbhTopCurve(REF)
    expect(c).toHaveLength(PROG_STEPS + 1)
    expect(c[0].g).toBe(0)
    // bei 105k (i ~ 70): gesamt 27.302 -> effRate 26,0019 (NICHT die Wiki-31.684,25-Kurve)
    const at105 = progGmbhTopDot(105000, REF)!
    expect(at105.rate).toBeCloseTo((27302 / 105000) * 100, 6)
  })
  it('Dot null ausserhalb 0 < g <= MAX_X', () => {
    expect(progGmbhTopDot(0, REF)).toBeNull()
    expect(progGmbhTopDot(PROG_MAX_X + 1, REF)).toBeNull()
  })
  it('Hebesatz-0-Fallback -> 438 in der Aufrufschicht (Kurve nutzt effHebesatz)', () => {
    const c0 = progGmbhTopCurve({ ...REF, hebesatz: 0 })
    const c438 = progGmbhTopCurve({ ...REF, hebesatz: 438 })
    expect(c0[140].effRate).toBeCloseTo(c438[140].effRate, 10)
  })
})

describe('progGmbhTopResult + gmbhTopResultRows (gmbh-Result-Grid)', () => {
  it('Referenz 105k: KSt 15.750 / GewSt 11.552 / Gesamt 27.302 / Entnehmbar 77.698', () => {
    const d = progGmbhTopResult(105000, REF)
    expect(d.kst).toBe(15750)
    expect(d.gewSt).toBe(11552)
    expect(d.gesamt).toBe(27302)
    expect(d.entnehmbar).toBe(77698)
    expect(d.hasResult).toBe(true)
  })
  it('Zeilen: KSt + GewSt + Gesamt(eff%) + Entnehmbar, je [Jahr, Mon]', () => {
    const d = progGmbhTopResult(105000, REF)
    const rows = gmbhTopResultRows(d, REF, NATIVE_TOP_FMT)
    expect(rows.map((r) => r.lbl)).toEqual([
      'Körperschaftsteuer (15%)', 'Gewerbesteuer', `Gesamt (${fmtPct(d.effRate)} eff.)`, 'Entnehmbares Kapital',
    ])
    expect(rows[0].cells).toEqual([fmt(15750), fmt(Math.round(15750 / 12))])
    expect(rows[3].total).toBe(true)
  })
  it('gewStOn=false -> keine GewSt-Zeile', () => {
    const d = progGmbhTopResult(105000, { ...REF, gewStOn: false })
    const rows = gmbhTopResultRows(d, { ...REF, gewStOn: false }, NATIVE_TOP_FMT)
    expect(rows.map((r) => r.lbl)).not.toContain('Gewerbesteuer')
  })
})

describe('progGmbhTopInfoText', () => {
  it('byte-treu zu _gmbhInfoHtml (korrekte Umlaute), null bei gewinn <= 0', () => {
    expect(progGmbhTopInfoText(0, REF, NATIVE_TOP_FMT)).toBeNull()
    const t = progGmbhTopInfoText(105000, REF, NATIVE_TOP_FMT)!
    expect(t).toContain('GmbH - Unternehmensebene: KSt + GewSt = ')
    expect(t).toContain('Bei voller Ausschüttung: +') // korrekter Umlaut
    expect(t).toContain('Abgeltungsteuer (26,375%)')
    expect(t).toContain('Entnommener Betrag: ')
  })
})

describe('progCompareResult + compareResultRows (5-Spalten)', () => {
  it('Referenz 105k: EU 48.984 gesamt / 56.016 netto, GmbH 27.302 / 77.698 entnehmbar', () => {
    const d = progCompareResult(105000, REF)
    expect(d.eu.gesamt).toBe(48984)
    expect(d.eu.netto).toBe(56016)
    expect(d.gmbh.gesamt).toBe(27302)
    expect(d.gmbh.entnehmbar).toBe(77698)
  })
  it('Zeilen: ESt/KSt, GewSt, Soli, KiSt, Steuern gesamt, Netto - je 4 Wertzellen', () => {
    const d = progCompareResult(105000, REF)
    const rows = compareResultRows(d, REF, NATIVE_TOP_FMT)
    expect(rows.map((r) => r.lbl)).toEqual([
      'Einkommensteuer / KSt (15%)', 'Gewerbesteuer', 'Solidaritätszuschlag', 'Kirchensteuer',
      'Steuern gesamt', 'Netto',
    ])
    rows.forEach((r) => expect(r.cells).toHaveLength(4))
    // Soli-Zeile: GmbH-Spalten "inkl. KSt" / "-"
    const soli = rows.find((r) => r.lbl === 'Solidaritätszuschlag')!
    expect(soli.cells[2]).toBe('inkl. KSt')
    expect(soli.cells[3]).toBe('-')
    // KiSt-Zeile: GmbH-Spalten "-" / "-"
    const kist = rows.find((r) => r.lbl === 'Kirchensteuer')!
    expect(kist.cells.slice(2)).toEqual(['-', '-'])
  })
  it('Gating: ohne Soli/GewSt/KiSt nur ESt/KSt + Gesamt + Netto', () => {
    const plain: ProgParams = { verheiratet: false, soliOn: false, gewStOn: false, kiStSatz: 0, hebesatz: 410 }
    const rows = compareResultRows(progCompareResult(80000, plain), plain, NATIVE_TOP_FMT)
    expect(rows.map((r) => r.lbl)).toEqual(['Einkommensteuer / KSt (15%)', 'Steuern gesamt', 'Netto'])
  })
})

describe('flattenGridCells', () => {
  it('flacht je Zeile in [lbl, ...cells] ab (DOM-Reihenfolge)', () => {
    const rows = [{ lbl: 'A', cells: ['1', '2'] }, { lbl: 'B', cells: ['3', '4'], total: true }]
    expect(flattenGridCells(rows)).toEqual(['A', '1', '2', 'B', '3', '4'])
  })
})

describe('progCompareInfo + buildCompareInfoView + compareInfoValStrings', () => {
  it('Referenz 105k: EU spart bei Vollausschuettung, GmbH spart bei Thesaurierung', () => {
    const d = progCompareInfo(105000, REF)!
    expect(d.euGesamt).toBe(48984)
    expect(d.gmbhGesamt).toBe(27302)
    expect(d.entnGmbh).toBe(77698)
    expect(d.diffThes).toBe(48984 - 27302) // 21.682 > 0 -> GmbH spart (Thesaurierung)
    const v = buildCompareInfoView(d, NATIVE_TOP_FMT)
    expect(v.winnerThes.startsWith('GmbH spart')).toBe(true)
    // diffVoll = 48.984 - (27.302 + 77.698*0,26375) ~ 1.189,65 > 0 -> EU spart
    expect(v.winnerVoll.startsWith('EU spart')).toBe(true)
  })
  it('null bei gewinn <= 0', () => {
    expect(progCompareInfo(0, REF)).toBeNull()
  })
  it('14 .rl-cmp-val-Strings in DOM-Reihenfolge inkl. statischer "-"/"kein Entzug"', () => {
    const v = buildCompareInfoView(progCompareInfo(105000, REF)!, NATIVE_TOP_FMT)
    const vals = compareInfoValStrings(v)
    expect(vals).toHaveLength(14)
    expect(vals[0]).toBe(v.bruttoStr)
    expect(vals[8]).toBe('-') // Szenario 1 EU-Spalte
    expect(vals[13]).toContain('(kein Entzug)')
  })
})

describe('progZielNettoBrutto (Ziel-Netto -> Brutto, capped MAX_X)', () => {
  it('das Brutto liefert (auf Rundung genau) das Ziel-Jahresnetto', () => {
    const mon = 4000
    const brutto = progZielNettoBrutto(mon, REF)
    const r = progCompareResult(brutto, REF)
    expect(Math.abs(r.eu.netto - mon * 12)).toBeLessThanOrEqual(3)
  })
  it('gekappt bei MAX_X (sehr hohes Ziel-Netto)', () => {
    expect(progZielNettoBrutto(50000, REF)).toBe(PROG_MAX_X)
  })
  it('monNetto 0 -> Brutto 0', () => {
    expect(progZielNettoBrutto(0, REF)).toBe(0)
  })
})
