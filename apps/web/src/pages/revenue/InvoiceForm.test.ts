import { describe, expect, it } from 'vitest'
import {
  invoiceDescriptionFromSelection,
  invoiceNotesWithTaxNote,
  invoiceProductSelectValue,
} from './InvoiceForm'

const products = [
  { id: '1001', name: 'Beispielprodukt A', sku: 'TEST-A', unit: 'Stk', default_price_netto: 100, ust_rate: 0.19 },
  { id: '1002', name: 'Beispielprodukt B', sku: 'TEST-B', unit: 'Stk', default_price_netto: 200, ust_rate: 0.19 },
  { id: '1003', name: 'Beispielprodukt F', sku: 'TEST-F', unit: 'Stk', default_price_netto: 50, ust_rate: 0.19 },
]

describe('Produktauswahl aus geladenen Daten', () => {
  it('zeigt bekannte Produkte direkt als Dropdown-Auswahl an', () => {
    expect(invoiceProductSelectValue('Beispielprodukt A', products)).toBe('1001')
  })

  it('erfindet ohne geladenen Katalog keine Auswahl und erhält Freitext', () => {
    expect(invoiceProductSelectValue('Beispielprodukt A')).toBe('__custom__')
    expect(invoiceDescriptionFromSelection('Beispielprodukt A', '__custom__')).toBe('Beispielprodukt A')
    expect(invoiceDescriptionFromSelection('Eigener Text', '1001')).toBe('Eigener Text')
  })

  it('wechselt bei individuellen Bezeichnungen auf Freitext', () => {
    expect(invoiceProductSelectValue('Individuelle Sonderleistung')).toBe('__custom__')
  })

  it('uebernimmt ein gewaehltes Produkt direkt in die Positionsbeschreibung', () => {
    expect(invoiceDescriptionFromSelection('Eigene Formulierung', '1002', products)).toBe('Beispielprodukt B')
  })

  it('leert die Beschreibung beim Wechsel von Produkt auf Freitext', () => {
    expect(invoiceDescriptionFromSelection('Beispielprodukt F', '__custom__', products)).toBe('')
  })

  it('behaelt vorhandenen Freitext beim erneuten Freitext-Modus', () => {
    expect(invoiceDescriptionFromSelection('Individueller Paketpreis', '__custom__')).toBe('Individueller Paketpreis')
  })

  it('aktualisiert Steuerhinweise ohne bestehende Freitextnotizen zu verlieren', () => {
    expect(invoiceNotesWithTaxNote(
      'Zahlbar innerhalb von 14 Tagen\n\nSteuerhinweis: Alter Hinweis\n\nInterne Notiz bleibt.',
      'Steuerhinweis: Reverse-Charge; Steuerschuldnerschaft des Leistungsempfaengers.',
    )).toBe('Zahlbar innerhalb von 14 Tagen\n\nSteuerhinweis: Reverse-Charge; Steuerschuldnerschaft des Leistungsempfaengers.\n\nInterne Notiz bleibt.')
  })
})
