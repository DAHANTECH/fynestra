import { describe, it, expect } from 'vitest'
import { fmtM } from './format'
import { budgetSummary } from './budgetView'

// budgetSummary spiegelt die Oracle-Funktion rlBgtUpdateUeberschuss byte-treu (totalAusgaben/
// ueberschuss/sparPct/cls/hint). Die statistische Parity gegen das Isolat liegt im Differential
// (verify-budget-native-differential.py); hier die fachlichen Grenzfaelle als schnelle Regression.

describe('budgetSummary - Mathematik', () => {
  it('totalAusgaben summiert ALLE Betraege (inkl. KV/PV-Auto an Index 0)', () => {
    const s = budgetSummary(4000, [571, 1200, 400, 0, 90])
    expect(s.totalAusgaben).toBe(571 + 1200 + 400 + 0 + 90)
    expect(s.ueberschuss).toBe(4000 - 2261)
  })

  it('leere/0-Betraege ergeben totalAusgaben 0 -> ausgabenStr "-"', () => {
    const s = budgetSummary(3000, [0, 0, 0])
    expect(s.totalAusgaben).toBe(0)
    expect(s.ausgabenStr).toBe('-')
    expect(s.ueberschuss).toBe(3000)
  })

  it('ausgabenStr/ueberschussStr nutzen fmtM (NBSP + EURO/Mon)', () => {
    const s = budgetSummary(4000, [1000, 500])
    expect(s.ausgabenStr).toBe(fmtM(1500))
    expect(s.ueberschussStr).toBe(fmtM(2500))
  })

  it('Ueberschuss kann negativ sein (Ausgaben > Netto), fmtM rundet/formatiert', () => {
    const s = budgetSummary(2000, [1500, 900])
    expect(s.ueberschuss).toBe(-400)
    expect(s.ueberschussStr).toBe(fmtM(-400))
  })
})

describe('budgetSummary - sparPct + Rundung', () => {
  it('sparPct = round(ueberschuss / netto * 100), netto<=0 -> 0', () => {
    expect(budgetSummary(0, [100]).sparPct).toBe(0)
    expect(budgetSummary(1000, [500]).sparPct).toBe(50)
    expect(budgetSummary(1000, [750]).sparPct).toBe(25)
  })

  it('Math.round (half-up): 24,5% -> 25, 49,5% -> 50 (byte-treu zum Oracle Math.round)', () => {
    // netto 200, ausgaben 151 -> ueberschuss 49 -> 24,5 -> round 25
    expect(budgetSummary(200, [151]).sparPct).toBe(25)
    // netto 200, ausgaben 101 -> ueberschuss 99 -> 49,5 -> round 50
    expect(budgetSummary(200, [101]).sparPct).toBe(50)
  })
})

describe('budgetSummary - cls-Grenzen (byte-treu zur Oracle-Kette)', () => {
  it('netto <= 0 -> negative (vor jeder Sparquoten-Pruefung)', () => {
    expect(budgetSummary(0, [0]).cls).toBe('negative')
    expect(budgetSummary(0, [500]).cls).toBe('negative')
  })

  it('ueberschuss < 0 -> negative (auch bei hohem Netto)', () => {
    expect(budgetSummary(5000, [6000]).cls).toBe('negative')
  })

  it('ueberschuss === 0 -> negative (sparPct 0)', () => {
    expect(budgetSummary(1000, [1000]).cls).toBe('negative')
  })

  it('sparPct genau 50 -> positive; genau 49 -> amber', () => {
    expect(budgetSummary(1000, [500]).cls).toBe('positive') // 50%
    expect(budgetSummary(1000, [510]).cls).toBe('amber')    // 49%
  })

  it('sparPct genau 25 -> amber; genau 24 -> negative', () => {
    expect(budgetSummary(1000, [750]).cls).toBe('amber')    // 25%
    expect(budgetSummary(1000, [760]).cls).toBe('negative') // 24%
  })

  it('sparPct >= 50 -> positive', () => {
    expect(budgetSummary(4000, [571]).cls).toBe('positive') // ~85,7%
  })
})

describe('budgetSummary - Hint-Texte (native korrekte Umlaute, Regel 0b)', () => {
  it('netto <= 0', () => {
    expect(budgetSummary(0, [100]).hintText).toBe('Netto eingeben um den Überschuss zu berechnen.')
  })

  it('ueberschuss < 0 (mit fmtM des Absolutbetrags)', () => {
    expect(budgetSummary(2000, [2400]).hintText).toBe(`Ausgaben übersteigen dein Netto um ${fmtM(400)}.`)
  })

  it('ueberschuss === 0', () => {
    expect(budgetSummary(1500, [1500]).hintText).toBe('Ausgaben = Netto. Nichts zum Sparen übrig.')
  })

  it('sparPct >= 50 (Zielbereich erreicht)', () => {
    expect(budgetSummary(1000, [400]).hintText).toBe('60% Sparquote - mindestens die Hälfte bleibt übrig.')
  })

  it('sparPct 25..49 (unter Ziel)', () => {
    expect(budgetSummary(1000, [600]).hintText).toBe('40% Sparquote - prüfe dein persönliches Sparziel.')
  })

  it('sparPct 1..24 (deutlich unter Ziel)', () => {
    expect(budgetSummary(1000, [900]).hintText).toBe('10% Sparquote - wenig Spielraum nach den Ausgaben.')
  })

  it('Hints enthalten KEINE ae/ue-Ersatzschreibung und KEINE Gedankenstriche', () => {
    const all = [
      budgetSummary(0, [0]),
      budgetSummary(2000, [2400]),
      budgetSummary(1500, [1500]),
      budgetSummary(1000, [400]),
      budgetSummary(1000, [600]),
      budgetSummary(1000, [900]),
    ].map((s) => s.hintText).join(' ')
    expect(all).not.toMatch(/ue|ae|—/) // korrekte Umlaute + Bindestriche
  })
})
