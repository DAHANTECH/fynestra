import { describe, it, expect } from 'vitest'
import {
  buildFaustformel, buildStruktur, buildVierProzent, faustformelValueStrings, kernNettoMon,
  NATIVE_VGL_FMT, type VglFmt,
} from './vergleichView'
import { DEFAULT_KERN_INPUT, kernResult, effHebesatz, type KernInput } from './kernView'
import { computeEU, calcGmbH } from '@/lib/tax/estimate2026'
import { fmt, fmtM } from './format'

const EU = (over: Partial<KernInput> = {}): KernInput => ({ ...DEFAULT_KERN_INPUT, rechtsform: 'eu', gewinn: 100000, ...over })
const GMBH = (over: Partial<KernInput> = {}): KernInput => ({ ...DEFAULT_KERN_INPUT, rechtsform: 'gmbh', gewinn: 120000, gfGehalt: 60000, ...over })

// Test-Formatter, der die pctRaw-Eigenheit sichtbar macht (Oracle-Mirror "n%").
const RAW_FMT: VglFmt = { fmt, fmtM, fmtPct: (n) => `${n}P`, pctRaw: (n) => `${n}%` }

describe('buildVierProzent - reine Kapitalmarkt-Anzeige-Mathematik', () => {
  it('Ziel-Vermögen = Lebenshaltung x 12 / 0,04 (= x 300), reguläres Leerzeichen + €', () => {
    const v = buildVierProzent(5000, 3000, 50)
    expect(v.show).toBe(true)
    expect(v.zielVermStr).toBe('900.000 €') // 3000*300, reguläres Leerzeichen (kein NBSP)
    expect(v.entnahmeStr).toBe('3.000 €/Mon')
  })

  it('Gate: < 100 €/Mon Lebenshaltung -> nicht sichtbar', () => {
    expect(buildVierProzent(5000, 99, 50).show).toBe(false)
    expect(buildVierProzent(5000, 100, 50).show).toBe(true)
  })

  it('Sparrate 0 bzw. Netto 0 -> "Sparrate eingeben", kein Hinweis', () => {
    const noNetto = buildVierProzent(0, 3000, 50)
    expect(noNetto.jahreStr).toBe('Sparrate eingeben')
    expect(noNetto.hint).toBe('')
    const noQuote = buildVierProzent(5000, 3000, 0)
    expect(noQuote.jahreStr).toBe('Sparrate eingeben')
  })

  it('Erreichbar in: Zinseszins-Loop, Hinweis nennt die Investitionsrate (Umlaut korrekt)', () => {
    const v = buildVierProzent(5000, 3000, 50) // investMon = 2500
    expect(v.jahreStr).toMatch(/^(ca\. \d+ Jahre|> 50 Jahre)$/)
    expect(v.hint).toContain('2.500 €/Mon investiert')
    expect(v.hint).toContain('Erträge') // korrigierter Umlaut (Isolat: "Ertrage")
    expect(v.hint).not.toContain('Ertrage.') // sicherstellen, dass NICHT der Isolat-Tippfehler bleibt
  })

  it('byte-treuer Zinseszins: kleiner Ziel + hohe Rate -> wenige Jahre', () => {
    // benoetigtes = 100*300 = 30.000; investMon = 5000*100/100 = 5000 -> << 50 Jahre
    const v = buildVierProzent(5000, 100, 100)
    expect(v.jahreStr).toMatch(/^ca\. \d+ Jahre$/)
  })
})

describe('buildFaustformel - EU', () => {
  it('50%-Regel-Block: Werte byte-treu zur Kern-Projektion (kernResult)', () => {
    const input = EU({ gewinn: 100000 })
    const res = kernResult(input)
    const view = buildFaustformel(input, NATIVE_VGL_FMT)
    const b0 = view.blocks[0]
    expect(b0.badge).toBe('50 % als Modellannahme')
    // Tatsaechlich faellig = round(ertragSteuer/12); 50%-Regel = round(gewinn*0.5/12)
    expect(b0.rows[1].valStr).toBe(fmtM(Math.round((100000 * 0.5) / 12)))
    if (res.mode === 'eu') expect(b0.rows[2].valStr).toBe(fmtM(Math.round(res.ertragSteuer / 12)))
  })

  it('Gesamt zurücklegen = Kern-Monatsrücklage (inkl. USt)', () => {
    const input = EU({ gewinn: 100000 })
    const res = kernResult(input)
    const view = buildFaustformel(input, NATIVE_VGL_FMT)
    const total = view.blocks[2]
    expect(total.totalLabel).toBe('Gesamt zurücklegen')
    expect(total.totalValStr).toBe(fmtM(res.monatsRuecklage))
  })

  it('GmbH-Schwellen-Hinweis nur ab 80.000 € Gewinn', () => {
    expect(buildFaustformel(EU({ gewinn: 79999 }), NATIVE_VGL_FMT).gmbhHint).toBeNull()
    const hint = buildFaustformel(EU({ gewinn: 80000 }), NATIVE_VGL_FMT).gmbhHint
    expect(hint).not.toBeNull()
    expect(hint).toContain('GmbH-Schwelle erreicht')
    // Vorteil = Einzel-Ertragsteuer - GmbH-Körperschaftsteuer (Thesaurierung), >= 0 angezeigt.
    const input = EU({ gewinn: 80000 })
    const res = kernResult(input)
    const ert = res.mode === 'eu' ? res.ertragSteuer : 0
    const vorteil = Math.max(0, ert - calcGmbH(80000, effHebesatz(input.hebesatz)).corpTax)
    expect(hint).toContain(fmt(vorteil))
  })

  it('faustformelValueStrings: 7 Werte in DOM-Reihenfolge, keine leeren (Hinweiszeile uebersprungen)', () => {
    const vals = faustformelValueStrings(buildFaustformel(EU({ gewinn: 100000 }), NATIVE_VGL_FMT))
    expect(vals).toHaveLength(7)
    expect(vals.every((v) => v.length > 0)).toBe(true)
  })

  it('gewinn 0: Ertragsteuerquote zeigt Platzhalter "-"', () => {
    const view = buildFaustformel(EU({ gewinn: 0 }), NATIVE_VGL_FMT)
    expect(view.blocks[0].rows[0].valStr).toBe('-')
    expect(view.gmbhHint).toBeNull()
  })
})

