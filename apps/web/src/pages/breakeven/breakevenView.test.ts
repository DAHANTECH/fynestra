import { describe, it, expect } from 'vitest'
import { computeLevers, computeFlow, computeBreakeven, thresholdBreakdown, thresholdStatus, privLebensbereichGroups, privLebensbereich, type BreakevenComputed } from './breakevenView'
import { umsForNet, calcErtragSteuer, ustVonNetto, type BreakEvenTaxParams } from '@/lib/breakeven/engine'
import type { BreakevenSetting, FirmCost, PrivCost } from '@/lib/api/breakeven'

const P: BreakEvenTaxParams = {
  verheiratet: false, kinder: 0, kiStSatz: 0, soliOn: true, gewStOn: true, hebesatz: 410,
}

const firmCost = (over: Partial<FirmCost>): FirmCost => ({
  id: 'bf-x', name: 'X', category: '', m24: 0, m25: 0, m26: 0, active: true, once: false, vst: false,
  ctrl: 'nice', freq_override: '', mkey: '', position: 0, created_at: '', updated_at: null, ...over,
})

describe('firmVstMon + USt-Zahllast (F3, byte-treu firmVstMon/ustRes)', () => {
  const setting: BreakevenSetting = { marge_pct: 70, wunsch_mon: 8000, verheiratet: false, kinder: 0, kist_satz: 0, soli_on: true, ust_satz: 19, ust_mode: 'netto' }

  it('firmVstMon = Summe(aktiv & vst -> m{Jahr}) * 19 %', () => {
    const firm = [
      firmCost({ m26: 1000, active: true, vst: true }),   // zaehlt
      firmCost({ m26: 500, active: true, vst: false }),   // kein vst
      firmCost({ m26: 2000, active: false, vst: true }),  // inaktiv
      firmCost({ m26: 300, active: true, vst: true }),    // zaehlt
    ]
    const c = computeBreakeven(firm, [], setting, null, '26')
    expect(c.firmVstMon).toBeCloseTo(1300 * 0.19, 6) // 247
  })

  it('Jahr-spezifisch: nur m{Jahr} zaehlt', () => {
    const firm = [firmCost({ m24: 999, m25: 0, m26: 1000, active: true, vst: true })]
    expect(computeBreakeven(firm, [], setting, null, '24').firmVstMon).toBeCloseTo(999 * 0.19, 6)
    expect(computeBreakeven(firm, [], setting, null, '26').firmVstMon).toBeCloseTo(1000 * 0.19, 6)
  })

  it('ustRes = max(0, USt auf Umsatz - firmVstMon); vstM im Flow', () => {
    const firm = [firmCost({ m26: 1000, active: true, vst: true })] // vstM = 190
    const c = computeBreakeven(firm, [], setting, null, '26')
    const U = 10000
    const flow = computeFlow(c, setting, 'normal', U)
    expect(flow.vstM).toBeCloseTo(190, 6)
    expect(flow.ustRes).toBeCloseTo(Math.max(0, ustVonNetto(U, 19) - 190), 6)
  })

  it('Vorsteuer > Ausgangs-USt -> ustRes = 0 (nie negativ)', () => {
    const firm = [firmCost({ m26: 100000, active: true, vst: true })]
    const c = computeBreakeven(firm, [], setting, null, '26')
    const flow = computeFlow(c, setting, 'normal', 100)
    expect(flow.ustRes).toBe(0)
  })
})

