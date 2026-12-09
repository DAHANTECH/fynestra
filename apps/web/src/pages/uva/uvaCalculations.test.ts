import { describe, expect, it } from 'vitest'
import type { SteuerpaketPeriodOption, SteuerpaketPreview } from '@/lib/api/steuerpaket'
import { buildUvaSelectionFromPreview, filingDueLabel, periodLabel, withQuarterCoveredMonths } from './uvaCalculations'
import { buildUvaExcelXml, getUvaElsterXmlPeriod, type SperrLage } from './uvaExport'

// Freie Paketsperre: die Sperrgründe dieser Tests hängen nicht an ihr.
const FREI: SperrLage = { zustand: 'geladen', befund: { offen: 0, nicht_bestimmt: 0, gesperrt: false, zeilen: [], gruende: [] } }

// Minimaler Preview-Mock: nur die Felder, die buildUvaSelectionFromPreview liest.
function finalPreview(): SteuerpaketPreview {
  return {
    truth_status: 'final',
    truth_label: 'eingereicht/final',
    authority: {
      period_label: '2026-Q1',
      source_label: 'DATEV UStVA PDF (eingereicht)',
      kz81_base: 18000,
      kz37_summe_ust: 3800,
      kz66_vorsteuer: 650,
      kz62_vorsteuer: 200,
      kz67: 190,
      kz61: 0,
      kz83_zahllast: 2760,
    },
    rechner_cases: [],
  } as unknown as SteuerpaketPreview
}

function preliminaryPreview(): SteuerpaketPreview {
  return {
    truth_status: 'preliminary',
    truth_label: 'vorlaeufig - nicht gegen Meldung abgestimmt',
    authority: null,
    rechner_cases: [
      {
        output: {
          einnahmen_netto: 12000,
          ausgangs_ust: 2280,
          vorsteuer_kz66: 430,
          vorsteuer_kz67: 0,
          vorsteuer_kz62: 0, // Backend-Feld traegt den Kz61-Abzug, hier 0
          ust_zahllast: 1850,
        },
      },
    ],
  } as unknown as SteuerpaketPreview
}

