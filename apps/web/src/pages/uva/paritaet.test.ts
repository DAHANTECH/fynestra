import { describe, expect, it } from 'vitest'
import type { ParitaetAntwort } from '@/lib/api/ustvaParitaet'
import { eigenerRechnerGesperrt, istMonatszeitraum, paritaetStatustexte, passendeParitaet } from './paritaet'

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
    const antwort: ParitaetAntwort = { monat: '2031-04', ergebnis: 'gleich', soll_quelle: null, kennzahlen: [], paket_gate_rot: false }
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
