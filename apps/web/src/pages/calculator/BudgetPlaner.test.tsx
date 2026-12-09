import { describe, expect, it } from 'vitest'
import { DEFAULT_KERN_INPUT } from './kernView'
import { budgetKvMon } from './BudgetPlaner'

describe('budgetKvMon', () => {
  it('nutzt ohne manuelles Budget-Netto den Kernrechner-Mindestbeitrag', () => {
    expect(budgetKvMon(DEFAULT_KERN_INPUT, null)).toBe(283)
  })

  it('leitet KV/PV dynamisch aus manuell gesetztem Monats-Netto ab', () => {
    expect(budgetKvMon(DEFAULT_KERN_INPUT, 4200)).toBe(1249)
  })

  it('nutzt bei vorhandenem Kerngewinn den Kernrechner-Wert', () => {
    expect(budgetKvMon({ ...DEFAULT_KERN_INPUT, gewinn: 105000 }, null)).toBe(1249)
  })
})
