import { describe, it, expect } from 'vitest'
import type { VendorRow } from '@/lib/api/types'
import { buildVendorCsv } from './vendorCsv'

function vendor(p: Partial<VendorRow>): VendorRow {
  return {
    id: 'v', name: 'V', category_name: 'Kat', category_id: 'c1',
    cost_type: 'BETRIEBSAUSG', status: 'active', rhythm: 'monthly',
    price_netto: 0, monthly_cost: 0, yearly_cost: 0, biz_share: 1,
    has_override: false, email: null, ust_idnr: null, iban: null,
    strasse: null, plz: null, ort: null, land: null, notes: null, url: null,
    ist_jahr: 0, monthly_cost_brutto: 0, yearly_cost_brutto: 0, ist_jahr_brutto: 0, ausgaben_typ: 'abo', last_expense_date: null,
    ...p,
  }
}

describe('buildVendorCsv', () => {
  it('erste Zeile ist die Kopfzeile', () => {
    const csv = buildVendorCsv([], 'biz')
    expect(csv.split('\r\n')[0]).toBe('"Name";"Kategorie";"Bereich";"Status";"Rhythmus";"Plan/Jahr";"Ist/Jahr";"Geschäftsanteil %";"USt-IdNr";"IBAN";"Anschrift"')
  })

  it('escaped Semikolon und Anfuehrungszeichen im Namen', () => {
    const csv = buildVendorCsv([vendor({ name: 'A; "B"', category_name: 'Software' })], 'biz')
    const row = csv.split('\r\n')[1]
    expect(row.startsWith('"A; ""B""";"Software"')).toBe(true)
  })

  it('Zahlen mit Komma-Dezimaltrenner, biz vs brutto', () => {
    const v = vendor({
      yearly_cost: 1200.5, yearly_cost_brutto: 2400, ist_jahr: 80, ist_jahr_brutto: 160, biz_share: 0.5,
    })
    const biz = buildVendorCsv([v], 'biz').split('\r\n')[1].split(';')
    // Spalten: 0 Name,1 Kat,2 Bereich,3 Status,4 Rhythmus,5 Plan/Jahr,6 Ist/Jahr,7 Anteil
    expect(biz[5]).toBe('"1200,50"')
    expect(biz[6]).toBe('"80,00"')
    expect(biz[7]).toBe('"50"')
    const brutto = buildVendorCsv([v], 'gesamt').split('\r\n')[1].split(';')
    expect(brutto[5]).toBe('"2400,00"')
    expect(brutto[6]).toBe('"160,00"')
  })

  it('Bereich- und Status-Label', () => {
    const csv = buildVendorCsv([vendor({ cost_type: 'PRIVATAUSG', status: 'cancelled' })], 'gesamt')
    const cols = csv.split('\r\n')[1].split(';')
    expect(cols[2]).toBe('"Privat"')
    expect(cols[3]).toBe('"Gekündigt"')
  })

  it('entschaerft Formel-Injection (fuehrendes =,+,-,@)', () => {
    const csv = buildVendorCsv([vendor({ name: '=HYPERLINK("evil")', ust_idnr: '@cmd' })], 'biz')
    const cols = csv.split('\r\n')[1].split(';')
    expect(cols[0]).toBe('"\'=HYPERLINK(""evil"")"')  // ' vorangestellt, " verdoppelt
    expect(cols[8]).toBe('"\'@cmd"')
    // normaler Name bleibt unveraendert
    const ok = buildVendorCsv([vendor({ name: 'Adobe' })], 'biz').split('\r\n')[1].split(';')
    expect(ok[0]).toBe('"Adobe"')
  })

  it('Anschrift kombiniert Strasse, PLZ Ort, Land', () => {
    const csv = buildVendorCsv([vendor({ strasse: 'Hauptstr. 1', plz: '12345', ort: 'Berlin', land: 'DE' })], 'biz')
    const cols = csv.split('\r\n')[1].split(';')
    expect(cols[10]).toBe('"Hauptstr. 1, 12345 Berlin, DE"')
  })
})
