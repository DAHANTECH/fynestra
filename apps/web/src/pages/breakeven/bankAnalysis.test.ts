import { describe, it, expect } from 'vitest'
import { isFixedCandidate } from './BankAnalysisView'
import type { BankGroup } from '@/lib/api/breakeven'

const g = (p: Partial<BankGroup>): BankGroup => ({
  name: 'X', iban: '', type: 'wiederkehrend', cadence: 'monatlich', stable: true,
  occurrences: 6, months: 6, amount_typical: 100, amount_min: 100, amount_max: 100,
  amount_monthly: 100, total: -600, confidence: 'hoch', sample_zweck: '',
  first_date: '2026-01-01', last_date: '2026-06-01', transactions: [],
  ...p,
})

describe('isFixedCandidate (Fixkosten-Eignung)', () => {
  it('waehlt stabile monatliche wiederkehrende Posten mit hoher Konfidenz vor', () => {
    expect(isFixedCandidate(g({}))).toBe(true)
  })
  it('schliesst Nicht-wiederkehrende Typen immer aus', () => {
    for (const type of ['einmalig', 'steuer_termin', 'karten_sammel', 'umbuchung_entnahme', 'einzahlung'] as const) {
      expect(isFixedCandidate(g({ type }))).toBe(false)
    }
  })
  it('schliesst unregelmaessigen Takt aus (keine erkennbare Wiederkehr)', () => {
    expect(isFixedCandidate(g({ cadence: 'unregelmaessig' }))).toBe(false)
  })
  it('schliesst niedrige Konfidenz aus (zu unsicher fuer Vorauswahl)', () => {
    expect(isFixedCandidate(g({ confidence: 'niedrig' }))).toBe(false)
  })
  it('schliesst schwankende Posten aus der Vorauswahl aus (Codex P2)', () => {
    expect(isFixedCandidate(g({ stable: false }))).toBe(false)
    expect(isFixedCandidate(g({ stable: null }))).toBe(false)
  })
  it('akzeptiert stabile quartalsweise/jaehrliche wiederkehrende Posten mit mittlerer Konfidenz', () => {
    expect(isFixedCandidate(g({ cadence: 'quartalsweise', confidence: 'mittel', stable: true }))).toBe(true)
    expect(isFixedCandidate(g({ cadence: 'jaehrlich', confidence: 'mittel', stable: true }))).toBe(true)
  })
})