describe('computeLevers (Hebel-Tabelle)', () => {
  const fM = 2000
  const margePct = 70
  const wunschMon = 6000

  it('base = umsForNet(wunsch, fM, marge, params) / 12', () => {
    const { base } = computeLevers(fM, margePct, wunschMon, P)
    expect(base).toBeCloseTo(umsForNet(wunschMon, fM, margePct, P) / 12, 6)
  })

  it('liefert genau die 4 Stellschrauben (ohne den toten GewSt-Hebesatz-Hebel)', () => {
    const { rows } = computeLevers(fM, margePct, wunschMon, P)
    expect(rows.map((r) => r.label).sort()).toEqual([
      'Deckungsmarge +5 %', 'Firmenkosten -500 €/Mon', 'Verheiratet (Splitting)', 'Ziel -500 €/Mon',
    ])
  })

  it('save = base - monatsUmsatz; nach Ersparnis absteigend sortiert', () => {
    const { base, rows } = computeLevers(fM, margePct, wunschMon, P)
    for (const r of rows) expect(r.save).toBeCloseTo(base - r.monatsUmsatz, 6)
    for (let i = 1; i < rows.length; i++) expect(rows[i - 1].save).toBeGreaterThanOrEqual(rows[i].save)
  })

  it('hoehere Marge senkt den noetigen Umsatz (positive Ersparnis)', () => {
    const { rows } = computeLevers(fM, margePct, wunschMon, P)
    const marge = rows.find((r) => r.label === 'Deckungsmarge +5 %')!
    expect(marge.save).toBeGreaterThan(0)
  })

  it('§35-Faktor 4,0: der GewSt-Hebesatz-Hebel ist entfernt (bei Hebesatz bis ~400 % kein echter Hebel)', () => {
    // Mit dem korrekten Anrechnungsfaktor 4,0 (seit VZ 2020) neutralisiert §35 EStG die Gewerbesteuer
    // bei Hebesatz bis ~400 % praktisch vollstaendig - ein niedrigerer Hebesatz senkt den noetigen
    // Umsatz nicht. Der Hebel waere irrefuehrend, daher aus computeLevers entfernt.
    const { rows } = computeLevers(fM, margePct, wunschMon, P)
    expect(rows.find((r) => r.label === 'GewSt-Hebesatz 250 %')).toBeUndefined()
  })
})

describe('computeFlow (Geldfluss-Kette, byte-treu renderCalc)', () => {
  const U = 20000
  const fM = 2000
  const pM = 3000
  const m = 0.7
  const c: BreakevenComputed = {
    firm: [], priv: [], params: P,
    thresholds: { u1: 0, u2: 0, u3: U * 12 }, // U = u3/12
    firmMon: fM, privMon: pM, firmVstMon: 0,
  }
  const base: BreakevenSetting = {
    marge_pct: 70, wunsch_mon: 8000, verheiratet: false, kinder: 0,
    kist_satz: 0, soli_on: true, ust_satz: 19, ust_mode: 'netto',
  }

  it('marge_pct=0: u3=Infinity -> U faellt auf 0, alle Kettenwerte finit (kein NaN/Infinity)', () => {
    // Regression: bei 0 % Marge ist u3 = Infinity; ohne Guard wurde U=Infinity -> gew=Infinity*0-fM=NaN
    // und floss als NaN in HeroFlow-Slider/Anzeige. Jetzt: U=0 (finiter Verlust-Zustand).
    const c0: BreakevenComputed = { ...c, thresholds: { u1: Infinity, u2: Infinity, u3: Infinity } }
    const f = computeFlow(c0, { ...base, marge_pct: 0 }, 'normal')
    for (const v of [f.U, f.varK, f.gew, f.steu, f.net, f.frei]) expect(Number.isFinite(v)).toBe(true)
    expect(f.U).toBe(0)
    expect(f.gew).toBeCloseTo(-fM, 6) // U*0 - fM = -fM, kein NaN
    // Auch ein expliziter Infinity-Umsatz-Override (Schwellen-Sprung bei 0 % Marge) bleibt finit.
    const fOv = computeFlow(c0, { ...base, marge_pct: 0 }, 'normal', Infinity)
    for (const v of [fOv.U, fOv.gew, fOv.net, fOv.frei]) expect(Number.isFinite(v)).toBe(true)
    expect(fOv.U).toBe(0)
  })

  it('Netto-Modus: Kette + Kernwerte byte-treu', () => {
    const f = computeFlow(c, base, 'normal')
    expect(f.U).toBe(U)
    expect(f.varK).toBeCloseTo(U * (1 - m), 6)
    expect(f.gew).toBeCloseTo(U * m - fM, 6) // 12000
    const tx = calcErtragSteuer(Math.max(0, f.gew * 12), P)
    expect(f.steu).toBeCloseTo(tx.sum / 12, 6)
    expect(f.net).toBeCloseTo(f.gew - f.steu, 6)
    expect(f.frei).toBeCloseTo(f.net - pM, 6)
    expect(f.rueckDisp).toBeCloseTo(f.ertM, 6) // Netto: nur Ertragsteuer
    expect(f.steps.map((s) => s.kind)).toEqual(['umsatz', 'minus', 'minus', 'gewinn', 'minus', 'entnahme', 'minus', 'result'])
  })

  it('Sicher-Modus: Steuer = 42 % flat auf den Gewinn', () => {
    const f = computeFlow(c, base, 'sicher')
    expect(f.steu).toBeCloseTo(f.gew * 0.42, 6) // 5040
    expect(f.net).toBeCloseTo(f.gew - f.gew * 0.42, 6)
  })

  it('Brutto-Modus: USt-Schritt + Ruecklage inkl. USt', () => {
    const f = computeFlow(c, { ...base, ust_mode: 'brutto' }, 'normal')
    expect(f.ustM).toBeCloseTo(ustVonNetto(U, 19), 6)
    expect(f.Ubrutto).toBeCloseTo(U + f.ustM, 6)
    expect(f.steps[0].label).toBe('Umsatz brutto')
    expect(f.steps[1].kind).toBe('minus') // - USt
    expect(f.steps).toHaveLength(9)
    expect(f.rueckDisp).toBeCloseTo(f.ustRes + f.ertM, 6)
  })

  it('Gewinn <= 0: keine Steuer', () => {
    const lossC: BreakevenComputed = { ...c, firmMon: 999999 }
    const f = computeFlow(lossC, base, 'normal')
    expect(f.gew).toBeLessThan(0)
    expect(f.steu).toBe(0)
  })
})

