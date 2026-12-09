import { describe, it, expect } from 'vitest'
import { buildCockpitRow, buildCockpitSummary, type CockpitGran, type CockpitRow } from './cockpit'
import type { TaxClassificationResponse, Period } from '@/lib/api/taxReport'

// Minimal-Fixture (gleiches Muster wie ustvaForm.test.ts): Defaults = saubere,
// einreichbare Quartals-Periode; einzelne Tests ueberschreiben gezielt.
function makeResponse(over: {
  period?: Partial<Period>
  total?: number
  ausgangAktuellCount?: number
  ausgangAktuellNetto?: number
  reviewCount?: number
  reviewUst?: number
  zahllast?: number
  sperrbefund?: TaxClassificationResponse['sperrbefund']
} = {}): TaxClassificationResponse {
  return {
    period: {
      scoped: true, year: 2025, quarter: 1, month: null,
      von: '2025-01-01', bis: '2025-04-01', ...over.period,
    },
    total: over.total ?? 100,
    classified: 100,
    unclassified: 0,
    cancelled: 0,
    coverage_pct: 100,
    by_treatment: [],
    by_open_reason: [],
    vorsteuer: {
      inland: { count: 0, vst_sum: 0 },
      reverse_charge_13b: { count: 0, vst_sum: 0 },
      review_auslands_ust: { count: over.reviewCount ?? 0, ust_sum: over.reviewUst ?? 0 },
      kz66_total: 0,
    },
    ustva: {
      ausgang: [],
      oss: { count: 0, bemessung: 0, ust_bestimmungsland: 0, kz: '45' },
      summen: {
        ausgangs_ust: 0, vorsteuer_kz66: 0, igerwerb_vorsteuer_kz61: 0,
        vorsteuer_total: 0, zahllast: over.zahllast ?? 0,
      },
    },
    ausgang_luecke: {
      regime_grenze: '2021-01-01',
      historisch: { count: 0, netto: 0 },
      aktuell: {
        count: over.ausgangAktuellCount ?? 0,
        netto: over.ausgangAktuellNetto ?? 0,
        ust: 0,
        by_muster: [],
        betrag_unbekannt: { count: 0, brutto: 0 },
      },
    },
    sperrbefund: over.sperrbefund,
  }
}

describe('buildCockpitRow', () => {
  it('saubere Quartals-Periode -> einreichbar, Zahllast belastbar, Q-Label', () => {
    const r = buildCockpitRow('quartal', 2, makeResponse({ period: { quarter: 2 }, zahllast: 1234.5 }))
    expect(r.gran).toBe('quartal')
    expect(r.periode).toBe(2)
    expect(r.label).toBe('Q2')
    expect(r.verdikt).toBe('einreichbar')
    expect(r.zahllast).toBe(1234.5)
    expect(r.zahllastBelastbar).toBe(true)
    expect(r.offeneCount).toBe(0)
    expect(r.gruende).toEqual([])
  })

  it('offene Ausgangsumsaetze -> offen, Zahllast NICHT belastbar (untererfasst)', () => {
    const r = buildCockpitRow('quartal', 3, makeResponse({ period: { quarter: 3 }, ausgangAktuellCount: 4, ausgangAktuellNetto: 800, zahllast: 500 }))
    expect(r.verdikt).toBe('offen')
    expect(r.zahllast).toBe(500)
    expect(r.zahllastBelastbar).toBe(false)
    expect(r.offeneCount).toBe(4)
    expect(r.gruende.length).toBeGreaterThan(0)
  })

  it('offeneCount summiert Ausgangs-Offene und Vorsteuer-Review', () => {
    const r = buildCockpitRow('quartal', 1, makeResponse({ ausgangAktuellCount: 2, reviewCount: 3, reviewUst: 50 }))
    expect(r.verdikt).toBe('offen')
    expect(r.offeneCount).toBe(5)
  })

  it('Periode ohne Belege -> leer, nicht belastbar', () => {
    const r = buildCockpitRow('quartal', 4, makeResponse({ period: { quarter: 4 }, total: 0 }))
    expect(r.verdikt).toBe('leer')
    expect(r.zahllastBelastbar).toBe(false)
    expect(r.offeneCount).toBe(0)
  })

  it('Monats-Granularitaet -> gran monat, Monatsname als Label (1=Januar, 3=März, 12=Dezember)', () => {
    const jan = buildCockpitRow('monat', 1, makeResponse({ period: { quarter: null, month: 1 }, zahllast: 200 }))
    expect(jan.gran).toBe('monat')
    expect(jan.periode).toBe(1)
    expect(jan.label).toBe('Januar')
    expect(jan.verdikt).toBe('einreichbar')
    expect(buildCockpitRow('monat', 3, makeResponse({ period: { quarter: null, month: 3 } })).label).toBe('März')
    expect(buildCockpitRow('monat', 12, makeResponse({ period: { quarter: null, month: 12 } })).label).toBe('Dezember')
  })

  const FREMDQUELLE_ZEILE = '1 Ausgabe(n) mit 19,00 EUR Umsatzsteuer stammen aus keiner Belegquelle mit Belegautorität und gehen deshalb nicht in die Vorsteuer ein - nicht bestimmt, nicht geklärt.'
  const GESPERRT = {
    offen: 0, nicht_bestimmt: 1, gesperrt: true, zeilen: [FREMDQUELLE_ZEILE],
    gruende: [{ art: 'fremdquelle', text: FREMDQUELLE_ZEILE, periode: null }],
  }
  const FREI = { offen: 0, nicht_bestimmt: 0, gesperrt: false, zeilen: [], gruende: [] }

  it('Sperre gesetzt ergibt Verdikt offen', () => {
    // Sonst sauber: nur die Paketsperre des Servers hält die Periode zurück.
    const r = buildCockpitRow('monat', 3, makeResponse({ period: { quarter: null, month: 3 }, sperrbefund: GESPERRT }))
    expect(r.verdikt).toBe('offen')
    expect(r.zahllastBelastbar).toBe(false)
    expect(r.gruende).toEqual([FREMDQUELLE_ZEILE])

    // Die bisherigen Cockpit-Prüfungen bleiben zusätzlich bestehen.
    const beide = buildCockpitRow('monat', 3, makeResponse({ period: { quarter: null, month: 3 }, ausgangAktuellCount: 1, sperrbefund: GESPERRT }))
    expect(beide.verdikt).toBe('offen')
    expect(beide.gruende).toHaveLength(2)
    expect(beide.gruende[1]).toBe(FREMDQUELLE_ZEILE)

    // Eine gesperrte Periode ohne Ausgangsbelege gilt nicht als leer.
    expect(buildCockpitRow('monat', 3, makeResponse({ period: { quarter: null, month: 3 }, total: 0, sperrbefund: GESPERRT })).verdikt).toBe('offen')
  })

  it('ohne Sperre bleibt das bisherige Verdikt', () => {
    expect(buildCockpitRow('quartal', 1, makeResponse({ sperrbefund: FREI })).verdikt).toBe('einreichbar')
    expect(buildCockpitRow('quartal', 1, makeResponse({ sperrbefund: null })).verdikt).toBe('einreichbar')
    const offen = buildCockpitRow('quartal', 1, makeResponse({ ausgangAktuellCount: 2, sperrbefund: FREI }))
    expect(offen.verdikt).toBe('offen')
    expect(offen.gruende).toHaveLength(1)
    expect(buildCockpitRow('quartal', 1, makeResponse({ total: 0, sperrbefund: FREI })).verdikt).toBe('leer')
  })
})

