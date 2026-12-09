import { describe, it, expect } from 'vitest'
import { assessEinreichbarkeit, buildUstvaForm } from './ustvaForm'
import type { TaxClassificationResponse, Period } from '@/lib/api/taxReport'

// Minimal-Fixture: nur die Felder, die ustvaForm.ts liest, sind relevant.
// Defaults = "saubere, einreichbare Periode"; einzelne Tests ueberschreiben gezielt.
function makeResponse(over: {
  period?: Partial<Period>
  total?: number
  ausgangAktuellCount?: number
  ausgangAktuellNetto?: number
  betragUnbekanntCount?: number
  reviewCount?: number
  reviewUst?: number
  ausgang?: TaxClassificationResponse['ustva']['ausgang']
  oss?: Partial<TaxClassificationResponse['ustva']['oss']>
  summen?: Partial<TaxClassificationResponse['ustva']['summen']>
} = {}): TaxClassificationResponse {
  return {
    period: {
      scoped: true, year: 2025, quarter: 2, month: null,
      von: '2025-04-01', bis: '2025-07-01', ...over.period,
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
      ausgang: over.ausgang ?? [],
      oss: { count: 0, bemessung: 0, ust_bestimmungsland: 0, kz: '45', ...over.oss },
      summen: {
        ausgangs_ust: 0, vorsteuer_kz66: 0, igerwerb_vorsteuer_kz61: 0,
        vorsteuer_total: 0, zahllast: 0, ...over.summen,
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
        betrag_unbekannt: { count: over.betragUnbekanntCount ?? 0, brutto: 0 },
      },
    },
  }
}

describe('assessEinreichbarkeit', () => {
  it('all-time (scoped=false) ist keine Voranmeldung -> nicht_periodisch', () => {
    const r = assessEinreichbarkeit(makeResponse({ period: { scoped: false, year: null, quarter: null, month: null } }))
    expect(r.verdikt).toBe('nicht_periodisch')
    expect(r.gruende).toEqual([])
  })

  it('Jahr ohne Monat/Quartal ist keine Voranmeldung -> nicht_periodisch', () => {
    const r = assessEinreichbarkeit(makeResponse({ period: { scoped: true, year: 2025, quarter: null, month: null } }))
    expect(r.verdikt).toBe('nicht_periodisch')
  })

  it('Periode ganz ohne Belege -> leer (kein gruenes Licht)', () => {
    const r = assessEinreichbarkeit(makeResponse({ total: 0 }))
    expect(r.verdikt).toBe('leer')
  })

  it('vollstaendige Periode (Ausgang 0 offen, keine Auslands-USt) -> einreichbar', () => {
    const r = assessEinreichbarkeit(makeResponse())
    expect(r.verdikt).toBe('einreichbar')
    expect(r.gruende).toEqual([])
  })

  it('offene Ausgangsumsaetze (Mehrzahl) -> offen mit Grund im Plural', () => {
    const r = assessEinreichbarkeit(makeResponse({ ausgangAktuellCount: 3, ausgangAktuellNetto: 1500 }))
    expect(r.verdikt).toBe('offen')
    expect(r.gruende).toHaveLength(1)
    expect(r.gruende[0]).toContain('3 noch nicht klassifizierte Ausgangsumsätze')
  })

  it('genau 1 offener Ausgangsumsatz -> Grund im Singular (nicht "Ausgangsumsätze")', () => {
    const r = assessEinreichbarkeit(makeResponse({ ausgangAktuellCount: 1, ausgangAktuellNetto: 500 }))
    expect(r.gruende).toHaveLength(1)
    expect(r.gruende[0]).toContain('1 noch nicht klassifizierter Ausgangsumsatz')
    expect(r.gruende[0]).not.toContain('Ausgangsumsätze')
  })

  it('ungeklaerte auslaendische USt (Mehrzahl) -> offen mit Grund im Plural', () => {
    const r = assessEinreichbarkeit(makeResponse({ reviewCount: 2, reviewUst: 400 }))
    expect(r.verdikt).toBe('offen')
    expect(r.gruende).toHaveLength(1)
    expect(r.gruende[0]).toContain('2 Belege mit ungeklärter ausländischer USt')
  })

  it('genau 1 Auslands-USt-Beleg -> "1 Beleg" im Singular (nicht "1 Belege")', () => {
    const r = assessEinreichbarkeit(makeResponse({ reviewCount: 1, reviewUst: 50 }))
    expect(r.gruende).toHaveLength(1)
    expect(r.gruende[0]).toContain('1 Beleg mit ungeklärter ausländischer USt')
    expect(r.gruende[0]).not.toContain('1 Belege')
  })

  it('beide Maengel -> offen mit zwei Gruenden', () => {
    const r = assessEinreichbarkeit(makeResponse({ ausgangAktuellCount: 1, reviewCount: 1 }))
    expect(r.verdikt).toBe('offen')
    expect(r.gruende).toHaveLength(2)
  })

  it('betrag_unbekannt ist im aktuell.count enthalten und blockiert einreichbar', () => {
    // count=2 enthaelt bereits die 2 betrag_unbekannt (Backend-Semantik) -> offen.
    const r = assessEinreichbarkeit(makeResponse({ ausgangAktuellCount: 2, betragUnbekanntCount: 2 }))
    expect(r.verdikt).toBe('offen')
  })
})

