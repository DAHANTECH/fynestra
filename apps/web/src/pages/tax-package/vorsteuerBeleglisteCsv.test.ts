import { describe, it, expect } from 'vitest'
import {
  buildVorsteuerBeleglisteCsv,
  canExportVorsteuerBelegliste,
  vorsteuerBeleglisteCsvFilename,
} from './vorsteuerBeleglisteCsv'
import type { VorsteuerBeleglisteResponse, VorsteuerBelegItem, Period } from '@/lib/api/taxReport'

// Minimal-Beleg mit sinnvollen Defaults (abziehbare Inlands-Vorsteuer); Tests ueberschreiben gezielt.
function beleg(over: Partial<VorsteuerBelegItem> = {}): VorsteuerBelegItem {
  return {
    id: 'tx_1', date: '2025-01-15', invoice_number: 'ER-1001',
    vendor_id: 'vendor-1',
    vendor_name: 'Bueromaterial GmbH', vendor_land: 'DE',
    category_id: 'cat-office', category_name: 'Bürobedarf', cost_type: 'BETRIEBSAUSG',
    netto: 100, ust_amount: 19, brutto: 119, rate: 0.19, biz_share: 1,
    vorsteuer_gewichtet: 19, vorsteuer_voll: 19,
    status: 'vorsteuer_inland', status_label: 'Inlands-Vorsteuer (KZ 66)', kz: '66',
    datev_konto: '6815', datev_konto_name: 'Bürobedarf', datev_gegenkonto: null,
    datev_bu_schluessel: null, datev_kontierungsstatus: 'Sachkonto aus SKR04-Kategorie-Mapping',
    mapping_status: 'mapping_vorhanden',
    beleg_path: '/belege/er-1001.pdf', external_id: 'lex_1001',
    source: 'lexoffice', description: 'Bueromaterial', ...over,
  }
}

function resp(over: Partial<VorsteuerBeleglisteResponse> = {}): VorsteuerBeleglisteResponse {
  const belege = over.belege ?? [beleg()]
  return {
    period: { scoped: true, year: 2025, quarter: 1, month: null, von: '2025-01-01', bis: '2025-04-01' },
    belege,
    summary: {
      total: belege.length,
      by_status: [{
        status: 'vorsteuer_inland', label: 'Inlands-Vorsteuer (KZ 66)',
        count: belege.length, vorsteuer_gewichtet: 19, vorsteuer_voll: 19, ust_betroffen: 19,
      }],
      kz66_total: 19,
      igerwerb_vorsteuer_kz61: 0,
    },
    ...over,
  }
}

const META = { periodLabel: 'Quartal 1/2025' }

describe('canExportVorsteuerBelegliste', () => {
  it('gibt Export nur frei, wenn Belege vorhanden sind', () => {
    expect(canExportVorsteuerBelegliste(resp())).toBe(true)
    expect(canExportVorsteuerBelegliste(resp({
      belege: [], summary: { total: 0, by_status: [], kz66_total: 0, igerwerb_vorsteuer_kz61: 0 },
    }))).toBe(false)
    expect(canExportVorsteuerBelegliste(undefined)).toBe(false)
  })
})