describe('buildFaustformel - GmbH', () => {
  it('drei Bloecke (Gesellschaft / GF-Ebene / Gesamtbedarf), GF-Netto = gfGehalt - GF-ESt', () => {
    const input = GMBH({ gewinn: 120000, gfGehalt: 60000 })
    const res = kernResult(input)
    const view = buildFaustformel(input, NATIVE_VGL_FMT)
    expect(view.blocks.map((b) => b.title)).toEqual(['GmbH-Steuern (Gesellschaft)', 'GF-Ebene (persönlich)', 'Gesamtbedarf pro Monat'])
    expect(view.gmbhHint).toBeNull() // 80k-Hinweis nur im EU-Modus
    if (res.mode === 'gmbh') {
      const gfNetto = Math.max(0, 60000 - res.gfEst.total)
      expect(view.blocks[1].rows[2].valStr).toBe(fmt(gfNetto))
      expect(view.blocks[2].totalValStr).toBe(fmtM(res.monatsRuecklage))
    }
  })
})

describe('buildStruktur - EU-Modus (GmbH-Vergleich)', () => {
  it('Titel/Badge + 6 Zeilen; Vollausschuettung + Thesaurierung byte-treu zu calcGmbH', () => {
    const input = EU({ gewinn: 100000 })
    const res = kernResult(input)
    const view = buildStruktur(input, NATIVE_VGL_FMT)
    expect(view.title).toBe('GmbH-Vergleich')
    expect(view.badge).toBe('ab 80.000 EUR Gewinn relevant')
    expect(view.rows).toHaveLength(6)
    if (res.mode === 'eu') {
      const gmbh = calcGmbH(100000, effHebesatz(input.hebesatz))
      const vorteilRet = res.ertragSteuer - gmbh.corpTax
      // Letzte Zeile = Thesaurierungs-Differenz, Vorzeichen + Tonung byte-treu.
      expect(view.rows[5].valStr).toBe(`${vorteilRet > 0 ? '+' : ''}${fmt(vorteilRet)}/Jahr`)
      expect(view.rows[5].tone).toBe(vorteilRet > 0 ? 'ok' : 'warn')
    }
  })

  it('pctRaw-Eigenheit: Strukturvergleich-Prozent kommt aus pctRaw (Mirror "n%"), nicht fmtPct', () => {
    const view = buildStruktur(EU({ gewinn: 100000 }), RAW_FMT)
    expect(view.rows[0].valStr).toMatch(/\(\d+(\.\d+)?%\)$/) // "... (46.7%)" Oracle-Roh-Form
  })
})

describe('buildStruktur - GmbH-Modus (EU-Vergleich)', () => {
  it('Titel EU-Vergleich; gewinn 0 -> Platzhalter, keine Zeilen', () => {
    const view = buildStruktur(GMBH({ gewinn: 0, gfGehalt: 0 }), NATIVE_VGL_FMT)
    expect(view.title).toBe('EU-Vergleich')
    expect(view.rows).toHaveLength(0)
    expect(view.placeholder).toContain('Gewinn eingeben')
    expect(view.badge).toBe('Gewinn eingeben')
  })

  it('gewinn > 0 -> 3 Zeilen; EU-Vergleich rechnet MIT erzwungener GewSt', () => {
    const input = GMBH({ gewinn: 120000, gfGehalt: 60000, gewStOn: false })
    const view = buildStruktur(input, NATIVE_VGL_FMT)
    expect(view.rows).toHaveLength(3)
    // Erzwungene GewSt: der EU-Vergleichswert nutzt gewStOn:true unabhaengig vom Kern-Schalter.
    const euForced = computeEU({ gewinn: 120000, hebesatz: effHebesatz(input.hebesatz), verheiratet: input.verheiratet, kiStSatz: input.kiStSatz, soliOn: input.soliOn, gewStOn: true, kinder: 0 })
    expect(view.rows[1].valStr.startsWith(fmt(euForced.ertragSteuer))).toBe(true)
  })
})

describe('kernNettoMon', () => {
  it('EU -> Netto verfuegbar, GmbH -> GF-Netto', () => {
    const eu = EU({ gewinn: 100000 })
    const gmbh = GMBH({ gewinn: 120000, gfGehalt: 60000 })
    const rEu = kernResult(eu)
    const rGmbh = kernResult(gmbh)
    if (rEu.mode === 'eu') expect(kernNettoMon(eu)).toBe(rEu.nettoMon)
    if (rGmbh.mode === 'gmbh') expect(kernNettoMon(gmbh)).toBe(rGmbh.gfNettoMon)
  })
})
