import type { FinanceCockpitSummaryResponse } from '@/lib/api/financeCockpit'

type Wert = number | null
export type GeschaeftsverlaufDaten = {
  years: number[]
  jahre: Record<number, { ein: Wert; aus: Wert; gewinn: Wert; steuer: Wert; teiljahr_bis: number | null }>
  monate: Record<number, { ein: Wert[]; aus: Wert[] }>
}

export function geschaeftsverlaufJahre(jahre: readonly number[], gewählt: number): number[] {
  return [...new Set([...jahre, gewählt, gewählt - 1])].sort((a, b) => a - b)
}

const wert = (value: unknown): Wert => typeof value === 'number' && Number.isFinite(value) ? value : null

/** Fehlende Antworten und fehlende Quellen werden nicht zu Nullreihen. */
export function geschaeftsverlaufDaten(
  jahre: readonly number[],
  summaries: Readonly<Record<number, FinanceCockpitSummaryResponse | undefined>>,
): GeschaeftsverlaufDaten {
  const daten: GeschaeftsverlaufDaten = { years: [...new Set(jahre)].sort((a, b) => a - b), jahre: {}, monate: {} }
  for (const jahr of daten.years) {
    const summary = summaries[jahr]
    if (!summary || summary.year !== jahr) continue
    const zeilen = new Map(summary.months.map(monat => [monat.month, monat]))
    const quellen = summary.data_sources.filter(quelle => quelle.import_status === 'imported')
    const monatsende = (datum: string | null) => {
      if (!datum || !datum.startsWith(`${jahr}-`)) return 0
      const monat = Number(datum.slice(5, 7))
      return monat >= 1 && monat <= 12 ? monat : 0
    }
    const bankquellen = quellen.filter(quelle => quelle.data_domain === 'bank_transactions')
    const bankBis = Math.max(0, monatsende(summary.bank_period_end), ...summary.bank_covered_months,
      ...bankquellen.map(quelle => monatsende(quelle.period_end)))
    if (bankBis && (summary.bank_booking_count > 0 || bankquellen.length > 0)) {
      const abgedeckt = (monat: number) => summary.bank_covered_months.includes(monat)
        || bankquellen.some(quelle => {
          const von = monatsende(quelle.period_start)
          const bis = monatsende(quelle.period_end)
          return von > 0 && monat >= von && monat <= bis
        })
      const reihe = (feld: 'bank_inflow' | 'bank_outflow') => Array.from({ length: bankBis }, (_, index) =>
        abgedeckt(index + 1) ? wert(zeilen.get(index + 1)?.[feld]) : null)
      daten.monate[jahr] = { ein: reihe('bank_inflow'), aus: reihe('bank_outflow') }
    }

    const gesamt = summary.effective_statement_totals
    const geschäftsquellen = quellen.filter(quelle => ['revenue', 'business_expenses', 'annual_statement'].includes(quelle.data_domain))
    const belegteMonate = summary.months.filter(monat => monat.revenue_netto !== 0
      || monat.business_expenses_netto !== null || monat.preliminary_result !== null)
    const hatJahresdaten = gesamt.status !== 'missing' || summary.annual_statement !== null
      || belegteMonate.length > 0 || geschäftsquellen.length > 0
    if (!hatJahresdaten) continue
    const bis = summary.annual_statement ? 12 : Math.max(0,
      ...geschäftsquellen.map(quelle => monatsende(quelle.period_end)),
      ...belegteMonate.map(monat => monat.month))
    daten.jahre[jahr] = {
      ein: wert(gesamt.status !== 'missing' ? gesamt.revenue_netto : summary.total_revenue_netto),
      aus: wert(gesamt.status !== 'missing' ? gesamt.business_expenses_netto : summary.total_business_expenses_netto),
      gewinn: wert(summary.preliminary_result),
      // Die Summary enthält keine Steuerbeträge. Keine Steuerquote schätzen.
      steuer: null,
      teiljahr_bis: bis > 0 && bis < 12 ? bis : null,
    }
  }
  return daten
}