describe('thresholdStatus (byte-treu thrStat)', () => {
  it('darüber -> ok (+%)', () => {
    expect(thresholdStatus(20000, 10000)).toEqual({ text: '✓ Bereits darüber (+100 %)', tone: 'ok' })
  })
  it('knapp darunter (>= -40%) -> near', () => {
    const s = thresholdStatus(8000, 10000)!
    expect(s.tone).toBe('near'); expect(s.text).toContain('noch'); expect(s.text).toContain('(-20 %)')
  })
  it('weit darunter -> far', () => {
    expect(thresholdStatus(5000, 10000)!.tone).toBe('far')
  })
  it('Schwelle 0 -> null', () => {
    expect(thresholdStatus(5000, 0)).toBeNull()
  })
})

describe('thresholdBreakdown (byte-treu goalBreak)', () => {
  const c: BreakevenComputed = { firm: [], priv: [], params: P, thresholds: { u1: 0, u2: 0, u3: 0 }, firmMon: 2000, privMon: 3000, firmVstMon: 0 }
  const base: BreakevenSetting = { marge_pct: 70, wunsch_mon: 8000, verheiratet: false, kinder: 0, kist_satz: 0, soli_on: true, ust_satz: 19, ust_mode: 'netto' }

  it("mode firma: endet bei =Gewinn = umMon*m - fM", () => {
    const rows = thresholdBreakdown(c, base, 10000, 'firma', '')
    expect(rows[0]).toEqual({ label: 'Umsatz netto', value: 10000, kind: 'umsatz' })
    const tot = rows[rows.length - 1]
    expect(tot.kind).toBe('total'); expect(tot.label).toBe('= Gewinn'); expect(tot.value).toBe(5000) // 10000*0.7-2000
  })

  it("mode entnahme isWunsch: Entnahme-Zeile = wunsch_mon (expliziter Schalter statt Magic-String)", () => {
    const rows = thresholdBreakdown(c, base, 25388, 'entnahme', 'Entnahme', true)
    const entn = rows.find((r) => r.label === '= Entnahme')
    expect(entn?.kind).toBe('total'); expect(entn?.value).toBe(8000) // exakt wunsch_mon
  })

  it("mode entnahme ohne isWunsch (u2): Entnahme aus der Kette abgeleitet (gw - steu, nicht wunsch_mon)", () => {
    // umMon so gewaehlt, dass die abgeleitete Entnahme != wunsch_mon (8000) ist -> beweist, dass NICHT
    // der Magic-String/wunsch_mon greift, sondern die Kette.
    const rows = thresholdBreakdown(c, base, 12000, 'entnahme', 'Entnahme', false)
    const entn = rows.find((r) => r.label === '= Entnahme')
    expect(entn?.kind).toBe('total'); expect(entn?.value).not.toBe(8000)
  })

  it('Aufgabe 6: entnahme-Modus haengt Privatkosten (Anker) + Sparbetrag (Rest) an', () => {
    const rows = thresholdBreakdown(c, base, 25388, 'entnahme', 'Entnahme', true)
    const priv = rows.find((r) => r.label === '− Privatkosten')
    expect(priv?.kind).toBe('minus'); expect(priv?.value).toBe(c.privMon) // Privatkosten = fester Anker (hier 3000)
    const spar = rows[rows.length - 1]
    expect(spar.label).toBe('= Sparbetrag'); expect(spar.kind).toBe('total')
    expect(spar.value).toBeCloseTo(8000 - c.privMon, 6) // Entnahme(8000) - Privatkosten = Sparbetrag
    expect(spar.hint).toMatch(/Sparquote \d+ %/)
  })

  it('firma-Modus haengt KEINE Privatkosten/Sparbetrag-Zeilen an', () => {
    const rows = thresholdBreakdown(c, base, 10000, 'firma', '')
    expect(rows.some((r) => r.label === '− Privatkosten')).toBe(false)
    expect(rows.some((r) => r.label === '= Sparbetrag')).toBe(false)
  })

  it('brutto: Umsatzsteuer klar benannt + Klammer-Erklärung (C1)', () => {
    const rows = thresholdBreakdown(c, { ...base, ust_mode: 'brutto' }, 10000, 'firma', '')
    expect(rows[0].label).toBe('Umsatz brutto')
    expect(rows[1].kind).toBe('minus'); expect(rows[1].label).toBe('− Umsatzsteuer')
    expect(rows[1].hint).toContain('Umsatz') // C1: USt geht auf den Umsatz, klar getrennt von Ertragsteuern
  })

  it('entnahme: Ertragsteuern klar benannt + Klammer-Erklärung (C2)', () => {
    const rows = thresholdBreakdown(c, base, 25388, 'entnahme', 'Entnahme', true)
    const steuer = rows.find((r) => r.label === '− Ertragsteuern')
    expect(steuer?.kind).toBe('minus')
    expect(steuer?.hint).toBe('ESt + GewSt + Soli + KiSt')
  })
})