describe('buildCockpitSummary', () => {
  const row = (verdikt: CockpitRow['verdikt'], zahllast: number, gran: CockpitGran = 'quartal'): CockpitRow => ({
    gran, periode: 1, label: gran === 'quartal' ? 'Q1' : 'Januar', verdikt, zahllast,
    zahllastBelastbar: verdikt === 'einreichbar', offeneCount: 0, gruende: [],
  })
  const nEinreichbar = (n: number, gran: CockpitGran): CockpitRow[] =>
    Array.from({ length: n }, () => row('einreichbar', 100, gran))

  it('summiert NUR einreichbare Quartale in die Jahres-Zahllast', () => {
    const s = buildCockpitSummary([
      row('einreichbar', 1000),
      row('einreichbar', 500),
      row('offen', 9999),      // untererfasst -> NICHT in der Summe
      row('leer', 0),
    ], 'quartal')
    expect(s.einreichbar).toBe(2)
    expect(s.offen).toBe(1)
    expect(s.leer).toBe(1)
    expect(s.zahllastEinreichbar).toBe(1500)
    expect(s.erwartet).toBe(4)
    expect(s.alleEinreichbar).toBe(false)
  })

  it('alle vier Quartale einreichbar -> alleEinreichbar true, volle Summe', () => {
    const s = buildCockpitSummary([
      row('einreichbar', 100), row('einreichbar', 200),
      row('einreichbar', 300), row('einreichbar', 400),
    ], 'quartal')
    expect(s.alleEinreichbar).toBe(true)
    expect(s.zahllastEinreichbar).toBe(1000)
    expect(s.erwartet).toBe(4)
  })

  it('leere Zeilenliste -> alleEinreichbar false (keine Vortaeuschung), erwartet je gran', () => {
    expect(buildCockpitSummary([], 'quartal').erwartet).toBe(4)
    expect(buildCockpitSummary([], 'quartal').alleEinreichbar).toBe(false)
    expect(buildCockpitSummary([], 'monat').erwartet).toBe(12)
    expect(buildCockpitSummary([], 'monat').alleEinreichbar).toBe(false)
  })

  it('nur drei einreichbare Quartale -> alleEinreichbar false (volle Vier-Quartals-Basis noetig)', () => {
    const s = buildCockpitSummary(nEinreichbar(3, 'quartal'), 'quartal')
    expect(s.einreichbar).toBe(3)
    expect(s.alleEinreichbar).toBe(false)
    expect(s.zahllastEinreichbar).toBe(300)
  })

  it('monatlich: alle zwoelf Monate einreichbar -> alleEinreichbar true, erwartet 12', () => {
    const s = buildCockpitSummary(nEinreichbar(12, 'monat'), 'monat')
    expect(s.einreichbar).toBe(12)
    expect(s.erwartet).toBe(12)
    expect(s.alleEinreichbar).toBe(true)
    expect(s.zahllastEinreichbar).toBe(1200)
  })

  it('monatlich: 11 von 12 einreichbar -> alleEinreichbar false (volle 12er-Basis noetig, kein falsches "gesamt")', () => {
    const s = buildCockpitSummary(nEinreichbar(11, 'monat'), 'monat')
    expect(s.einreichbar).toBe(11)
    expect(s.erwartet).toBe(12)
    expect(s.alleEinreichbar).toBe(false)
  })

  it('monatlich: vier einreichbare Monate gelten NICHT als vollstaendig (anders als die alte 4er-Hartkodierung)', () => {
    // Regression gegen den parametrisierten P2-Fix: bei der alten festen Vier-Basis
    // haette diese Menge faelschlich alleEinreichbar=true ergeben.
    const s = buildCockpitSummary(nEinreichbar(4, 'monat'), 'monat')
    expect(s.einreichbar).toBe(4)
    expect(s.erwartet).toBe(12)
    expect(s.alleEinreichbar).toBe(false)
  })
})
