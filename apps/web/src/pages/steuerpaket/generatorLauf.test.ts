import { describe, expect, it } from 'vitest'
import { bestätigungPasst, generatorErgebnistext, generatorStatusfarbe, generatorZeitraum } from './generatorLauf'
import { kennzahlAnzeige } from '@/pages/uva/paritaet'

describe('Zeitraum des Generators', () => {
  it('bildet Monate und Quartale', () => {
    expect(generatorZeitraum('monat', 2026, 1)).toBe('2026-01')
    expect(generatorZeitraum('monat', 2026, 12)).toBe('2026-12')
    expect(generatorZeitraum('quartal', 2026, 3)).toBe('2026-Q3')
  })
  it('weist nicht unterstützte Zeiträume ab', () => {
    expect(generatorZeitraum('jahr', 2026, 1)).toBeNull()
    expect(generatorZeitraum('monat', 2026, 13)).toBeNull()
    expect(generatorZeitraum('monat', 2026, 0)).toBeNull()
    expect(generatorZeitraum('quartal', 2026, 5)).toBeNull()
    expect(generatorZeitraum('quartal', 2026, 1.5)).toBeNull()
    expect(generatorZeitraum('monat', NaN, 1)).toBeNull()
  })
})

it('verlangt eine exakte Bestätigung ohne Leerzeichen', () => {
  expect(bestätigungPasst('2026-Q3', '2026-Q3')).toBe(true)
  for (const eingabe of ['', '2026-Q2', '2026-Q3 ', ' 2026-Q3', '2026-q3']) {
    expect(bestätigungPasst('2026-Q3', eingabe)).toBe(false)
  }
  expect(bestätigungPasst(null, '')).toBe(false)
  expect(bestätigungPasst('2026-13', '2026-13')).toBe(false)
})

it('unterscheidet Probelauf, Echtlauf und blockierte Pakete', () => {
  expect(generatorErgebnistext({ art: 'probelauf', ergebnis: 'ok' })).toContain('keine Drive-Ablage')
  expect(generatorErgebnistext({ art: 'echtlauf', ergebnis: 'ok' })).toContain('Google Drive abgelegt')
  expect(generatorErgebnistext({ art: 'echtlauf', ergebnis: 'gate_rot' })).toContain('nicht versandfertig')
  expect(generatorErgebnistext({ art: 'probelauf', ergebnis: 'fehler' })).toContain('Ausgabe prüfen')
  expect(generatorStatusfarbe).toEqual({ ok: 'var(--color-success)', gate_rot: 'var(--color-warning)', fehler: 'var(--color-danger)' })
})

it('zeigt Kennzahlen deutsch und ohne Rundung', () => {
  expect(kennzahlAnzeige('12345678901234567890.000001')).toBe('12.345.678.901.234.567.890,000001')
})