describe('privLebensbereichGroups (G3: Auto eigener Bereich)', () => {
  const priv = (name: string, amt: number, active = true): PrivCost =>
    ({ id: name, name, amt, active, position: 0, created_at: '', updated_at: null })
  it('trennt Auto-Posten in eine eigene Gruppe (nicht Lebenshaltung)', () => {
    const items = [priv('Lebensmittel', 500), priv('Auto - Tank / Sprit', 260), priv('Auto - Kfz-Steuer', 37), priv('Miete / Wohnen', 1000)]
    const g = privLebensbereichGroups(items, 0, 'active')
    const auto = g.find((x) => x.key === 'auto')
    const leben = g.find((x) => x.key === 'leben')
    expect(auto).toBeTruthy()
    expect(auto!.sum).toBe(297) // 260 + 37
    expect(auto!.rows.map((r) => r.name)).toContain('Auto - Tank / Sprit')
    expect(leben!.rows.map((r) => r.name)).toEqual(['Lebensmittel']) // Auto NICHT mehr drin
    expect(g.find((x) => x.key === 'wohnen')).toBeTruthy()
  })
  it('Auto-Match vor Wohnen (Auto gewinnt)', () => {
    const g = privLebensbereichGroups([priv('Auto - ADAC Versicherung', 159)], 0, 'active')
    expect(g.find((x) => x.key === 'auto')!.sum).toBe(159)
  })
})

describe('privLebensbereich (2a: per-Item-Zuordnung, eine Wahrheit fuer Audit + Tabellen-Filter)', () => {
  it('ordnet nach Keywords zu', () => {
    expect(privLebensbereich('Miete / Wohnen')).toBe('wohnen')
    expect(privLebensbereich('Strom (Vattenfall)')).toBe('wohnen')
    expect(privLebensbereich('Internet (Vodafone)')).toBe('wohnen')
    expect(privLebensbereich('Auto - Tank / Sprit')).toBe('auto')
    expect(privLebensbereich('Auto - ADAC Versicherung')).toBe('auto')
    expect(privLebensbereich('Lebensmittel')).toBe('leben')
    expect(privLebensbereich('Versicherung HUK')).toBe('leben')
  })
  it('Auto-Keyword (z.B. Leasing) gewinnt auch ohne explizites "Auto"', () => {
    expect(privLebensbereich('Leasing Rate')).toBe('auto')
  })
  it('unbekannte Posten -> Lebenshaltung (Fallback)', () => {
    expect(privLebensbereich('Irgendwas Neues')).toBe('leben')
  })
})