describe('buildVorsteuerBeleglisteCsv', () => {
  it('enthaelt Kopfblock mit Zeitraum, KZ-66- und KZ-61-Summe', () => {
    const csv = buildVorsteuerBeleglisteCsv(resp(), META)
    expect(csv).toContain('Vorsteuer-Belegliste (Ausgaben, KZ 66 / KZ 61)')
    expect(csv).toContain('Quartal 1/2025')
    expect(csv).toContain('Abziehbare Vorsteuer KZ 66 (gewichtet)')
    expect(csv).toContain('i.g.-Erwerb Vorsteuer KZ 61 (gewichtet)')
  })

  it('nutzt CRLF, Semikolon, Sortierspalten und Komma-Dezimaltrenner (DE/Excel), 24 Spalten', () => {
    const csv = buildVorsteuerBeleglisteCsv(
      resp({ belege: [beleg({ netto: 1234.56, ust_amount: 234.57, vorsteuer_gewichtet: 234.57, vorsteuer_voll: 234.57 })] }), META)
    expect(csv).toContain('\r\n')
    expect(csv).toContain('"Datum";"Belegart";"DATEV-Belegtyp";"Belegnummer"')
    const line = csv.split('\r\n').find(l => l.startsWith('"2025-01-15"'))!
    const cells = line.split(';')
    expect(cells).toHaveLength(24)
    expect(cells[1]).toBe('"Eingangsrechnung"')
    expect(cells[2]).toBe('"eingangsrechnung"')
    expect(cells[15]).toBe('"6815"')
    expect(cells[16]).toBe('"Bürobedarf"')
    expect(cells[17]).toBe('""') // Gegenkonto nicht geraten
    expect(cells[18]).toBe('""') // BU-Schluessel nicht geraten
    expect(line).toContain('234,57')
  })

  it('formatiert den Satz als Prozent (0.19 -> 19,00%)', () => {
    const csv = buildVorsteuerBeleglisteCsv(resp(), META)
    const line = csv.split('\r\n').find(l => l.startsWith('"2025-01-15"'))!
    expect(line.split(';')[9]).toBe('"19,00%"')
  })

  it('trennt gewichtete und volle Vorsteuer bei gemischtem biz_share', () => {
    // bewusster Misch-Fall (0<biz_share<1): gewichtet < voll, beide Spalten getrennt sichtbar.
    const csv = buildVorsteuerBeleglisteCsv(
      resp({ belege: [beleg({ biz_share: 0.5, vorsteuer_gewichtet: 9.5, vorsteuer_voll: 19 })] }), META)
    const cells = csv.split('\r\n').find(l => l.startsWith('"2025-01-15"'))!.split(';')
    expect(cells[10]).toBe('"0,50"')  // biz_share
    expect(cells[11]).toBe('"9,50"')  // Vorsteuer gewichtet
    expect(cells[12]).toBe('"19,00"') // Vorsteuer voll
  })

  it('weist review_auslands_ust mit USt aber Vorsteuer 0 aus (nicht abziehbar)', () => {
    const csv = buildVorsteuerBeleglisteCsv(resp({
      belege: [beleg({
        vendor_name: 'Amazon EU S.a.r.l.', vendor_land: 'LU', ust_amount: 4.72,
        vorsteuer_gewichtet: 0, vorsteuer_voll: 0, kz: null,
        status: 'review_auslands_ust',
        status_label: 'Auslaendische/ungeklaerte USt - NICHT abziehbar (Klaerung)',
      })],
    }), META)
    const cells = csv.split('\r\n').find(l => l.startsWith('"2025-01-15"'))!.split(';')
    expect(cells[7]).toBe('"4,72"')   // USt gebucht sichtbar
    expect(cells[11]).toBe('"0,00"')  // Vorsteuer gewichtet 0
    expect(cells[12]).toBe('"0,00"')  // Vorsteuer voll 0
    expect(cells[14]).toBe('""')      // KZ leer (kein Abzug)
    expect(csv).toContain('NICHT abziehbar')
  })

  it('listet §13b-Abzug mit KZ 66 (netto gebucht, ust_amount 0)', () => {
    const csv = buildVorsteuerBeleglisteCsv(resp({
      belege: [beleg({
        vendor_name: 'EU Dienstleister', vendor_land: 'FR', netto: 100, ust_amount: 0,
        rate: 0.19, vorsteuer_gewichtet: 19, vorsteuer_voll: 19, kz: '66',
        status: 'reverse_charge_13b', status_label: 'Reverse Charge § 13b - Vorsteuerabzug (KZ 66)',
      })],
    }), META)
    const cells = csv.split('\r\n').find(l => l.startsWith('"2025-01-15"'))!.split(';')
    expect(cells[7]).toBe('"0,00"')   // USt gebucht 0 (netto gebucht)
    expect(cells[11]).toBe('"19,00"') // Vorsteuer gewichtet
    expect(cells[14]).toBe('"66"')    // KZ 66
    expect(csv).toContain('Reverse Charge § 13b')
  })

  it('laesst Betrag-unbekannte Felder leer - kein erfundenes 0,00', () => {
    const csv = buildVorsteuerBeleglisteCsv(resp({
      belege: [beleg({ netto: null, ust_amount: null, brutto: null, rate: null })],
    }), META)
    const cells = csv.split('\r\n').find(l => l.startsWith('"2025-01-15"'))!.split(';')
    expect(cells[6]).toBe('""')  // Netto leer
    expect(cells[7]).toBe('""')  // USt leer
    expect(cells[8]).toBe('""')  // Brutto leer
    expect(cells[9]).toBe('""')  // Satz leer
  })

  it('schuetzt gegen CSV-Formel-Injection im Lieferantennamen', () => {
    const csv = buildVorsteuerBeleglisteCsv(resp({ belege: [beleg({ vendor_name: '=HYPERLINK("evil")' })] }), META)
    expect(csv).toContain('"\'=HYPERLINK(""evil"")"')
  })

  it('enthaelt den Ehrlichkeits-Hinweis (KZ 66/61, §13b-Schuld nicht enthalten, nicht abziehbar)', () => {
    const csv = buildVorsteuerBeleglisteCsv(resp(), META)
    expect(csv).toContain('KZ 61')
    expect(csv).toContain('NICHT enthalten')
    expect(csv).toContain('NICHT abziehbar')
  })
})

describe('vorsteuerBeleglisteCsvFilename', () => {
  const base = (over: Partial<Period>): Period => ({
    scoped: true, year: 2025, quarter: null, month: null, von: null, bis: null, ...over,
  })
  it('baut Monats-Dateinamen mit fuehrender Null', () => {
    expect(vorsteuerBeleglisteCsvFilename(base({ month: 3 }))).toBe('2025-03_02_Eingangsrechnungen_Vorsteuer.csv')
  })
  it('baut Quartals-Dateinamen', () => {
    expect(vorsteuerBeleglisteCsvFilename(base({ quarter: 2 }))).toBe('2025-Q2_02_Eingangsrechnungen_Vorsteuer.csv')
  })
  it('baut Jahres-Dateinamen', () => {
    expect(vorsteuerBeleglisteCsvFilename(base({}))).toBe('2025_02_Eingangsrechnungen_Vorsteuer.csv')
  })
  it('faellt auf gesamt zurueck, wenn nicht scoped (all-time)', () => {
    expect(vorsteuerBeleglisteCsvFilename(base({ scoped: false, year: null }))).toBe('gesamt_02_Eingangsrechnungen_Vorsteuer.csv')
  })
})