describe('buildUvaSelectionFromPreview', () => {
  it('eingereichtes Quartal nutzt die gemeldeten authority-Zahlen', () => {
    const q1 = buildUvaSelectionFromPreview('2026-Q1', finalPreview())

    expect(q1.truthStatus).toBe('final')
    expect(q1.invoiceInputTax).toBe(650)
    expect(q1.importInputTax).toBe(200)
    expect(q1.reverseChargeInputTax).toBe(190)
    expect(q1.inputTax).toBe(1040)
    expect(q1.payable).toBe(2760)
    // outputTax - inputTax muss die gemeldete Zahllast ergeben (Konsistenz)
    expect(Number((q1.outputTax - q1.inputTax).toFixed(2))).toBe(q1.payable)

    const kz66 = q1.lines.find((line) => line.taxPosition === '66')
    const kz62 = q1.lines.find((line) => line.taxPosition === '62')
    expect(kz66?.taxAmount).toBe(650)
    expect(kz62?.taxAmount).toBe(200)
  })

  it('offene Periode nutzt den Live-Rollup; Einfuhr-USt bleibt 0 (keine Live-Quelle)', () => {
    const april = buildUvaSelectionFromPreview('2026-04', preliminaryPreview())

    expect(april.truthStatus).toBe('preliminary')
    expect(april.outputTax).toBe(2280)
    expect(april.invoiceInputTax).toBe(430)
    expect(april.importInputTax).toBe(0)
    expect(april.inputTax).toBe(430)
    expect(april.payable).toBe(1850)
    expect(Number((april.outputTax - april.inputTax).toFixed(2))).toBe(april.payable)
  })

  it('Monat einer Quartalsmeldung zeigt Quartalswerte mit Hinweis, Quartalsfrist und keine Monats-XML', () => {
    const januar = buildUvaSelectionFromPreview('2026-01', finalPreview())

    expect(januar.filedAsQuarterLabel).toBe('Q1 2026')
    expect(januar.payable).toBe(2760) // Quartalswert, keine Drittelung
    expect(januar.truthSourceLabel).toContain('eingereicht als Quartal Q1 2026')
    expect(januar.filingDueLabel).toContain('10.05.2026')
    expect(januar.correctionHints).toEqual([])
    expect(getUvaElsterXmlPeriod(januar, FREI).ok).toBe(false)
    // Excel/CSV/Druck übernehmen das Label: Quartalswerte nie unter reinem Monatstitel.
    expect(januar.label).toBe('Januar 2026 - Quartalsmeldung Q1 2026')
    expect(buildUvaExcelXml(januar, januar.lines)).toContain('Januar 2026 - Quartalsmeldung Q1 2026')
    // Blattname bleibt kurz und unabgeschnitten.
    expect(buildUvaExcelXml(januar, januar.lines)).toContain('ss:Name="UStVA 2026-01"')

    expect(buildUvaSelectionFromPreview('2026-Q1', finalPreview()).filedAsQuarterLabel).toBeNull()
  })

  it('eingereichter Monat mit abweichender Live-Rechnung trägt „Berichtigung prüfen“ mit beiden Werten', () => {
    const juli = {
      truth_status: 'final',
      truth_label: 'eingereicht/final',
      authority: { period_label: '2026-07', source_label: 'ELSTER', kz81_base: 2000, kz37_summe_ust: 380, kz66_vorsteuer: 200.25, kz83_zahllast: 179.75 },
      live_comparison: {
        // Umsatzsteuer weicht nur um 0,41 ab (Rundung der vollen Euro), Vorsteuer deutlich.
        authority: { ausgangs_ust: 380, vorsteuer: 200.25, ust_zahllast: 179.75 },
        live: { ausgangs_ust: 380.41, vorsteuer: 600.50, ust_zahllast: -220.09 },
        delta_authority_minus_live: { ausgangs_ust: -0.41, vorsteuer: -400.25, ust_zahllast: 399.84 },
      },
      rechner_cases: [],
    } as unknown as SteuerpaketPreview

    expect(buildUvaSelectionFromPreview('2026-07', juli).correctionHints).toEqual([
      { label: 'Vorsteuer', filed: 200.25, live: 600.50 },
    ])
  })

  it('Einfuhr-USt (Kz62) ohne Live-Quelle erzeugt keinen Schein-Berichtigungshinweis', () => {
    const q1 = {
      ...finalPreview(),
      live_comparison: {
        authority: { ausgangs_ust: 3800, vorsteuer: 1040, ust_zahllast: 2760 },
        live: { ausgangs_ust: 3800, vorsteuer: 840, ust_zahllast: 2960 },
        delta_authority_minus_live: { ausgangs_ust: 0, vorsteuer: 200, ust_zahllast: -200 },
      },
    } as unknown as SteuerpaketPreview

    expect(buildUvaSelectionFromPreview('2026-Q1', q1).correctionHints).toEqual([])
  })

  it('offener Monat übernimmt KZ 67 aus dem Rechner statt 0', () => {
    const preview = preliminaryPreview()
    const output = preview.rechner_cases[0].output as Record<string, unknown>
    output.vorsteuer_kz67 = 38
    output.ust_zahllast = 1812

    const juni = buildUvaSelectionFromPreview('2026-06', preview)

    expect(juni.reverseChargeInputTax).toBe(38)
    expect(juni.inputTax).toBe(468)
    expect(Number((juni.outputTax - juni.inputTax).toFixed(2))).toBe(juni.payable)
  })

  it('offener Monat übernimmt die Aufschlüsselung je Kennzahl, eingereichte Periode nicht', () => {
    const preview = preliminaryPreview()
    const output = preview.rechner_cases[0].output as Record<string, unknown>
    output.ustva_kennzahlen = { bemessung: { '81': 12000 }, steuer: {}, abziehbar: {} }

    expect(buildUvaSelectionFromPreview('2026-06', preview).kennzahlen).toEqual({ bemessung: { '81': 12000 }, steuer: {}, abziehbar: {} })
    expect(buildUvaSelectionFromPreview('2026-06', preliminaryPreview()).kennzahlen).toBeNull()
    expect(buildUvaSelectionFromPreview('2026-Q1', finalPreview()).kennzahlen).toBeNull()
  })

  it('Meldung nur mit Zahllast (Formular fehlt): Einzelwerte unbekannt, Vergleich nur der Zahllast, keine ELSTER-Datei', () => {
    const april = {
      truth_status: 'final',
      truth_label: 'eingereicht/final',
      authority: { period_label: '2026-04', source_label: 'Zahlung laut Kontoauszug (Formular der Kanzlei fehlt)', kz37_summe_ust: null, kz83_zahllast: 1500.25 },
      live_comparison: {
        authority: { ausgangs_ust: 0, vorsteuer: 0, ust_zahllast: 1500.25 },
        live: { ausgangs_ust: 2300.50, vorsteuer: 500.25, ust_zahllast: 1800.25 },
        delta_authority_minus_live: { ausgangs_ust: -2300.50, vorsteuer: -500.25, ust_zahllast: -300 },
      },
      rechner_cases: [],
    } as unknown as SteuerpaketPreview

    const sel = buildUvaSelectionFromPreview('2026-04', april)

    expect(sel.filedValuesUnknown).toBe(true)
    expect(sel.label).toBe('April 2026 - nur Zahllast bekannt (Formular fehlt)')
    expect(sel.payable).toBe(1500.25)
    expect(sel.correctionHints).toEqual([{ label: 'Zahllast', filed: 1500.25, live: 1800.25 }])
    expect(getUvaElsterXmlPeriod(sel, FREI).ok).toBe(false)
    expect(buildUvaSelectionFromPreview('2026-Q1', finalPreview()).filedValuesUnknown).toBe(false)
  })

  it('Monate einer eingereichten Quartalsmeldung sind ohne Belege wählbar, aber selbst nicht eingereicht', () => {
    const periods = [
      { id: '2026-Q1', kind: 'quarter', year: 2026, quarter: 1, authority_final: true, available: true, zahllast: 2760 },
      { id: '2026-01', kind: 'month', year: 2026, month: 1, authority_final: false, available: true, zahllast: null },
    ] as unknown as SteuerpaketPeriodOption[]

    const result = withQuarterCoveredMonths(periods)

    expect(result.map((p) => p.id).sort()).toEqual(['2026-01', '2026-02', '2026-03', '2026-Q1'])
    const februar = result.find((p) => p.id === '2026-02')
    expect(februar).toMatchObject({ kind: 'month', month: 2, authority_final: false, zahllast: null, available: true })
  })

  it('periodLabel: Monat und Quartal sprechend, beliebige Jahre', () => {
    expect(periodLabel('2026-01')).toBe('Januar 2026')
    expect(periodLabel('2026-Q1')).toBe('Q1 2026')
    expect(periodLabel('2025-Q4')).toBe('Q4 2025')
  })

  it('filingDueLabel: 10. des uebernaechsten Monats (Dauerfristverlaengerung), Jahresgrenze', () => {
    expect(filingDueLabel('2026-04')).toContain('10.06.2026')
    expect(filingDueLabel('2026-Q1')).toContain('10.05.2026') // Quartalsende Maerz -> +2 = Mai
    expect(filingDueLabel('2025-Q4')).toContain('10.02.2026') // Dez -> Februar Folgejahr
  })
})
