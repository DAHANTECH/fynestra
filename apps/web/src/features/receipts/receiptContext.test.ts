import { describe, expect, it } from 'vitest'
import { parseReceiptBookingContext, receiptInitialValuesFromBookingContext } from './receiptContext'

describe('receipt booking context', () => {
  it('parses booking context from receipt query params', () => {
    const params = new URLSearchParams({
      booking_id: 'bt-123',
      booking_date: '2026-04-30',
      booking_amount: '-103.34',
      booking_counterparty: 'ABRECHNUNG KARTE',
    })

    expect(parseReceiptBookingContext(params)).toEqual({
      bookingId: 'bt-123',
      bookingDate: '2026-04-30',
      bookingAmount: '-103.34',
      counterparty: 'ABRECHNUNG KARTE',
    })
  })

  it('returns null without a booking id', () => {
    expect(parseReceiptBookingContext(new URLSearchParams({ booking_date: '2026-04-30' }))).toBeNull()
  })

  it('prefills receipt fields without losing the signed bank amount', () => {
    const initialValues = receiptInitialValuesFromBookingContext({
      bookingId: 'bt-123',
      bookingDate: '2026-04-30',
      bookingAmount: '-103.34',
      counterparty: 'ABRECHNUNG KARTE',
    })

    expect(initialValues.document_date).toBe('2026-04-30')
    expect(initialValues.gross_amount).toBe('103,34')
    expect(initialValues.notes).toContain('Buchungs-ID: bt-123')
    expect(initialValues.notes).toContain('Bankbetrag: -103.34 EUR')
  })

  it('does not prefill invalid dates or amounts', () => {
    const initialValues = receiptInitialValuesFromBookingContext({
      bookingId: 'bt-123',
      bookingDate: '30.04.2026',
      bookingAmount: 'nicht-auswertbar',
      counterparty: '',
    })

    expect(initialValues.document_date).toBeUndefined()
    expect(initialValues.gross_amount).toBeUndefined()
    expect(initialValues.notes).toContain('Buchungs-ID: bt-123')
  })
})
