import { describe, it, expect } from 'vitest'
import { iabSchaetzung } from './iabSchaetzung'

describe('iabSchaetzung', () => {
  it('20.000 € bei 42 %: IAB 10.000, Stundung 4.200, Sonder-AfA 8.000', () => {
    expect(iabSchaetzung(20000, 42)).toEqual({ iab: 10000, stundung: 4200, sonderAfa: 8000 })
  })
  it('robust gegen 0 und negativ', () => {
    expect(iabSchaetzung(0, 42)).toEqual({ iab: 0, stundung: 0, sonderAfa: 0 })
    expect(iabSchaetzung(-5000, 42)).toEqual({ iab: 0, stundung: 0, sonderAfa: 0 })
  })
})
