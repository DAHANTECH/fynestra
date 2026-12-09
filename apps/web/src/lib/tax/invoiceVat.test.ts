import { describe, expect, it } from 'vitest'
import {
  formatVatRate,
  invoiceCustomerKindFromVatId,
  normalizeCountryCode,
  resolveInvoiceVat,
  resolveProductInvoiceVatRate,
  resolveVatRateForRegimeChange,
  shouldReplaceAutomaticVatRate,
  vatRateOptions,
} from './invoiceVat'

describe('invoiceVat', () => {
  it('uses German domestic VAT for DE customers', () => {
    const decision = resolveInvoiceVat('DE', 'b2c')
    expect(decision.rate).toBe(0.19)
    expect(decision.basis).toBe('de-domestic')
  })

  it('normalizes legacy country names before resolving VAT', () => {
    expect(normalizeCountryCode('Deutschland')).toBe('DE')
    expect(normalizeCountryCode('Österreich')).toBe('AT')
    expect(resolveInvoiceVat('Germany', 'b2c').basis).toBe('de-domestic')
  })

  it('derives business customer mode from stored VAT IDs', () => {
    expect(invoiceCustomerKindFromVatId('ATU12345678')).toBe('b2b')
    expect(invoiceCustomerKindFromVatId('')).toBe('b2c')
    expect(invoiceCustomerKindFromVatId(null)).toBe('b2c')
  })

  it('uses reverse charge zero rate for EU B2B outside Germany', () => {
    const decision = resolveInvoiceVat('AT', 'b2b')
    expect(decision.rate).toBe(0)
    expect(decision.basis).toBe('eu-b2b-reverse-charge')
    expect(decision.invoiceNote.toLowerCase()).toContain('reverse-charge')
  })

  it('uses destination standard rate for EU B2C customers', () => {
    const decision = resolveInvoiceVat('NL', 'b2c')
    expect(decision.rate).toBe(0.21)
    expect(decision.basis).toBe('eu-b2c-destination')
  })

  it('uses zero rate for third-country exports', () => {
    const decision = resolveInvoiceVat('CH', 'b2c')
    expect(decision.rate).toBe(0)
    expect(decision.basis).toBe('third-country-export')
  })

  it('keeps manual rates available next to the automatic suggestion', () => {
    const decision = resolveInvoiceVat('FI', 'b2c')
    expect(formatVatRate(0.07)).toBe('7 %')
    expect(formatVatRate(decision.rate)).toBe('25,5 %')
    expect(vatRateOptions(decision).map(option => option.value)).toEqual([0.255, 0.19, 0.07, 0])
  })

  it('preserves catalog VAT for German domestic invoices', () => {
    expect(resolveProductInvoiceVatRate(0.07, resolveInvoiceVat('DE', 'b2c'))).toBe(0.07)
  })

  it('uses the invoice country VAT for cross-border invoice defaults', () => {
    expect(resolveProductInvoiceVatRate(0.19, resolveInvoiceVat('CH', 'b2c'))).toBe(0)
    expect(resolveProductInvoiceVatRate(0.07, resolveInvoiceVat('NL', 'b2c'))).toBe(0.21)
  })

  it('only replaces VAT rates that still match the previous automatic rate', () => {
    expect(shouldReplaceAutomaticVatRate(0.19, 0.19)).toBe(true)
    expect(shouldReplaceAutomaticVatRate(0.19000001, 0.19)).toBe(true)
    expect(shouldReplaceAutomaticVatRate(0.07, 0.19)).toBe(false)
    expect(shouldReplaceAutomaticVatRate(0, 0.19)).toBe(false)
  })

  it('recomputes catalog-derived VAT rates on regime changes without touching manual overrides', () => {
    const de = resolveInvoiceVat('DE', 'b2c')
    const nl = resolveInvoiceVat('NL', 'b2c')

    expect(resolveVatRateForRegimeChange(0.07, de, nl, 0.07)).toBe(0.21)
    expect(resolveVatRateForRegimeChange(0, de, nl, 0.07)).toBe(null)
    expect(resolveVatRateForRegimeChange(0.19, de, nl)).toBe(0.21)
  })
})
