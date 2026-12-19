import { describe, expect, it } from 'vitest'
import type { ParitaetAntwort, Steuerfall, SteuerfallKennzahl } from '@/lib/api/ustvaParitaet'
import { eigenerRechnerGesperrt, istMonatszeitraum, kennzahlAnzeige, paritaetStatustexte, passendeParitaet, steuerfallGruppen, steuerfallLabel, steuerfallPasstZurKennzahl } from './paritaet'

describe('Sperre des eigenen UStVA-Rechners', () => {
  it('gibt ausschließlich bei ausdrücklich nicht eingerichtetem Generator frei', () => {
    expect(eigenerRechnerGesperrt({ data: { generator_eingerichtet: false }, isError: false, isFetching: false })).toBe(false)
    expect(eigenerRechnerGesperrt({ data: { generator_eingerichtet: true }, isError: false, isFetching: false })).toBe(true)
    expect(eigenerRechnerGesperrt({ isError: false, isFetching: false })).toBe(true)
    expect(eigenerRechnerGesperrt({ data: { generator_eingerichtet: false }, isError: true, isFetching: false })).toBe(true)
    expect(eigenerRechnerGesperrt({ data: { generator_eingerichtet: false }, isError: false, isFetching: true })).toBe(true)
  })
})

describe('Paritätsanzeige', () => {
  it('übersetzt sämtliche Status', () => {
    expect(paritaetStatustexte).toEqual({
      gleich: 'gleich', abweichend: 'abweichend', nicht_geprueft: 'nicht geprüft',
      kein_soll: 'kein Sollwert', fehlt_im_generator: 'fehlt im Generator',
    })
  })
  it('zeigt nur die Antwort zum aktuell ausgewählten Monat', () => {
    const antwort: ParitaetAntwort = { monat: '2031-04', ergebnis: 'gleich', soll_quelle: null, kennzahlen: [], paket_gate_rot: false, steuerfaelle: null, steuerfaelle_hinweis: null }
    expect(passendeParitaet(antwort, '2031-04')).toBe(antwort)
    expect(passendeParitaet(antwort, '2031-05')).toBeUndefined()
    expect(passendeParitaet(antwort, '2031-Q2')).toBeUndefined()
    expect(passendeParitaet(undefined, '2031-04')).toBeUndefined()
  })
  it('erlaubt nur Monatszeiträume', () => {
    expect(istMonatszeitraum('2031-12')).toBe(true)
    for (const wert of ['2031-Q1', '2031', '2031-00', '2031-13', '2031-4']) {
      expect(istMonatszeitraum(wert)).toBe(false)
    }
  })
})

describe('kennzahlAnzeige', () => {
  it('formatiert deutsch, ohne zu runden oder zu kürzen', () => {
    expect(kennzahlAnzeige(null)).toBe('–')
    expect(kennzahlAnzeige('50828')).toBe('50.828')
    expect(kennzahlAnzeige('19.0')).toBe('19,00')
    expect(kennzahlAnzeige('-1234.5')).toBe('-1.234,50')
    expect(kennzahlAnzeige('0.123')).toBe('0,123')
    expect(kennzahlAnzeige('1E+2')).toBe('1E+2')
  })
})


const kennzahlarten: SteuerfallKennzahl[] = ['81', '86', '41', '43', 'AT', 'OSS', 'unklar', 'ohne_satz', 'unbekannt']
function steuerfall(werte: Partial<Steuerfall> = {}): Steuerfall {
  return {
    bestellung: '1001', monat: '2031-04', kz: '81', netto: '0.1', ust: null, brutto: '0.2',
    land: null, zahltag: null, quelle: 'automatik', zahltag_korrigiert: false, teilsendung: false, nachweis: null,
    ...werte,
  }
}
function kennzahl(kz: string, ist: string | null): ParitaetAntwort['kennzahlen'] {
  return [{ kz, ist, soll: null, differenz: null, status: 'kein_soll' }]
}