describe('buildUstvaForm', () => {
  const ausgang: TaxClassificationResponse['ustva']['ausgang'] = [
    { kz_base: '43', kz_tax: null, label: 'Steuerfreie Ausfuhr Drittland (KZ 43)', kategorie: 'steuerfrei', count: 5, bemessung: 2000, steuer: 0, ust_gebucht: 0, in_zahllast: false },
    { kz_base: '81', kz_tax: null, label: 'Inland 19 %', kategorie: 'steuerpflichtig', count: 10, bemessung: 10000, steuer: 1900, ust_gebucht: 1900, in_zahllast: true },
    { kz_base: '46', kz_tax: '47', label: '§ 13b EU-Leistung', kategorie: 'reverse_charge', count: 2, bemessung: 1000, steuer: 190, ust_gebucht: 0, in_zahllast: true },
  ]

  it('sortiert nach kanonischer KZ-Reihenfolge (81 vor 43 vor 46/47)', () => {
    const form = buildUstvaForm(makeResponse({ ausgang }))
    const ausgangsKz = form.filter(z => !['66', '83'].includes(z.kz)).map(z => z.kz)
    expect(ausgangsKz).toEqual(['81', '43', '46/47'])
  })

  it('steuerfreie Zeile hat keine Steuer (null), aber Bemessung', () => {
    const form = buildUstvaForm(makeResponse({ ausgang }))
    const frei = form.find(z => z.kz === '43')!
    expect(frei.steuer).toBeNull()
    expect(frei.bemessung).toBe(2000)
    expect(frei.inZahllast).toBe(false)
  })

  it('reverse_charge wird als kombinierte KZ 46/47 dargestellt', () => {
    const form = buildUstvaForm(makeResponse({ ausgang }))
    const rc = form.find(z => z.kz === '46/47')!
    expect(rc.gruppe).toBe('reverse_charge')
    expect(rc.inZahllast).toBe(true)
  })

  it('haengt immer die festen Summenzeilen KZ 66 (negativ) und KZ 83 an', () => {
    const form = buildUstvaForm(makeResponse({ summen: { vorsteuer_kz66: 500, vorsteuer_total: 500, zahllast: 1590 } }))
    const vst = form.find(z => z.kz === '66')!
    const erg = form.find(z => z.kz === '83')!
    expect(vst.steuer).toBe(-500)
    expect(erg.steuer).toBe(1590)
    expect(erg.gruppe).toBe('ergebnis')
    // KZ 83 ist die letzte Zeile.
    expect(form[form.length - 1].kz).toBe('83')
  })

  it('KZ 66 enthaelt NUR vorsteuer_kz66; ig.-Erwerb-Vorsteuer steht separat in KZ 61', () => {
    // Periode mit ig. Erwerb: total 800 (66:500 + 61:300). KZ 66 darf NICHT 800 sein.
    const form = buildUstvaForm(makeResponse({
      summen: { vorsteuer_kz66: 500, igerwerb_vorsteuer_kz61: 300, vorsteuer_total: 800, zahllast: 200 },
    }))
    const vst66 = form.find(z => z.kz === '66')!
    const vst61 = form.find(z => z.kz === '61')!
    expect(vst66.steuer).toBe(-500)
    expect(vst61.steuer).toBe(-300)
    expect(vst61.gruppe).toBe('vorsteuer')
    // Summe der Vorsteuer-Zeilen = -vorsteuer_total -> konsistent zur Zahllast.
    expect(vst66.steuer! + vst61.steuer!).toBe(-800)
  })

  it('ohne ig. Erwerb (genau 0) erscheint KEINE KZ-61-Zeile', () => {
    const form = buildUstvaForm(makeResponse({ summen: { vorsteuer_kz66: 500, vorsteuer_total: 500 } }))
    expect(form.find(z => z.kz === '61')).toBeUndefined()
  })

  it('negative ig.-Erwerb-Vorsteuer (Korrektur) erscheint trotzdem in KZ 61', () => {
    // -100 steckt in vorsteuer_total und beeinflusst KZ 83 -> muss sichtbar sein.
    const form = buildUstvaForm(makeResponse({
      summen: { vorsteuer_kz66: 500, igerwerb_vorsteuer_kz61: -100, vorsteuer_total: 400, zahllast: 600 },
    }))
    const vst61 = form.find(z => z.kz === '61')!
    expect(vst61.steuer).toBe(100) // -(-100)
  })

  it('negative Zahllast -> KZ 83 als Erstattung gelabelt', () => {
    const form = buildUstvaForm(makeResponse({ summen: { zahllast: -300 } }))
    const erg = form.find(z => z.kz === '83')!
    expect(erg.label).toContain('Überschuss')
  })

  it('OSS erscheint nur nachrichtlich, wenn Belege vorhanden', () => {
    const ohne = buildUstvaForm(makeResponse({ oss: { count: 0 } }))
    expect(ohne.find(z => z.kz === '45')).toBeUndefined()
    const mit = buildUstvaForm(makeResponse({ oss: { count: 3, bemessung: 5000, ust_bestimmungsland: 1050 } }))
    const oss = mit.find(z => z.kz === '45')!
    expect(oss.nachrichtlich).toBe(true)
    expect(oss.inZahllast).toBe(false)
  })
})
