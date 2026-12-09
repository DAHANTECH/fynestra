import { describe, it, expect } from 'vitest'
import { buildPeriodParams, periodLabel } from './periodLogic'
import type { Period } from '@/lib/api/taxReport'

describe('buildPeriodParams', () => {
  it('gesamt -> undefined (all-time, kein Filter)', () => {
    expect(buildPeriodParams('gesamt', 2025, 2, 5)).toBeUndefined()
  })
  it('jahr -> nur year (kein quarter/month)', () => {
    expect(buildPeriodParams('jahr', 2025, 2, 5)).toEqual({ year: 2025 })
  })
  it('quartal -> year + quarter (Monat ignoriert)', () => {
    expect(buildPeriodParams('quartal', 2025, 3, 5)).toEqual({ year: 2025, quarter: 3 })
  })
  it('monat -> year + month (Quartal ignoriert)', () => {
    expect(buildPeriodParams('monat', 2024, 2, 11)).toEqual({ year: 2024, month: 11 })
  })
  it('nutzt das uebergebene (globale) Jahr, nicht ein lokales', () => {
    expect(buildPeriodParams('quartal', 2023, 1, 1)).toEqual({ year: 2023, quarter: 1 })
  })
})

const P = (over: Partial<Period>): Period => ({
  scoped: true, year: 2025, quarter: null, month: null, von: null, bis: null, ...over,
})

describe('periodLabel', () => {
  it('all-time (scoped=false)', () => {
    expect(periodLabel(P({ scoped: false, year: null }))).toBe('kumuliert über alle erfassten Jahre')
  })
  it('Jahr', () => {
    expect(periodLabel(P({ year: 2025 }))).toBe('Jahr 2025')
  })
  it('Quartal', () => {
    expect(periodLabel(P({ year: 2025, quarter: 2 }))).toBe('Quartal 2/2025')
  })
  it('Monat (deutscher Monatsname, korrekte Umlaute)', () => {
    expect(periodLabel(P({ year: 2025, month: 3 }))).toBe('März 2025')
    expect(periodLabel(P({ year: 2025, month: 12 }))).toBe('Dezember 2025')
  })
  it('Monat hat Vorrang vor Quartal im Label', () => {
    expect(periodLabel(P({ year: 2025, quarter: 2, month: 5 }))).toBe('Mai 2025')
  })
})
