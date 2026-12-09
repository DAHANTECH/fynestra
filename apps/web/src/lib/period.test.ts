import { describe, expect, it } from 'vitest'
import {
  einnahmenKlaerungLink, klaerungMonatAusSuche, steuerpaketKlaerungLink, uvaPeriodeAusSuche, uvaSeiteLink,
  zeitraumParams,
} from './period'

describe('Zeitraum-Übergabe an Einnahmen-Klärung und Klärungsmaske', () => {
  it('Zeitraum wird zum Fenster der tax-report-Abfragen', () => {
    expect(zeitraumParams('2026-08')).toEqual({ year: 2026, month: 8 })
    expect(zeitraumParams('2026-Q3')).toEqual({ year: 2026, quarter: 3 })
    expect(zeitraumParams('2026-13')).toBeNull()
    expect(zeitraumParams('kaputt')).toBeNull()
  })

  it('Link zur Einnahmen-Klärung trägt den Zeitraum im selben Parameter wie die UVA-Seite', () => {
    const [pfad, suche] = einnahmenKlaerungLink('2026-Q3').split('?')
    expect(pfad).toBe('/einnahmen-klaerung')
    expect(uvaPeriodeAusSuche(new URLSearchParams(suche))).toBe('2026-Q3')
  })

  it('Klärungsmonat hin und zurück, ungültige Werte ergeben null', () => {
    const [pfad, suche] = steuerpaketKlaerungLink('2026-08').split('?')
    expect(pfad).toBe('/steuerpaket')
    expect(klaerungMonatAusSuche(new URLSearchParams(suche))).toEqual({ year: 2026, month: 8 })
    expect(klaerungMonatAusSuche(new URLSearchParams('klaerung=2026-Q3'))).toBeNull()
    expect(klaerungMonatAusSuche(new URLSearchParams('klaerung=2026-00'))).toBeNull()
    expect(klaerungMonatAusSuche(new URLSearchParams(''))).toBeNull()
  })
})

describe('Zeitraum-Übergabe vom Steuerpaket an die UVA-Seite', () => {
  it('ELSTER-Link übergibt den gewählten Zeitraum', () => {
    for (const zeitraum of ['2026-Q2', '2026-06']) {
      const [pfad, suche] = uvaSeiteLink(zeitraum).split('?')
      expect(pfad).toBe('/umsatzsteuer-voranmeldung')
      expect(uvaPeriodeAusSuche(new URLSearchParams(suche))).toBe(zeitraum)
    }
  })

  it('ohne oder mit ungültigem Zeitraum greift der bisherige Start der UVA-Seite', () => {
    expect(uvaPeriodeAusSuche(new URLSearchParams(''))).toBeNull()
    expect(uvaPeriodeAusSuche(new URLSearchParams('periode=2026-Q5'))).toBeNull()
    expect(uvaPeriodeAusSuche(new URLSearchParams('periode=2026-13'))).toBeNull()
    expect(uvaPeriodeAusSuche(new URLSearchParams('periode=kaputt'))).toBeNull()
  })
})
