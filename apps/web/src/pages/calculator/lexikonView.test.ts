import { describe, it, expect } from 'vitest'
import { entryMatches, type Cat } from './lexikonView'

const E = (searchText: string, tags: Cat[]) => ({ searchText, tags })
const cats = (...c: Cat[]) => new Set<Cat>(c)

describe('entryMatches - Lexikon Filter (byte-treu zu rlWikiFilter)', () => {
  it('ohne Query und ohne Kategorie: immer sichtbar', () => {
    expect(entryMatches(E('GmbH Thesaurierung', ['gmbh']), '', cats())).toBe(true)
  })

  it('Volltext-Substring, case-insensitive', () => {
    expect(entryMatches(E('§ 34a Thesaurierungsbegünstigung', ['eu']), 'THESAURIER', cats())).toBe(true)
    expect(entryMatches(E('Bilanzierungspflicht', ['eu']), 'gmbh', cats())).toBe(false)
  })

  it('Query wird getrimmt', () => {
    expect(entryMatches(E('SteuerTipps Strategie', ['strat']), '  steuerTipps  ', cats())).toBe(true)
  })

  it('Kategorie-Filter: mind. ein aktives Tag muss vorhanden sein (OR)', () => {
    const e = E('Vergleich EU vs GmbH', ['eu', 'gmbh'])
    expect(entryMatches(e, '', cats('gmbh'))).toBe(true)
    expect(entryMatches(e, '', cats('strat'))).toBe(false)
    expect(entryMatches(e, '', cats('strat', 'eu'))).toBe(true)
  })

  it('Text UND Kategorie müssen beide matchen', () => {
    const e = E('GmbH Investments ETF', ['gmbh', 'strat'])
    expect(entryMatches(e, 'etf', cats('gmbh'))).toBe(true)
    expect(entryMatches(e, 'etf', cats('eu'))).toBe(false) // Kategorie passt nicht
    expect(entryMatches(e, 'immobilie', cats('gmbh'))).toBe(false) // Text passt nicht
  })

  it('leere Query (nur Whitespace) zählt als kein Textfilter', () => {
    expect(entryMatches(E('irgendwas', ['eu']), '   ', cats())).toBe(true)
  })
})
