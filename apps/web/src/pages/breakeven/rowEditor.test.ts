import { describe, it, expect } from 'vitest'
import { parseNum, parseNumKeep } from './rowEditor'

describe('parseNum', () => {
  it('leer/ungueltig/negativ -> 0', () => {
    expect(parseNum('')).toBe(0)
    expect(parseNum('abc')).toBe(0)
    expect(parseNum('-5')).toBe(0)
    expect(parseNum('1,5')).toBe(1.5)
  })
})

describe('parseNumKeep (kein stilles 0 beim Leeren eines bestehenden Feldes)', () => {
  it('leeres/ungueltiges Feld behaelt den Vorwert', () => {
    expect(parseNumKeep('', 42)).toBe(42)      // Feld geleert -> kein 0, echter Wert bleibt
    expect(parseNumKeep('   ', 42)).toBe(42)
    expect(parseNumKeep('abc', 42)).toBe(42)
    expect(parseNumKeep('-5', 42)).toBe(42)    // negativ ungueltig -> Vorwert
  })
  it('gueltige Eingabe gewinnt - auch explizit 0', () => {
    expect(parseNumKeep('0', 42)).toBe(0)      // bewusst 0 getippt -> 0
    expect(parseNumKeep('17,5', 42)).toBe(17.5)
  })
})
