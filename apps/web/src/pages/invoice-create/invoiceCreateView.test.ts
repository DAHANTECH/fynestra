import { describe, expect, it } from 'vitest'
import { buildInvoiceBody, composeInvoiceNotes, netPriceFromInput, summarizeDraft } from './invoiceCreateView'

describe('invoiceCreateView', () => {
  it('konvertiert Brutto-Preise in Netto-Positionen', () => {
    expect(netPriceFromInput(119, 0.19, 'brutto')).toBe(100)
    expect(netPriceFromInput(107, 0.07, 'brutto')).toBe(100)
  })

  it('summiert Draft-Positionen in beiden Preis-Modi konsistent', () => {
    const positions = [{ description: 'Beratung', quantity: 2, unit_price: 119, ust_rate: 0.19 }]
    expect(summarizeDraft(positions, 'brutto')).toEqual({ netto: 200, ust: 38, brutto: 238 })
    expect(summarizeDraft(positions, 'netto')).toEqual({ netto: 238, ust: 45.22, brutto: 283.22 })
  })

  it('baut den API-Body ohne leere optionale Felder', () => {
    const body = buildInvoiceBody({
      customerId: 'c1',
      date: '2026-06-10',
      invoiceNumber: '',
      title: ' Rechnung ',
      notes: '',
      mode: 'brutto',
      positions: [{ description: ' Leistung ', quantity: 1, unit_price: 119, ust_rate: 0.19 }],
    })
    expect(body.invoice_number).toBeUndefined()
    expect(body.description).toBe('Rechnung')
    expect(body.notes).toBeUndefined()
    expect(body.positions[0]).toEqual({
      description: 'Leistung',
      quantity: 1,
      unit_price_netto: 100,
      ust_rate: 0.19,
    })
  })

  it('trennt Zahlungsbedingung und Nachbemerkung mit einem Absatz', () => {
    expect(composeInvoiceNotes(' Zahlbar sofort ', ' Danke ')).toBe('Zahlbar sofort\n\nDanke')
    expect(composeInvoiceNotes('Zahlbar sofort', 'Danke', 'Steuerhinweis')).toBe('Zahlbar sofort\n\nSteuerhinweis\n\nDanke')
    expect(composeInvoiceNotes('', 'Danke')).toBe('Danke')
    expect(composeInvoiceNotes('Zahlbar sofort', '')).toBe('Zahlbar sofort')
  })
})
