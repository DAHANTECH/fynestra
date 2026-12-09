import { describe, it, expect } from 'vitest'
import {
  desMonats, klärungKurzinfo, kurzinfoText, geänderteFelder,
  type Klärung, type Belegfakt,
} from './taxPackageKlaerung'

function klärung(teil: Partial<Klärung>): Klärung {
  return {
    id: 'tpk-1', period_year: 2030, period_index: 5, position: 1, punkt: 'Punkt',
    status: 'OFFEN', versandhindernis: true, sperrt_versand: true, sachverhalt: '',
    nächster_schritt: '', entschieden_am: null, status_zusatz: '', status_text: 'OFFEN',
    quelle: 'maske', created_at: '2030-05-01 10:00:00', updated_at: null, ...teil,
  }
}

const belegfakt = { period_index: 5 } as Belegfakt

describe('desMonats', () => {
  it('liefert nur die Zeilen des Monats, auch ohne geladene Liste', () => {
    const zeilen = [klärung({ id: 'a', period_index: 5 }), klärung({ id: 'b', period_index: 6 })]
    expect(desMonats(zeilen, 5).map(z => z.id)).toEqual(['a'])
    expect(desMonats(undefined, 5)).toEqual([])
  })
})

describe('klärungKurzinfo und kurzinfoText', () => {
  it('zählt offene und sperrende Punkte getrennt', () => {
    const info = klärungKurzinfo([
      klärung({ status: 'OFFEN', sperrt_versand: false, versandhindernis: false }),
      klärung({ status: 'OFFEN', sperrt_versand: true }),
      klärung({ status: 'ERLEDIGT', sperrt_versand: false }),
    ], [belegfakt])
    expect(info).toEqual({ gesamt: 3, offen: 2, sperrend: 1, belegfakten: 1 })
    expect(kurzinfoText(info)).toBe('Klärungsbedarf 3 · 2 offen · 1 sperrt den Versand')
  })

  it('nennt offen ohne Versandhindernis nicht als Sperre', () => {
    const info = klärungKurzinfo([klärung({ sperrt_versand: false, versandhindernis: false })], [])
    expect(kurzinfoText(info)).toBe('Klärungsbedarf 1 · 1 offen')
  })

  it('zeigt einen leeren Monat ehrlich als ohne Punkte', () => {
    expect(kurzinfoText(klärungKurzinfo([], []))).toBe('Klärungsbedarf: keine Punkte')
    expect(kurzinfoText(klärungKurzinfo([klärung({ status: 'ERLEDIGT', sperrt_versand: false })], [])))
      .toBe('Klärungsbedarf 1 · nichts offen')
  })
})

describe('geänderteFelder', () => {
  it('sendet nur Felder, die sich wirklich geändert haben', () => {
    const original = klärung({ punkt: 'A', sachverhalt: 'alt', nächster_schritt: 'x' })
    const entwurf = { punkt: 'A', sachverhalt: 'neu', nächster_schritt: 'x', status_zusatz: '' }
    expect(geänderteFelder(original, entwurf, ['punkt', 'sachverhalt', 'nächster_schritt', 'status_zusatz']))
      .toEqual({ sachverhalt: 'neu' })
  })

  it('liefert ein leeres Objekt, wenn nichts geändert wurde', () => {
    const original = klärung({})
    expect(geänderteFelder(original, { punkt: original.punkt }, ['punkt'])).toEqual({})
  })
})
