import { describe, it, expect } from 'vitest'
import { summarizeLedger } from '../../lib/api/taxReport'

describe('summarizeLedger', () => {
  it('trennt einreichbar (DE) von Abgleich (AT/OSS)', () => {
    const view = { jurisdictions: [
      { jurisdiction: 'DE', count: 1, bemessung: 1000, steuer: 190, einreichbar: true },
      { jurisdiction: 'AT', count: 1, bemessung: 1000, steuer: 200, einreichbar: false },
    ], hinweis: 'x' }
    const s = summarizeLedger(view)
    expect(s.einreichbar.map(j => j.jurisdiction)).toEqual(['DE'])
    expect(s.abgleich.map(j => j.jurisdiction)).toEqual(['AT'])
  })
})
