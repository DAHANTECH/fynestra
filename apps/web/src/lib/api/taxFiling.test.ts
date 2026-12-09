import { describe, it, expect } from 'vitest'
import {
  filingKey, buildFilingIndex, nachweisHref,
  filingHasStatus, filingIsDone, filingStatusLabel,
  type Filing,
} from './taxFiling'

describe('filingKey', () => {
  it('baut den Monats-Schluessel (M-Praefix)', () => {
    expect(filingKey({ country: 'DE', kind: 'uva', periodYear: 2025, periodKind: 'monat', periodIndex: 12 }))
      .toBe('DE:uva:2025:M12')
  })

  it('baut den Quartals-Schluessel (Q-Praefix)', () => {
    expect(filingKey({ country: 'DE', kind: 'oss', periodYear: 2026, periodKind: 'quartal', periodIndex: 1 }))
      .toBe('DE:oss:2026:Q1')
  })

  it('baut den Jahres-Schluessel (Y-Praefix)', () => {
    expect(filingKey({ country: 'DE', kind: 'erk_est', periodYear: 2024, periodKind: 'jahr', periodIndex: 1 }))
      .toBe('DE:erk_est:2024:Y1')
  })

  it('trennt kind und country (gleiche Periode, verschiedene Frist = verschiedener Schluessel)', () => {
    const uva = filingKey({ country: 'DE', kind: 'uva', periodYear: 2026, periodKind: 'quartal', periodIndex: 1 })
    const gewst = filingKey({ country: 'DE', kind: 'gewst_vz', periodYear: 2026, periodKind: 'quartal', periodIndex: 1 })
    expect(uva).not.toBe(gewst)
  })
})

describe('buildFilingIndex', () => {
  const mk = (over: Partial<Filing>): Filing => ({
    idempotenz_key: 'x', country: 'DE', kind: 'uva', period_year: 2026, period_kind: 'monat',
    period_index: 1, status: 'eingereicht', erledigt_am: '2026-02-10',
    eingereicht_am: '2026-02-10', bezahlt_am: null, faellig_at_filing: null,
    rule_version: null, nachweis_ref: null, note: null, created_at: '2026-02-10', updated_at: null,
    ...over,
  })

  it('indiziert per Strukturfeldern, nicht per Backend-key (Lookup matcht berechnete Frist)', () => {
    const filings = [
      mk({ kind: 'uva', period_year: 2025, period_kind: 'monat', period_index: 12 }),
      mk({ kind: 'gewst_vz', status: 'bezahlt', period_year: 2026, period_kind: 'quartal', period_index: 1 }),
      mk({ kind: 'erk_est', status: 'eingereicht', period_year: 2024, period_kind: 'jahr', period_index: 1 }),
    ]
    const idx = buildFilingIndex(filings)
    expect(idx.has(filingKey({ country: 'DE', kind: 'uva', periodYear: 2025, periodKind: 'monat', periodIndex: 12 }))).toBe(true)
    expect(idx.get(filingKey({ country: 'DE', kind: 'gewst_vz', periodYear: 2026, periodKind: 'quartal', periodIndex: 1 }))?.status).toBe('bezahlt')
    expect(idx.get(filingKey({ country: 'DE', kind: 'erk_est', periodYear: 2024, periodKind: 'jahr', periodIndex: 1 }))?.status).toBe('eingereicht')
    expect(idx.size).toBe(3)
  })
})

describe('filing status helpers', () => {
  const mk = (over: Partial<Filing>): Filing => ({
    idempotenz_key: 'x', country: 'DE', kind: 'uva', period_year: 2026, period_kind: 'monat',
    period_index: 1, status: 'eingereicht', erledigt_am: '2026-02-10',
    eingereicht_am: null, bezahlt_am: null, faellig_at_filing: null,
    rule_version: null, nachweis_ref: null, note: null, created_at: '2026-02-10', updated_at: null,
    ...over,
  })

  it('erlaubt eingereicht und bezahlt gleichzeitig', () => {
    const filing = mk({ status: 'bezahlt', eingereicht_am: '2026-02-10', bezahlt_am: '2026-02-12' })
    expect(filingHasStatus(filing, 'eingereicht')).toBe(true)
    expect(filingHasStatus(filing, 'bezahlt')).toBe(true)
    expect(filingIsDone(filing)).toBe(true)
    expect(filingStatusLabel(filing)).toBe('eingereicht + bezahlt')
  })

  it('bleibt rueckwaertskompatibel zu alten API-Zeilen ohne Doppelstatus-Spalten', () => {
    const filing = mk({ status: 'bezahlt', eingereicht_am: undefined, bezahlt_am: undefined })
    expect(filingHasStatus(filing, 'eingereicht')).toBe(false)
    expect(filingHasStatus(filing, 'bezahlt')).toBe(true)
    expect(filingStatusLabel(filing)).toBe('bezahlt')
  })
})

describe('nachweisHref', () => {
  it('verlinkt Google Drive URLs direkt', () => {
    expect(nachweisHref('https://drive.google.com/file/d/abc/view')).toBe('https://drive.google.com/file/d/abc/view')
  })

  it('verlinkt lokal hochgeladene Nachweise ueber die API', () => {
    expect(nachweisHref('upload:abc123-nachweis.pdf')).toBe('/api/tax-filing/nachweis-file/abc123-nachweis.pdf')
  })

  it('gibt fuer alte Freitext-Nachweise keinen Link zurueck', () => {
    expect(nachweisHref('ELSTER TT-123')).toBeNull()
  })
})
