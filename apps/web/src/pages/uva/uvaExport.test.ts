import { describe, expect, it } from 'vitest'
import type { SteuerpaketPreview } from '@/lib/api/steuerpaket'
import type { UvaKennzahlen, UvaSelectionId, UvaSelectionResult } from './types'
import { buildUvaSelectionFromPreview } from './uvaCalculations'
import { uvaLineDefinitions } from './uvaData'
import { elsterTaxNumber, uvaProfileError, buildUvaElsterXml, buildUvaExcelXml, encodeElsterXml, getUvaElsterXmlPeriod, uvaElsterXmlFilename, uvaExcelFilename, type SperrLage } from './uvaExport'

const PROFIL = { company_name: 'Musterbetrieb', st_nr_de: '12/345/67890', bundesland: 'BE' }

const createdAt = new Date('2026-06-11T10:00:00.000Z')

// Paketsperre der Periode: frei (0/0) für alle Tests, die nur die Kennzahlen prüfen.
const FREI: SperrLage = { zustand: 'geladen', befund: { offen: 0, nicht_bestimmt: 0, gesperrt: false, zeilen: [], gruende: [] } }
const EU_ZEILE = '1 Ausgangsumsatz/Ausgangsumsätze in ein anderes EU-Land ohne Umsatzsteuer (2400.50 EUR netto) ohne steuerliche Klassifizierung.'
const GESPERRT: SperrLage = {
  zustand: 'geladen',
  befund: { offen: 0, nicht_bestimmt: 1, gesperrt: true, zeilen: [EU_ZEILE], gruende: [{ art: 'ausgang_eu_ohne_ust', text: EU_ZEILE, periode: null }] },
}

// Kennzahlen der Datei in Schemareihenfolge, ohne das leere Kz09.
const kzFelder = (xml: string) =>
  [...xml.matchAll(/<Kz(\d+)>([^<]*)<\/Kz\d+>/g)].filter((m) => m[1] !== '09').map((m) => `${m[1]}=${m[2]}`)

// Baut ein UvaSelectionResult mit den für den ELSTER-Export relevanten Werten. Ohne eigene
// Aufschlüsselung steht die Bemessung komplett in Kz81.
function makeSelection(
  id: UvaSelectionId,
  values: { netRevenue: number; outputTax: number; kz66: number; kz62: number; payable: number; kz67?: number; kz61?: number },
  kennzahlen: (Omit<UvaKennzahlen, 'abziehbar'> & { abziehbar?: Record<string, number> }) | null = { bemessung: { '81': values.netRevenue }, steuer: {} },
): UvaSelectionResult {
  const kz67 = values.kz67 ?? 0
  const kz61 = values.kz61 ?? 0
  const lines = uvaLineDefinitions.map((definition) => {
    if (definition.basePosition === '81') return { ...definition, baseAmount: values.netRevenue, taxAmount: values.outputTax }
    if (definition.taxPosition === '66') return { ...definition, baseAmount: 0, taxAmount: values.kz66 }
    if (definition.taxPosition === '62') return { ...definition, baseAmount: 0, taxAmount: values.kz62 }
    if (definition.taxPosition === '67') return { ...definition, baseAmount: 0, taxAmount: kz67 }
    if (definition.taxPosition === '61') return { ...definition, baseAmount: 0, taxAmount: kz61 }
    return { ...definition, baseAmount: 0, taxAmount: 0 }
  })
  return {
    id,
    label: id,
    netRevenue: values.netRevenue,
    outputTax: values.outputTax,
    invoiceInputTax: values.kz66,
    importInputTax: values.kz62,
    reverseChargeInputTax: kz67,
    igErwerbInputTax: kz61,
    inputTax: values.kz66 + values.kz62 + kz67 + kz61,
    payable: values.payable,
    filingDueLabel: '',
    truthStatus: 'preliminary',
    truthLabel: 'vorlaeufig',
    truthSourceLabel: 'Live-Rollup',
    filedAsQuarterLabel: null,
    filedValuesUnknown: false,
    correctionHints: [],
    // Ohne Angabe gilt § 13b als voll abziehbar: abziehbare Bemessung = Bemessung je Topf.
    kennzahlen: kennzahlen && { abziehbar: { '47': kennzahlen.bemessung['46'] ?? 0, '85': kennzahlen.bemessung['84'] ?? 0 }, ...kennzahlen },
    lines,
  }
}

