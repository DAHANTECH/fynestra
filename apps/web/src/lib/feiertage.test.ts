import { describe, it, expect } from 'vitest'
import { ostersonntag, feiertage, naechsterWerktag } from './feiertage'

// Helfer: ISO eines Date in UTC.
const iso = (d: Date) => d.toISOString().slice(0, 10)

describe('ostersonntag (Computus)', () => {
  it('berechnet bekannte Ostersonntage', () => {
    expect(iso(ostersonntag(2024))).toBe('2024-03-31')
    expect(iso(ostersonntag(2025))).toBe('2025-04-20')
    expect(iso(ostersonntag(2026))).toBe('2026-04-05')
  })
})

describe('feiertage Berlin', () => {
  const fei = feiertage(2026, 'BE')
  it('enthaelt die beweglichen Feiertage korrekt (Easter-basiert)', () => {
    expect(fei.get('2026-04-03')).toBe('Karfreitag')
    expect(fei.get('2026-04-06')).toBe('Ostermontag')
    expect(fei.get('2026-05-14')).toBe('Christi Himmelfahrt')
    expect(fei.get('2026-05-25')).toBe('Pfingstmontag')
  })
  it('enthaelt den Berlin-spezifischen Frauentag', () => {
    expect(fei.get('2026-03-08')).toBe('Internationaler Frauentag')
  })
  it('andere Bundeslaender bekommen den Frauentag NICHT (nur bundeseinheitlicher Satz)', () => {
    const by = feiertage(2026, 'BY')
    expect(by.get('2026-03-08')).toBeUndefined()
    expect(by.get('2026-01-01')).toBe('Neujahr') // bundeseinheitlich bleibt
  })
})

describe('naechsterWerktag (§108 Abs.3 AO)', () => {
  it('verschiebt Samstag auf Montag', () => {
    expect(naechsterWerktag('2026-01-10', 'BE')).toEqual({ faellig: '2026-01-12', verschoben: true, grund: 'Samstag' })
  })
  it('verschiebt Sonntag auf Montag', () => {
    expect(naechsterWerktag('2026-05-10', 'BE')).toEqual({ faellig: '2026-05-11', verschoben: true, grund: 'Sonntag' })
  })
  it('verschiebt ueber eine Feiertags-/Wochenend-Kette (Karfreitag -> Dienstag nach Ostern)', () => {
    // 03.04 Karfreitag, 04 Sa, 05 So, 06 Ostermontag -> 07.04 Dienstag
    expect(naechsterWerktag('2026-04-03', 'BE')).toEqual({ faellig: '2026-04-07', verschoben: true, grund: 'Feiertag (Karfreitag)' })
  })
  it('benennt den Feiertag als Verschiebungsgrund (Tag der Arbeit, Fr -> Mo)', () => {
    expect(naechsterWerktag('2026-05-01', 'BE')).toEqual({ faellig: '2026-05-04', verschoben: true, grund: 'Feiertag (Tag der Arbeit)' })
  })
  it('laesst einen Werktag unveraendert', () => {
    expect(naechsterWerktag('2026-03-10', 'BE')).toEqual({ faellig: '2026-03-10', verschoben: false })
  })
})
