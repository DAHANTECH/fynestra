import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import type { FinanceCockpitSummaryResponse } from '@/lib/api/financeCockpit'
import { geschaeftsverlaufDaten, geschaeftsverlaufJahre } from './geschaeftsverlaufDaten'

const ordner = new URL('../../../public/demo-daten/', import.meta.url)
const index = JSON.parse(readFileSync(new URL('index.json', ordner), 'utf8')) as Record<string, string>
function summary(jahr: number): FinanceCockpitSummaryResponse {
  return JSON.parse(readFileSync(new URL(index[`GET /finance-cockpit/summary?year=${jahr}`], ordner), 'utf8')).body
}

// Die aufgenommenen API-Antworten prüfen zugleich den tatsächlichen Datenvertrag.
describe('Geschäftsverlauf aus Summary-Antworten', () => {
  it('übernimmt zwölf Kontoflussmonate und getrennte Nettojahressummen', () => {
    const quelle = summary(2025)
    const daten = geschaeftsverlaufDaten([2025], { 2025: quelle })
    expect(daten.monate[2025].ein).toEqual(quelle.months.map(m => m.bank_inflow))
    expect(daten.monate[2025].aus).toEqual(quelle.months.map(m => m.bank_outflow))
    expect(daten.monate[2025].ein).toHaveLength(12)
    expect(daten.jahre[2025]).toEqual({
      ein: quelle.months.reduce((summe, m) => summe + m.revenue_netto, 0),
      aus: quelle.months.reduce((summe, m) => summe + (m.business_expenses_netto ?? 0), 0),
      gewinn: quelle.preliminary_result, steuer: null, teiljahr_bis: null,
    })
    expect(daten.jahre[2025].ein).not.toBe(quelle.total_bank_inflow)
  })

  it('begrenzt das Teiljahr anhand des Datenstands ohne Hochrechnung oder Dezembernullen', () => {
    const quelle = summary(2026)
    const daten = geschaeftsverlaufDaten([2026], { 2026: quelle })
    expect(daten.jahre[2026].teiljahr_bis).toBe(11)
    expect(daten.monate[2026].ein).toHaveLength(11)
    expect(daten.monate[2026].aus).toHaveLength(11)
    expect(daten.jahre[2026].gewinn).toBe(quelle.preliminary_result)
  })

  it('erhält fehlende, noch ladende und falsche Jahresantworten als Lücken', () => {
    const daten = geschaeftsverlaufDaten([2024, 2025, 2026], { 2025: undefined, 2026: summary(2025) })
    expect(daten).toEqual({ years: [2024, 2025, 2026], jahre: {}, monate: {} })
  })

  it('zeichnet eine leere API-Antwort nicht als Nulljahr', () => {
    const quelle = summary(2025)
    quelle.bank_booking_count = 0
    quelle.bank_covered_months = []
    quelle.bank_period_end = null
    quelle.data_sources = []
    quelle.effective_statement_totals = { ...quelle.effective_statement_totals, status: 'missing', revenue_netto: null, business_expenses_netto: null, preliminary_result: null }
    quelle.months = quelle.months.map(m => ({ ...m, bank_inflow: 0, bank_outflow: 0, revenue_netto: 0, business_expenses_netto: null, preliminary_result: null }))
    expect(geschaeftsverlaufDaten([2025], { 2025: quelle })).toEqual({ years: [2025], jahre: {}, monate: {} })
  })

  it('behält belegte Nullmonate bei und zeichnet fehlende Monate nicht als Null', () => {
    const quelle = summary(2025)
    quelle.months[1].bank_inflow = 0
    quelle.months[1].bank_outflow = 0
    quelle.bank_covered_months = quelle.bank_covered_months.filter(m => m !== 2)
    expect(geschaeftsverlaufDaten([2025], { 2025: quelle }).monate[2025].ein[1]).toBe(0)
    quelle.data_sources = []
    expect(geschaeftsverlaufDaten([2025], { 2025: quelle }).monate[2025].ein[1]).toBeNull()
    quelle.months = quelle.months.filter(m => m.month !== 3)
    expect(geschaeftsverlaufDaten([2025], { 2025: quelle }).monate[2025].ein[2]).toBeNull()
  })

  it('zeigt Jahreswerte auch ohne Bankdaten', () => {
    const quelle = summary(2025)
    quelle.bank_booking_count = 0
    quelle.bank_covered_months = []
    quelle.bank_period_end = null
    quelle.data_sources = quelle.data_sources.filter(s => s.data_domain !== 'bank_transactions')
    const daten = geschaeftsverlaufDaten([2025], { 2025: quelle })
    expect(daten.monate[2025]).toBeUndefined()
    expect(daten.jahre[2025].gewinn).toBe(quelle.preliminary_result)
  })

  it('ersetzt unbekannte Ausgaben und Gewinne nicht durch Teilsummen oder Null', () => {
    const quelle = summary(2025)
    quelle.effective_statement_totals.status = 'incomplete'
    quelle.effective_statement_totals.business_expenses_netto = null
    quelle.effective_statement_totals.preliminary_result = null
    quelle.preliminary_result = null
    const daten = geschaeftsverlaufDaten([2025], { 2025: quelle })
    expect(daten.jahre[2025].aus).toBeNull()
    expect(daten.jahre[2025].gewinn).toBeNull()
    expect(daten.jahre[2025].steuer).toBeNull()
  })

  it('ordnet unsortierte Monatsantworten nach Monatsnummer und übernimmt negative Ergebnisse', () => {
    const quelle = summary(2025)
    quelle.months.reverse()
    quelle.preliminary_result = -75
    const daten = geschaeftsverlaufDaten([2025], { 2025: quelle })
    expect(daten.monate[2025].ein[0]).toBe(quelle.months.find(m => m.month === 1)?.bank_inflow)
    expect(daten.jahre[2025].gewinn).toBe(-75)
  })

  it('lädt alle bekannten Jahre sowie Auswahl und Vorjahr ohne Duplikate', () => {
    expect(geschaeftsverlaufJahre([2026, 2025, 2025], 2023)).toEqual([2022, 2023, 2025, 2026])
  })
})
