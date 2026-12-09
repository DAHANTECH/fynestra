import { describe, it, expect } from 'vitest'
import { buildBeleglisteCsv, canExportBelegliste, beleglisteCsvFilename } from './beleglisteCsv'
import type { BeleglisteResponse, BelegItem, Period } from '@/lib/api/taxReport'

// Minimal-Beleg mit sinnvollen Defaults; Tests ueberschreiben gezielt.
function beleg(over: Partial<BelegItem> = {}): BelegItem {
  return {
    id: 'tx_1', date: '2025-01-15', invoice_number: 'RE-1001',
    customer_name: 'Beispiel GmbH', customer_land: 'DE',
    netto: 1000, ust_amount: 190, brutto: 1190,
    treatment: 'inland_regelsatz', kz: '81', kategorie: 'steuerpflichtig',
    in_zahllast: true, status: 'de_ustva', status_label: 'Deutsche UStVA',
    datev_konto: null, datev_konto_name: null, datev_gegenkonto: null,
    datev_bu_schluessel: null,
    datev_kontierungsstatus: 'Erlöskonto/Gegenkonto nicht aus Steuerpaket ableitbar',
    ledger_jurisdiction: null, beleg_path: '/belege/re-1001.pdf',
    external_id: 'wc_1001', source: 'woocommerce', shipment_origin: 'DE',
    description: 'Lieferung', ...over,
  }
}

function resp(over: Partial<BeleglisteResponse> = {}): BeleglisteResponse {
  const belege = over.belege ?? [beleg()]
  return {
    period: { scoped: true, year: 2025, quarter: 1, month: null, von: '2025-01-01', bis: '2025-04-01' },
    belege,
    summary: {
      total: belege.length,
      by_status: [{ status: 'de_ustva', label: 'Deutsche UStVA', count: belege.length, netto: 1000, ust: 190 }],
    },
    ...over,
  }
}

const META = { periodLabel: 'Quartal 1/2025' }

describe('canExportBelegliste', () => {
  it('gibt Export nur frei, wenn Belege vorhanden sind', () => {
    expect(canExportBelegliste(resp())).toBe(true)
    expect(canExportBelegliste(resp({ belege: [], summary: { total: 0, by_status: [] } }))).toBe(false)
    expect(canExportBelegliste(undefined)).toBe(false)
  })
})

describe('buildBeleglisteCsv', () => {
  it('enthaelt Kopfblock mit Zeitraum, Gesamtzahl und Status-Summen', () => {
    const csv = buildBeleglisteCsv(resp(), META)
    expect(csv).toContain('Belegliste Ausgangsumsaetze (income)')
    expect(csv).toContain('Quartal 1/2025')
    expect(csv).toContain('Belege gesamt')
    expect(csv).toContain('Deutsche UStVA')
  })

  it('nutzt CRLF, Semikolon, Sortierspalten und Komma-Dezimaltrenner (DE/Excel)', () => {
    const csv = buildBeleglisteCsv(resp({ belege: [beleg({ netto: 1234.56, ust_amount: 234.57 })] }), META)
    expect(csv).toContain('\r\n')
    expect(csv).toContain('"Datum";"Belegart";"DATEV-Belegtyp";"Belegnummer"')
    const line = csv.split('\r\n').find(l => l.startsWith('"2025-01-15"'))!
    const cells = line.split(';')
    expect(cells).toHaveLength(24)
    expect(cells[1]).toBe('"Ausgangsrechnung"')
    expect(cells[2]).toBe('"ausgangsrechnung"')
    expect(cells[14]).toBe('""') // Konto bleibt ohne belastbare Quelle leer
    expect(cells[18]).toContain('nicht aus Steuerpaket ableitbar')
    expect(line).toContain('1234,56')
    expect(line).toContain('234,57')
  })

  it('laesst Betrag-unbekannte Belege (netto/brutto null) als leeres Feld - kein erfundenes 0,00', () => {
    const csv = buildBeleglisteCsv(resp({ belege: [beleg({ netto: null, ust_amount: null, brutto: null, status: 'offen', status_label: 'Nicht klassifiziert (offene Klaerung)', kz: null, treatment: null, kategorie: null, in_zahllast: false })] }), META)
    const line = csv.split('\r\n').find(l => l.startsWith('"2025-01-15"'))!
    const cells = line.split(';')
    expect(cells[6]).toBe('""') // Netto leer
    expect(cells[7]).toBe('""') // USt leer
    expect(cells[8]).toBe('""') // Brutto leer
  })

  it('kennzeichnet at_ledger-Belege mit Ledger-Jurisdiktion und nicht-in-Zahllast', () => {
    const csv = buildBeleglisteCsv(resp({ belege: [beleg({ status: 'at_ledger', status_label: 'AT-Ledger (nachrichtlich, nicht in der dt. UStVA)', kz: null, treatment: null, kategorie: null, in_zahllast: false, ledger_jurisdiction: 'AT' })] }), META)
    const line = csv.split('\r\n').find(l => l.startsWith('"2025-01-15"'))!
    const cells = line.split(';')
    expect(line).toContain('AT-Ledger')
    expect(cells[12]).toBe('"AT"')   // Ledger-Spalte
    expect(cells[13]).toBe('"Nein"') // In Zahllast
  })

  it('listet OSS-Belege als nachrichtlich (nicht in Zahllast)', () => {
    const csv = buildBeleglisteCsv(resp({ belege: [beleg({ status: 'oss', status_label: 'OSS EU-B2C (nachrichtlich, separate BZSt-Meldung)', kz: '45', treatment: 'oss', kategorie: null, in_zahllast: false, customer_land: 'ES' })] }), META)
    const line = csv.split('\r\n').find(l => l.startsWith('"2025-01-15"'))!
    expect(line).toContain('OSS EU-B2C')
    expect(line.split(';')[13]).toBe('"Nein"')
  })

  it('schuetzt gegen CSV-Formel-Injection im Kundennamen', () => {
    const csv = buildBeleglisteCsv(resp({ belege: [beleg({ customer_name: '=HYPERLINK("evil")' })] }), META)
    expect(csv).toContain('"\'=HYPERLINK(""evil"")"')
  })

  it('enthaelt den Hinweis zur Ehrlichkeit (nachrichtlich/nicht geraten)', () => {
    const csv = buildBeleglisteCsv(resp(), META)
    expect(csv).toContain('nachrichtlich')
    expect(csv).toContain('nicht geraten')
    expect(csv).toContain('BU-Schluessel')
  })
})

describe('beleglisteCsvFilename', () => {
  const base = (over: Partial<Period>): Period => ({
    scoped: true, year: 2025, quarter: null, month: null, von: null, bis: null, ...over,
  })
  it('baut Monats-Dateinamen mit fuehrender Null', () => {
    expect(beleglisteCsvFilename(base({ month: 3 }))).toBe('2025-03_01_Ausgangsrechnungen_Belegliste.csv')
  })
  it('baut Quartals-Dateinamen', () => {
    expect(beleglisteCsvFilename(base({ quarter: 2 }))).toBe('2025-Q2_01_Ausgangsrechnungen_Belegliste.csv')
  })
  it('baut Jahres-Dateinamen', () => {
    expect(beleglisteCsvFilename(base({}))).toBe('2025_01_Ausgangsrechnungen_Belegliste.csv')
  })
  it('faellt auf gesamt zurueck, wenn nicht scoped (all-time)', () => {
    expect(beleglisteCsvFilename(base({ scoped: false, year: null }))).toBe('gesamt_01_Ausgangsrechnungen_Belegliste.csv')
  })
})