describe('buildUvaElsterXml', () => {
  it('builds a Mein ELSTER upload-oriented Anmeldungssteuern block for a month', () => {
    const february = makeSelection('2026-02', { netRevenue: 1234.56, outputTax: 234.57, kz66: 34.1, kz62: 120.25, payable: 80.22 })
    const result = buildUvaElsterXml(february, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (!result.ok) return

    expect(result.xml).toContain('<Anmeldungssteuern xmlns="http://finkonsens.de/elster/elsteranmeldung/ustva/v2026" version="2026">')
    expect(result.xml).toContain('<Zeitraum>02</Zeitraum>')
    expect(result.xml).toContain('<Steuernummer>1112034567890</Steuernummer>')
    expect(result.xml).toContain('<Kz62>120.25</Kz62>')
    expect(result.xml).toContain('<Kz66>34.10</Kz66>')
    expect(result.xml).toContain('<Kz81>1234</Kz81>')
    expect(result.xml).toContain('<Kz83>80.11</Kz83>')
    expect(result.xml).not.toContain('<Kz86></Kz86>')
  })

  it('Erfundene Beispielbelege ergeben konsistente Kennzahlen und eine Erstattung', () => {
    // Synthetisch: 2.000,30 € Umsatz, 250,40 € EU-Leistung, 400,50 € Drittlandsleistung.
    const preview = {
      truth_status: 'preliminary',
      truth_label: 'vorlaeufig - nicht gegen Meldung abgestimmt',
      authority: null,
      rechner_cases: [{
        output: {
          einnahmen_netto: 2651.20,
          ausgangs_ust: 503.73,
          vorsteuer_kz66: 500.25,
          vorsteuer_kz67: 123.67,
          vorsteuer_kz62: 0,
          ust_zahllast: -120.19,
          ustva_kennzahlen: {
            bemessung: { '43': 900.80, '46': 250.40, '81': 2000.30, '84': 400.50 },
            steuer: { '47': 47.58, '85': 76.10 },
            abziehbar: { '47': 250.40, '85': 400.50 },
          },
        },
      }],
    } as unknown as SteuerpaketPreview
    const result = buildUvaElsterXml(buildUvaSelectionFromPreview('2026-07', preview), FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (!result.ok) return
    // Der Export setzt kein Berichtigungskennzeichen.
    expect(kzFelder(result.xml)).toEqual([
      '43=900', '46=250', '47=47.58', '66=500.25', '67=123.68', '81=2000', '83=-120.25', '84=400', '85=76.10',
    ])
  })

  it('7 %: Kz86 getrennt von Kz81, Kz83 aus beiden Sätzen', () => {
    const juli = makeSelection('2026-07', { netRevenue: 1100, outputTax: 197, kz66: 50, kz62: 0, payable: 147 },
      { bemessung: { '81': 1000, '86': 100 }, steuer: {} })
    const result = buildUvaElsterXml(juli, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (result.ok) expect(kzFelder(result.xml)).toEqual(['66=50.00', '81=1000', '83=147.00', '86=100'])
  })

  it('§ 13b EU: Kz46/47 paarweise, Vorsteuer in Kz67', () => {
    // 200,40 x 19 % = 38,08 auf beiden Seiten; Live-Zahllast 190 + 38,08 - 50 - 38,08 = 140.
    const juni = makeSelection('2026-06', { netRevenue: 1200.4, outputTax: 228.08, kz66: 50, kz62: 0, kz67: 38.08, payable: 140 },
      { bemessung: { '81': 1000, '46': 200.4 }, steuer: { '47': 38.08 } })
    const result = buildUvaElsterXml(juni, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (result.ok) expect(kzFelder(result.xml)).toEqual(['46=200', '47=38.08', '66=50.00', '67=38.08', '81=1000', '83=140.00'])
  })

  it('§ 13b Drittland: Kz84/85, Vorsteuer in Kz67', () => {
    const juni = makeSelection('2026-06', { netRevenue: 1400.50, outputTax: 266.10, kz66: 50, kz62: 0, kz67: 76.10, payable: 140 },
      { bemessung: { '81': 1000, '84': 400.50 }, steuer: { '85': 76.10 } })
    const result = buildUvaElsterXml(juni, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (result.ok) expect(kzFelder(result.xml)).toEqual(['66=50.00', '67=76.10', '81=1000', '83=140.00', '84=400', '85=76.10'])
  })

  it('i.g. Erwerb: Kz89 mit Vorsteuer Kz61, die Steuer errechnet ELSTER aus Kz89', () => {
    const juni = makeSelection('2026-06', { netRevenue: 1500, outputTax: 285, kz66: 50, kz62: 0, kz61: 95, payable: 140 },
      { bemessung: { '81': 1000, '89': 500 }, steuer: {} })
    const result = buildUvaElsterXml(juni, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (result.ok) expect(kzFelder(result.xml)).toEqual(['61=95.00', '66=50.00', '81=1000', '83=140.00', '89=500'])
  })

  it('Kz46 unter einem Euro bleibt mit Kz47 gepaart', () => {
    const juni = makeSelection('2026-06', { netRevenue: 0.4, outputTax: 0.08, kz66: 0, kz62: 0, kz67: 0.08, payable: 0 },
      { bemessung: { '46': 0.4 }, steuer: { '47': 0.08 } })
    const result = buildUvaElsterXml(juni, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (result.ok) expect(kzFelder(result.xml)).toEqual(['46=0', '47=0.08', '67=0.08', '83=0.00'])
  })

  it('Abrundung zweier Bemessungen liegt in der Toleranz des Gates', () => {
    // Live 1.000,99 x 19 % + 100,99 x 7 % = 197,26; die Datei ergibt 190 + 7 = 197,00.
    const juli = makeSelection('2026-07', { netRevenue: 1101.98, outputTax: 197.26, kz66: 0, kz62: 0, payable: 197.26 },
      { bemessung: { '81': 1000.99, '86': 100.99 }, steuer: {} })
    const result = buildUvaElsterXml(juli, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (result.ok) expect(result.xml).toContain('<Kz83>197.00</Kz83>')
  })

  it('§ 13b-Steuer kaufmännisch: 100,50 € ergibt 19,10 €, auch wenn das Backend 19,09 € liefert', () => {
    // Backend: round(100,50 x 0,19) = 19,09 (Fließkomma), Kz67 ebenso.
    const juli = makeSelection('2026-07', { netRevenue: 100.5, outputTax: 19.09, kz66: 0, kz62: 0, kz67: 19.09, payable: 0 },
      { bemessung: { '46': 100.5 }, steuer: { '47': 19.09 } })
    const result = buildUvaElsterXml(juli, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (result.ok) expect(kzFelder(result.xml)).toEqual(['46=100', '47=19.10', '67=19.10', '83=0.00'])
  })

  it('Kz67 einen Cent unter Kz47+85 (100,03 € je Topf) wird auf die § 13b-Steuer gesetzt', () => {
    // Je Topf 19,0057 = 19,01; Kz67 aus der Summe 38,0114 = 38,01. Der Referenz-Generator schreibt 38,02.
    const juli = makeSelection('2026-07', { netRevenue: 200.06, outputTax: 38.01, kz66: 0, kz62: 0, kz67: 38.01, payable: 0 },
      { bemessung: { '46': 100.03, '84': 100.03 }, steuer: { '47': 19.01, '85': 19.01 } })
    const result = buildUvaElsterXml(juli, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (result.ok) expect(kzFelder(result.xml)).toEqual(['46=100', '47=19.01', '67=38.02', '83=0.00', '84=100', '85=19.01'])
  })

  it('teilweiser § 13b-Abzug bleibt stehen', () => {
    // Drittland-Leistung privat (biz_share 0): Kz67 nur für den EU-Topf, 19 EUR bleiben Zahllast.
    const juli = makeSelection('2026-07', { netRevenue: 200, outputTax: 38, kz66: 0, kz62: 0, kz67: 19, payable: 19 },
      { bemessung: { '46': 100, '84': 100 }, steuer: { '47': 19, '85': 19 }, abziehbar: { '47': 100, '85': 0 } })
    const result = buildUvaElsterXml(juli, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (result.ok) expect(kzFelder(result.xml)).toEqual(['46=100', '47=19.00', '67=19.00', '83=19.00', '84=100', '85=19.00'])
  })

  it('privat genutzte § 13b-Leistung bleibt ohne Vorsteuer, auch bei einem Cent', () => {
    // 0,03 EUR mit biz_share 0: Kz84 0, Kz85 0,01, kein Kz67, Zahllast 0,01 (Codex Runde 4).
    const juli = makeSelection('2026-07', { netRevenue: 0.03, outputTax: 0.01, kz66: 0, kz62: 0, kz67: 0, payable: 0.01 },
      { bemessung: { '84': 0.03 }, steuer: { '85': 0.01 }, abziehbar: { '85': 0 } })
    const result = buildUvaElsterXml(juli, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (result.ok) expect(kzFelder(result.xml)).toEqual(['83=0.01', '84=0', '85=0.01'])
  })

  it('gemischt genutzte § 13b-Leistung: Kz67 aus der ungerundeten abziehbaren Bemessung', () => {
    // 100,11 EUR zu 70 %: 70,077 x 19 % = 13,31 (aus 70,08 wären es 13,32; Codex Runde 5).
    const juli = makeSelection('2026-07', { netRevenue: 100.11, outputTax: 19.02, kz66: 0, kz62: 0, kz67: 13.31, payable: 5.71 },
      { bemessung: { '84': 100.11 }, steuer: { '85': 19.02 }, abziehbar: { '85': 70.077 } })
    const result = buildUvaElsterXml(juli, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (result.ok) expect(kzFelder(result.xml)).toEqual(['67=13.31', '83=5.71', '84=100', '85=19.02'])
  })

  it('negative abziehbare Bemessung rundet den Halbcent vom Nullpunkt weg', () => {
    // Betriebliche Gutschrift -101,50 neben privaten Käufen im selben Topf: -19,285 wird -19,29.
    const juli = makeSelection('2026-07', { netRevenue: 100, outputTax: 19, kz66: 0, kz62: 0, kz67: -19.29, payable: 38.29 },
      { bemessung: { '84': 100 }, steuer: { '85': 19 }, abziehbar: { '85': -101.5 } })
    const result = buildUvaElsterXml(juli, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (result.ok) expect(kzFelder(result.xml)).toEqual(['67=-19.29', '83=38.29', '84=100', '85=19.00'])
  })

  it('sperrt eine § 13b-Steuer, die nicht 19 % der Bemessung ist', () => {
    const juli = makeSelection('2026-07', { netRevenue: 100, outputTax: 7, kz66: 0, kz62: 0, kz67: 7, payable: 0 },
      { bemessung: { '46': 100 }, steuer: { '47': 7 } })
    const period = getUvaElsterXmlPeriod(juli, FREI, PROFIL)

    expect(period.ok).toBe(false)
    if (!period.ok) expect(period.reason).toContain('19 %')
  })

  it('Kz67 mit einem Cent Rundungsüberhang wird auf die § 13b-Steuer gesetzt statt zu sperren', () => {
    // Backend: 100,02 je Topf ergibt Kz47 19,00 + Kz85 19,00, Kz67 aus der Summe 38,01 (test_kz67_rundet_...).
    const juli = makeSelection('2026-07', { netRevenue: 200.04, outputTax: 38.01, kz66: 0, kz62: 0, kz67: 38.01, payable: 0 },
      { bemessung: { '46': 100.02, '84': 100.02 }, steuer: { '47': 19, '85': 19 } })
    const result = buildUvaElsterXml(juli, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (result.ok) expect(kzFelder(result.xml)).toEqual(['46=100', '47=19.00', '67=38.00', '83=0.00', '84=100', '85=19.00'])
  })

  it('sperrt Kz67 ohne passende § 13b-Steuer in Kz47/85', () => {
    // Q1 ohne Aufschlüsselung der § 13b-Seite: Kz67 190 stünde ohne Kz84/85 in der Datei.
    const q1 = makeSelection('2026-Q1', { netRevenue: 18000, outputTax: 3800, kz66: 650, kz62: 200, kz67: 190, payable: 2760 })
    const result = buildUvaElsterXml(q1, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.reason).toContain('Kz 67')
    expect(uvaElsterXmlFilename(q1)).toBe('fynestra-ustva-elster-2026-Q1.xml')
  })

  it('sperrt eine Periode ohne Aufschlüsselung je Kennzahl', () => {
    const juni = makeSelection('2026-06', { netRevenue: 1000, outputTax: 190, kz66: 50, kz62: 0, payable: 140 }, null)
    const period = getUvaElsterXmlPeriod(juni, FREI, PROFIL)

    expect(period.ok).toBe(false)
    if (!period.ok) expect(period.reason).toContain('Aufschlüsselung')
  })

  it('sperrt einen Betrag ohne Kennzahl, statt ihn in der Datei zu verlieren', () => {
    const juni = makeSelection('2026-06', { netRevenue: 1000, outputTax: 190, kz66: 50, kz62: 0, payable: 140 },
      { bemessung: { '81': 1000, ohne_kz: 20 }, steuer: {} })
    const period = getUvaElsterXmlPeriod(juni, FREI, PROFIL)

    expect(period.ok).toBe(false)
    if (!period.ok) expect(period.reason).toContain('ohne Kennzahl')
  })

  it('sperrt eine negative Bemessungsgrundlage (Gutschrift)', () => {
    const juni = makeSelection('2026-06', { netRevenue: -50, outputTax: -9.5, kz66: 0, kz62: 0, payable: -9.5 },
      { bemessung: { '81': -50 }, steuer: {} })
    const period = getUvaElsterXmlPeriod(juni, FREI, PROFIL)

    expect(period.ok).toBe(false)
    if (!period.ok) expect(period.reason).toContain('Negative Bemessungsgrundlage')
  })

  it('sperrt eine eingereichte Periode', () => {
    const juli = { ...makeSelection('2026-07', { netRevenue: 1000, outputTax: 190, kz66: 50, kz62: 0, payable: 140 }), truthStatus: 'final' as const }
    const period = getUvaElsterXmlPeriod(juli, FREI, PROFIL)

    expect(period.ok).toBe(false)
    if (!period.ok) expect(period.reason).toContain('bereits eingereicht')
  })

  it('sperrt eine Periode mit 7-%-Umsatz über die Kz-83-Gegenrechnung', () => {
    // 1.000 EUR zu 19 % + 100 EUR zu 7 %: Zahllast 147, die Datei ergäbe 1.100 x 19 % - 50 = 159.
    const juli = makeSelection('2026-07', { netRevenue: 1100, outputTax: 197, kz66: 50, kz62: 0, payable: 147 })
    const period = getUvaElsterXmlPeriod(juli, FREI, PROFIL)

    expect(period.ok).toBe(false)
    if (!period.ok) expect(period.reason).toContain('Zahllast')
  })

  it('derives the ELSTER quarter code generically for an older quarter (2025-Q4 -> 44)', () => {
    const q4 = makeSelection('2025-Q4', { netRevenue: 24000, outputTax: 4560, kz66: 1200, kz62: 0, payable: 3360 })
    const result = buildUvaElsterXml(q4, FREI, createdAt, PROFIL)

    expect(result.ok).toBe(true)
    if (!result.ok) return
    expect(result.xml).toContain('<Zeitraum>44</Zeitraum>')
  })

  it('sperrt Quartale bei monatlichem Melderhythmus im Firmenprofil', () => {
    const q2 = makeSelection('2026-Q2', { netRevenue: 0, outputTax: 0, kz66: 0, kz62: 0, payable: 0 })
    const period = getUvaElsterXmlPeriod(q2, FREI, { ...PROFIL, ust_rhythm: 'm' })
    const result = buildUvaElsterXml(q2, FREI, createdAt, { ...PROFIL, ust_rhythm: 'm' })

    expect(period.ok).toBe(false)
    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.reason).toContain('monatliche Voranmeldungen')
  })
})

describe('buildUvaExcelXml', () => {
  it('builds a SpreadsheetML workbook with summary and line rows as real numbers', () => {
    const q1 = makeSelection('2026-Q1', { netRevenue: 18000, outputTax: 3800, kz66: 650, kz62: 200, kz67: 190, payable: 2760 })
    const xml = buildUvaExcelXml(q1, q1.lines)

    expect(xml).toContain('<?mso-application progid="Excel.Sheet"?>')
    expect(xml).toContain('<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"')
    // Zahlen als echte Number-Zellen (nicht Text)
    expect(xml).toContain('<Data ss:Type="Number">2760</Data>')
    expect(xml).toContain('<Data ss:Type="Number">650</Data>')
    // Status-Zeile als String
    expect(xml).toContain('<Data ss:Type="String">Zahllast</Data>')
    expect(uvaExcelFilename(q1)).toBe('fynestra-uva-2026-Q1.xls')
  })

  it('labels a negative payable as Vorsteuerueberhang', () => {
    const refund = makeSelection('2026-05', { netRevenue: 1000, outputTax: 190, kz66: 300, kz62: 0, payable: -110 })
    const xml = buildUvaExcelXml(refund, refund.lines)
    expect(xml).toContain('<Data ss:Type="String">Vorsteuerueberhang</Data>')
    expect(xml).toContain('<Data ss:Type="Number">-110</Data>')
  })
})

describe('Paketsperre am ELSTER-Knopf', () => {
  // In sich stimmig: die Kennzahlen gehen auf, nur die Sperre hält die Datei auf.
  const august = () => makeSelection('2026-08', { netRevenue: 1000, outputTax: 190, kz66: 50, kz62: 0, payable: 140 })

  it('sperrt eine offene Periode mit offenen Punkten, obwohl die Kennzahlen aufgehen', () => {
    const period = getUvaElsterXmlPeriod(august(), GESPERRT, PROFIL)
    expect(period.ok).toBe(false)
    if (period.ok) return
    expect(period.reason).toContain('1 Punkt dieser Periode ist offen oder nicht bestimmt')
    expect(period.reason).toContain('Steuerpaket')
    expect(period.sperre).toBe(GESPERRT)
    expect(buildUvaElsterXml(august(), GESPERRT, createdAt, PROFIL).ok).toBe(false)
  })

  it('gibt eine offene Periode mit Sperre 0/0 frei', () => {
    expect(getUvaElsterXmlPeriod(august(), FREI, PROFIL).ok).toBe(true)
    expect(buildUvaElsterXml(august(), FREI, createdAt, PROFIL).ok).toBe(true)
  })

  it('sperrt, solange die Prüfung lädt oder wenn sie fehlschlägt', () => {
    for (const sperre of [{ zustand: 'lädt' }, { zustand: 'fehler' }] as SperrLage[]) {
      const period = getUvaElsterXmlPeriod(august(), sperre, PROFIL)
      expect(period.ok).toBe(false)
      if (!period.ok) expect(period.sperre).toBe(sperre)
      expect(buildUvaElsterXml(august(), sperre, createdAt, PROFIL).ok).toBe(false)
    }
  })

  it('sperrt auch, wenn der Befund Punkte zählt, aber das Flag fehlt', () => {
    const widersprüchlich: SperrLage = { zustand: 'geladen', befund: { offen: 1, nicht_bestimmt: 0, gesperrt: false, zeilen: [], gruende: [] } }
    expect(getUvaElsterXmlPeriod(august(), widersprüchlich, PROFIL).ok).toBe(false)
  })

  it('eine eingereichte Periode bleibt mit ihrem eigenen Grund gesperrt, ohne Sperrmeldung', () => {
    for (const sperre of [FREI, GESPERRT]) {
      const period = getUvaElsterXmlPeriod({ ...august(), truthStatus: 'final' }, sperre, PROFIL)
      expect(period.ok).toBe(false)
      if (period.ok) return
      expect(period.reason).toContain('bereits eingereicht')
      expect(period.sperre).toBeUndefined()
    }
  })

  it('der Dateiname hängt nicht an der Sperre', () => {
    expect(uvaElsterXmlFilename(august())).toBe('fynestra-ustva-elster-2026-08.xml')
  })
})

describe('ELSTER-Kodierung', () => {
  it('deklariert ISO-8859-15, weil Mein ELSTER genau das fuer den UStVA-Upload verlangt', () => {
    const ergebnis = buildUvaElsterXml(makeSelection('2026-05', {
      netRevenue: 1000, outputTax: 190, kz66: 50, kz62: 0, payable: 140,
    }), FREI, createdAt, PROFIL)
    expect(ergebnis.ok).toBe(true)
    if (!ergebnis.ok) return
    expect(ergebnis.xml.startsWith('<?xml version="1.0" encoding="ISO-8859-15" standalone="no"?>')).toBe(true)
    expect(ergebnis.xml).not.toContain('encoding="UTF-8"')
  })

  it('schreibt Umlaute als ein ISO-8859-15-Byte, nicht als zwei UTF-8-Bytes', () => {
    const ergebnis = encodeElsterXml('\u00e4\u00f6\u00fc\u00df')
    expect(ergebnis.ok).toBe(true)
    if (!ergebnis.ok) return
    // Vier Zeichen, vier Bytes. In UTF-8 waeren es acht - genau daran scheitert der Upload.
    expect(Array.from(ergebnis.bytes)).toEqual([0xe4, 0xf6, 0xfc, 0xdf])
  })

  it('setzt das Euro-Zeichen auf den ISO-8859-15-Platz 0xA4', () => {
    const ergebnis = encodeElsterXml('\u20ac')
    expect(ergebnis.ok).toBe(true)
    if (!ergebnis.ok) return
    expect(Array.from(ergebnis.bytes)).toEqual([0xa4])
  })

  it('bricht ab statt ein unbekanntes Zeichen stillschweigend zu verstuemmeln', () => {
    const ergebnis = encodeElsterXml('Rechnung \u4e2d')
    expect(ergebnis.ok).toBe(false)
    if (ergebnis.ok) return
    expect(ergebnis.reason).toContain('ISO-8859-15')
  })
})


describe('Firmenprofil im ELSTER-Export', () => {
  const selection = makeSelection('2028-02', { netRevenue: 1000, outputTax: 190, kz66: 50, kz62: 0, payable: 140 })

  it('übernimmt Namen und Anschrift und hält XML-Sonderzeichen sicher', () => {
    const result = buildUvaElsterXml(selection, FREI, createdAt, {
      company_name: 'Meine -- Firma & Partner', inhaber: 'Max Mustermann',
      strasse: 'Straße des 17. Juni 10', plz: '12345', ort: 'Musterstadt',
      st_nr_de: '12/345/67890', bundesland: 'BE', ust_idnr: 'DE000000000',
    })
    expect(result.ok).toBe(true)
    if (!result.ok) return
    expect(result.xml).toContain('<Bezeichnung>Meine -- Firma &amp; Partner</Bezeichnung>')
    expect(result.xml).toContain('<Vorname>Max</Vorname>')
    expect(result.xml).toContain('<Name>Mustermann</Name>')
    expect(result.xml).toContain('<Str>Straße des 17. Juni</Str>')
    expect(result.xml).toContain('<Hausnummer>10</Hausnummer>')
    expect(result.xml).toContain('<PLZ>12345</PLZ>')
    expect(result.xml).toContain('<Ort>Musterstadt</Ort>')
    expect(result.xml).toContain('<Steuernummer>1112034567890</Steuernummer>')
    expect(result.xml).toContain('USt-IdNr.: DE000000000')
    for (const comment of result.xml.matchAll(/<!--(.*?)-->/g)) expect(comment[1]).not.toContain('--')
  })

  it('erhält zusammengesetzte Hausnummern', () => {
    for (const number of ['10 a', '10 - 12', '10/12']) {
      const result = buildUvaElsterXml(selection, FREI, createdAt, { ...PROFIL, strasse: `Musterstraße ${number}` })
      expect(result.ok).toBe(true)
      if (!result.ok) continue
      expect(result.xml).toContain('<Str>Musterstraße</Str>')
      expect(result.xml).toContain(`<Hausnummer>${number}</Hausnummer>`)
    }
  })

  it('sperrt fehlende oder noch ladende Profile und jede fehlende Pflichtangabe', () => {
    for (const profile of [undefined, null, {}, { ...PROFIL, company_name: ' ' }, { ...PROFIL, bundesland: '' }, { ...PROFIL, st_nr_de: '' }]) {
      const result = buildUvaElsterXml(selection, FREI, createdAt, profile)
      expect(result.ok).toBe(false)
      if (!result.ok) expect(result.reason).toMatch(/Firmenprofil|Einstellungen/)
    }
    expect(uvaProfileError(PROFIL, true)).toContain('geladen')
    expect(uvaProfileError(PROFIL)).toBeNull()
  })

  it('überträgt das Länderschema einschließlich der führenden Null in Hessen', () => {
    const cases = [
      ['BW', '1234567890', '2812034567890'], ['BE', '1234567890', '1112034567890'],
      ['HB', '1234567890', '2412034567890'], ['HH', '1234567890', '2212034567890'],
      ['NI', '1234567890', '2312034567890'], ['RP', '1234567890', '2712034567890'],
      ['SH', '1234567890', '2112034567890'], ['HE', '01234567890', '2612034567890'],
      ['BY', '12345678901', '9123045678901'], ['BB', '12345678901', '3123045678901'],
      ['MV', '12345678901', '4123045678901'], ['NW', '12345678901', '5123045678901'],
      ['SL', '12345678901', '1123045678901'], ['SN', '12345678901', '3123045678901'],
      ['ST', '12345678901', '3123045678901'], ['TH', '12345678901', '4123045678901'],
      ['BE', '1112034567890', '1112034567890'], ['', '1234567890', ''],
      ['HE', '1234567890', ''], ['BE', 'keine Nummer', ''],
    ]
    for (const [bundesland, st_nr_de, expected] of cases) {
      expect(elsterTaxNumber({ bundesland, st_nr_de })).toBe(expected)
      const result = buildUvaElsterXml(selection, FREI, createdAt, { ...PROFIL, bundesland, st_nr_de })
      expect(result.ok).toBe(Boolean(expected))
    }
  })

  it('lässt Quartale für Quartalsmelder auch nach 2026 zu', () => {
    const quarter = { ...selection, id: '2028-Q2' as UvaSelectionResult['id'] }
    expect(getUvaElsterXmlPeriod(quarter, FREI, { ...PROFIL, ust_rhythm: 'q' }).ok).toBe(true)
    expect(getUvaElsterXmlPeriod(quarter, FREI, { ...PROFIL, ust_rhythm: 'm' }).ok).toBe(false)
  })
})


// Öffentliches ELSTER-Schema, synthetische Ziffern (keine Prüfung der Prüfziffer):
// https://www.elster.de/eportal/helpGlobal?themaGlobal=wo_ist_meine_steuernummer_eop
it.each([
  ['BW', '12/345/67890', '2812034567890'],
  ['BY', '012/345/67890', '9012034567890'],
  ['BE', '12/345/67890', '1112034567890'],
  ['BB', '012/345/67890', '3012034567890'],
  ['HB', '12/345/67890', '2412034567890'],
  ['HH', '12/345/67890', '2212034567890'],
  ['HE', '012/345/67890', '2612034567890'],
  ['MV', '012/345/67890', '4012034567890'],
  ['NI', '12/345/67890', '2312034567890'],
  ['NW', '123/4567/8901', '5123045678901'],
  ['RP', '12/345/67890', '2712034567890'],
  ['SL', '012/345/67890', '1012034567890'],
  ['SN', '012/345/67890', '3012034567890'],
  ['ST', '012/345/67890', '3012034567890'],
  ['SH', '12/345/67890', '2112034567890'],
  ['TH', '012/345/67890', '4012034567890'],
])('überträgt das öffentliche Schema für %s', (bundesland, st_nr_de, expected) => {
  expect(elsterTaxNumber({ bundesland, st_nr_de })).toBe(expected)
})

it('wendet denselben jahresbezogenen Rhythmus wie der Fristenkalender an', () => {
  const selection = makeSelection('2028-Q1', { netRevenue: 100, outputTax: 19, kz66: 0, kz62: 0, payable: 19 })
  const company = { ...PROFIL, ust_rhythm: 'm', ust_fristen: { jahre: [
    { jahr: 2028, ab_monat: 1 as const, ust_rhythm: 'q' as const, dauerfristverlaengerung_aktiv: 0 as const },
    { jahr: 2028, ab_monat: 10 as const, ust_rhythm: 'm' as const, dauerfristverlaengerung_aktiv: 0 as const },
  ], fristen: [] } }
  expect(getUvaElsterXmlPeriod(selection, FREI, company).ok).toBe(true)
  expect(getUvaElsterXmlPeriod({ ...selection, id: '2028-Q4' }, FREI, company).ok).toBe(false)
})