describe('Steuerfälle', () => {
  it('beschriftet alle Kennzahlarten', () => {
    expect(kennzahlarten.map(steuerfallLabel)).toEqual([
      'Inland 19 %', 'Inland 7 %', 'innergem. Lieferung', 'Ausfuhr', 'AT-UVA',
      'OSS', 'Satz unklar', 'ohne Steuersatz', 'Land unbekannt',
    ])
  })
  it('gruppiert in fester Reihenfolge und sortiert Bestellungen ohne die Eingabe zu ändern', () => {
    const faelle = [...kennzahlarten].reverse().flatMap(kz => [
      steuerfall({ kz, bestellung: '1002' }), steuerfall({ kz, bestellung: '1001' }),
    ])
    const vorher = JSON.stringify(faelle)
    const gruppen = steuerfallGruppen(faelle)
    expect(gruppen.map(gruppe => gruppe.kz)).toEqual(kennzahlarten)
    for (const gruppe of gruppen) {
      expect(gruppe.anzahl).toBe(2)
      expect(gruppe.faelle.map(fall => fall.bestellung)).toEqual(['1001', '1002'])
      expect(gruppe.summe).toBe(['AT', 'OSS', 'unbekannt'].includes(gruppe.kz) ? '0.4' : '0.2')
    }
    expect(JSON.stringify(faelle)).toBe(vorher)
    expect(steuerfallGruppen([])).toEqual([])
  })
  it.each([
    ['0.1', '0.2', '0.3'], ['-0.1', '-0.2', '-0.3'], ['1.23', '-2.345', '-1.115'],
    ['-0.01', '0.01', '0.00'], ['-12', '2', '-10'],
    ['123456789012345678901234567890.000000000001', '0.000000000002', '123456789012345678901234567890.000000000003'],
  ])('summiert %s und %s exakt als %s', (a, b, summe) => {
    expect(steuerfallGruppen([steuerfall({ netto: a }), steuerfall({ netto: b })])[0].summe).toBe(summe)
  })
  it('weist fehlende Beträge als unbekannte Summe aus', () => {
    expect(steuerfallGruppen([steuerfall(), steuerfall({ netto: null })])[0].summe).toBeNull()
    expect(steuerfallGruppen([steuerfall({ kz: 'OSS', brutto: null })])[0].summe).toBeNull()
  })
  it.each(['81', '86', '41', '43'] as const)('gleicht %s ausschließlich mit Ist ab und schneidet Richtung null ab', kz => {
    expect(steuerfallPasstZurKennzahl(kz, '123.999', kennzahl(kz, '123'))).toBe(true)
    expect(steuerfallPasstZurKennzahl(kz, '-123.999', kennzahl(kz, '-123.00'))).toBe(true)
    expect(steuerfallPasstZurKennzahl(kz, '-0.999', kennzahl(kz, '0'))).toBe(true)
    expect(steuerfallPasstZurKennzahl(kz, '123.999', kennzahl(kz, '123.5'))).toBe(false)
    expect(steuerfallPasstZurKennzahl(kz, '-123.999', kennzahl(kz, '-124'))).toBe(false)
    expect(steuerfallPasstZurKennzahl(kz, '123', kennzahl(kz, null))).toBe(false)
    expect(steuerfallPasstZurKennzahl(kz, null, kennzahl(kz, '0'))).toBe(false)
    expect(steuerfallPasstZurKennzahl(kz, '0', [])).toBe(false)
  })
  it('vergleicht auch große und exponentiell geschriebene Generatorwerte exakt', () => {
    expect(steuerfallPasstZurKennzahl('81', '123456789012345678901234567890.99', kennzahl('81', '123456789012345678901234567890'))).toBe(true)
    expect(steuerfallPasstZurKennzahl('81', '100.99', kennzahl('81', '1E+2'))).toBe(true)
    expect(steuerfallPasstZurKennzahl('81', '-12.99', kennzahl('81', '-120E-1'))).toBe(true)
    expect(steuerfallPasstZurKennzahl('81', '0.1', kennzahl('81', '1E-1'))).toBe(false)
    expect(steuerfallPasstZurKennzahl('81', '0.3', kennzahl('81', 'ungültig'))).toBe(false)
  })
  it.each(['AT', 'OSS', 'unklar', 'ohne_satz', 'unbekannt'] as const)('hat für %s kein Kennzahlgegenstück', kz => {
    expect(steuerfallPasstZurKennzahl(kz, '0.3', kennzahl(kz, '0'))).toBeNull()
  })
})
