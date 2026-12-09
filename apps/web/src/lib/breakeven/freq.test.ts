import { describe, it, expect } from 'vitest'
import { freqOf } from './freq'

// Byte-treue Faelle mit erfundenen FIRM_MONTHLY-Daten (= freqOf im Original-Tool).
describe('freqOf', () => {
  it('monatlich: viele Buchungen (n25>=10)', () => {
    const f = freqOf('Beispiel CRM 05', false, '') // m25: 11 Monate, m26: 5
    expect(f.t).toBe('monatlich')
    expect(f.cat).toBe('mon')
    expect(f.n25).toBe(11)
    expect(f.n26).toBe(5)
  })

  it('monatlich via n26>=5 (Beispiel CRM 25)', () => {
    const f = freqOf('Beispiel CRM 25', false, '') // m25: 9, m26: 6
    expect(f.t).toBe('monatlich')
    expect(f.cat).toBe('mon')
  })

  it('mehrmals/J: 3-9 Buchungen, cat jahr (Beispiel Web 15)', () => {
    const f = freqOf('Beispiel Web 15', false, '') // m25: 3 (60/400/220), m26: 1
    expect(f.t).toBe('mehrmals/J')
    expect(f.cat).toBe('jahr')
  })

  it('jährlich: 1-2 Buchungen, kein 12-Monats-Gap (Beispiel Web 24)', () => {
    const f = freqOf('Beispiel Web 24', false, '')
    expect(f.t).toBe('jährlich')
    expect(f.cat).toBe('jahr')
  })

  it('einmalig: nur frueh 2025, >12 Monate her ohne Wiederholung (Beispiel Web 45)', () => {
    const f = freqOf('Beispiel Web 45', false, '') // m25[0]=16, sonst nichts
    expect(f.t).toBe('einmalig')
    expect(f.cat).toBe('once')
    expect(f.r).toBe(false)
  })

  it('keine Monatsdaten (Custom mkey "") -> leer', () => {
    const f = freqOf('', false, '')
    expect(f.t).toBe('')
    expect(f.cat).toBe('')
    expect(f.r).toBeNull()
  })

  it('once-Override schlaegt die Monatsdaten (einmalig)', () => {
    const f = freqOf('Beispiel CRM 05', true, '') // trotz monatlicher Daten
    expect(f.t).toBe('einmalig')
    expect(f.cat).toBe('once')
    expect(f.r).toBe(false)
  })

  it('varies: stark schwankende Betraege erkannt (Beispielentwicklung)', () => {
    const f = freqOf('Beispiel Entwicklung 01', false, '')
    expect(f.t).toBe('monatlich')
    expect(f.varies).toBe(true)
  })

  // B4: expliziter freq_override hat Vorrang vor Ableitung UND once.
  it('freq_override jahr: Custom-Posten ohne Historie wird jaehrlich (Compliance-Fall)', () => {
    const f = freqOf('', false, 'jahr') // mkey '' -> sonst leer, Override erzwingt jaehrlich
    expect(f.t).toBe('jährlich')
    expect(f.cat).toBe('jahr')
    expect(f.r).toBe(true)
  })

  it('freq_override mon schlaegt die Ableitung (Beispiel Web 45 waere einmalig)', () => {
    const f = freqOf('Beispiel Web 45', false, 'mon')
    expect(f.t).toBe('monatlich')
    expect(f.cat).toBe('mon')
  })

  it('freq_override once schlaegt monatliche Daten, auch ohne once-Flag', () => {
    const f = freqOf('Beispiel CRM 05', false, 'once')
    expect(f.t).toBe('einmalig')
    expect(f.cat).toBe('once')
    expect(f.r).toBe(false)
  })

  it('freq_override leer = Auto (bisheriges Verhalten unveraendert)', () => {
    const f = freqOf('Beispiel CRM 05', false, '')
    expect(f.t).toBe('monatlich')
  })

  it('Custom-Posten ohne Legacy (mkey=\'\') leitet Rhythmus aus month_amounts ab', () => {
    // Importierter Posten ohne FIRM_MONTHLY-Referenz: monatliche Bankdaten -> 'monatlich' statt '-'.
    const monthly = { '25': Array(12).fill(50), '26': Array(6).fill(50) }
    expect(freqOf('', false, '', monthly).cat).toBe('mon')
    // Ohne month_amounts bleibt es unklassifiziert (byte-treu).
    expect(freqOf('', false, '').cat).toBe('')
    // Legacy-Referenz hat Vorrang: month_amounts wird ignoriert, wenn FIRM_MONTHLY[mkey] existiert.
    expect(freqOf('Beispiel CRM 05', false, '', { '25': [1], '26': [1] }).t).toBe('monatlich')
    // 2024-only-Importposten (nur '24', Monatsansicht kennt jetzt 2024) wird ebenfalls klassifiziert.
    expect(freqOf('', false, '', { '24': Array(12).fill(50) }).cat).toBe('mon')
  })
})
