import { describe, expect, it, vi } from 'vitest'
import { invalidiereSteuerSichten } from './taxReport'

describe('Stammdatenänderung und Steuersichten', () => {
  it('lässt Paketsperre, Kennzahlen und Einnahmen-Klärung neu berechnen', () => {
    const invalidateQueries = vi.fn()
    invalidiereSteuerSichten({ invalidateQueries } as never)
    expect(invalidateQueries.mock.calls.map(([arg]) => arg.queryKey)).toEqual([
      ['tax-classification'], ['steuerpaket-preview'], ['einnahmen-klaerung'],
    ])
  })
})
