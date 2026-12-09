import { describe, it, expect } from 'vitest'
import { tierAllows } from './tier'

describe('tierAllows', () => {
  it('erlaubt gleiches Tier', () => {
    expect(tierAllows('basis', 'basis')).toBe(true)
    expect(tierAllows('pro', 'pro')).toBe(true)
  })
  it('hoeheres Tier schaltet niedrigeres frei', () => {
    expect(tierAllows('pro', 'basis')).toBe(true)
  })
  it('niedrigeres Tier sperrt hoeheres', () => {
    expect(tierAllows('basis', 'pro')).toBe(false)
  })
})
