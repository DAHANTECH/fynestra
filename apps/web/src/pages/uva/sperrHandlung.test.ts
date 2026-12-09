import { describe, expect, it } from 'vitest'
import type { SperrGrund, TaxClassificationResponse } from '@/lib/api/taxReport'
import { klaerungMonatAusSuche, uvaPeriodeAusSuche } from '@/lib/period'
import { frischeAntwort, sperrHandlungen, sperrLageAus } from './sperrHandlung'

describe('Frische der Antwort beim Klick auf ELSTER XML', () => {
  const seit = 1_000_000

  it('nur eine nach dem Klick abgeschlossene Antwort zählt', () => {
    expect(frischeAntwort({ data: 'neu', isError: false, dataUpdatedAt: seit + 5 }, seit)).toBe('neu')
    expect(frischeAntwort({ data: 'neu', isError: false, dataUpdatedAt: seit }, seit)).toBe('neu')
  })

  it('ein abgebrochener Refetch mit altem Cache-Stand zählt nicht, auch ohne Fehler', () => {
    expect(frischeAntwort({ data: 'alt', isError: false, dataUpdatedAt: seit - 1 }, seit)).toBeNull()
  })

  it('Fehler oder fehlende Daten zählen nicht', () => {
    expect(frischeAntwort({ data: 'neu', isError: true, dataUpdatedAt: seit + 5 }, seit)).toBeNull()
    expect(frischeAntwort({ data: undefined, isError: false, dataUpdatedAt: seit + 5 }, seit)).toBeNull()
  })
})

const grund = (art: string, periode: string | null = null, in_einnahmen_klaerung: boolean | null = null): SperrGrund =>
  ({ art, text: `Satz zu ${art}`, periode, in_einnahmen_klaerung })
const suche = (pfad: string) => new URLSearchParams(pfad.split('?')[1] ?? '')

describe('Handlungen je Sperrgrund', () => {
  it('nicht eingeordnete Umsätze führen zur Einnahmen-Klärung derselben Periode', () => {
    for (const zeitraum of ['2026-08', '2026-Q3']) {
      const gelistet = ['ausgang_mit_ust', 'ausgang_drittland', 'ausgang_eu_ohne_ust'].map((art) => grund(art, null, true))
      const handlungen = sperrHandlungen(gelistet, zeitraum)
      for (const h of handlungen) {
        expect(h.knopf?.pfad.split('?')[0]).toBe('/einnahmen-klaerung')
        expect(uvaPeriodeAusSuche(suche(h.knopf!.pfad))).toBe(zeitraum)
      }
      expect(handlungen[0].knopf?.label).toBe('Einnahmen einordnen')
    }
  })

  it('Umsätze, die die Einnahmen-Klärung nicht listet, bekommen keinen Knopf dorthin', () => {
    for (const art of ['ausgang_mit_ust', 'ausgang_drittland', 'ausgang_eu_ohne_ust']) {
      for (const flag of [false, null]) {
        const [h] = sperrHandlungen([grund(art, null, flag)], '2026-08')
        expect(h.knopf).toBeNull()
        expect(h.todo).toContain('nicht in der Einnahmen-Klärung')
      }
    }
  })

  it('ein EU-Umsatz ohne USt außerhalb der Einnahmen-Klärung nennt den Weg über die USt-IdNr im Kundenstamm', () => {
    const [eu] = sperrHandlungen([grund('ausgang_eu_ohne_ust', null, false)], '2026-08')
    expect(eu.knopf).toBeNull()
    expect(eu.todo).toContain('USt-IdNr')
    expect(eu.todo).toContain('Kundenstamm')
    // Für die anderen Ausgangsgründe ist die USt-IdNr nicht der Grund, warum die Liste sie nicht zeigt.
    for (const art of ['ausgang_mit_ust', 'ausgang_drittland']) {
      const [h] = sperrHandlungen([grund(art, null, false)], '2026-08')
      expect(h.todo).not.toContain('USt-IdNr')
    }
  })

  it('Herkunft Österreich ohne Meldungsweg und Zielland-Abweichung haben eigene Anweisungen ohne Knopf', () => {
    const [at, ziel] = sperrHandlungen(
      [grund('ausgang_at_ohne_meldung', null, false), grund('ausgang_zielland_abweichung', null, false)], '2026-08')
    expect(at.knopf).toBeNull()
    expect(at.todo).toContain('Meldungsweg')
    expect(ziel.knopf).toBeNull()
    expect(ziel.todo).toContain('Zielland')
  })

  it('ein Klärungspunkt führt zur Maske seines eigenen Monats, auch aus einem Quartal', () => {
    const [h] = sperrHandlungen([grund('klärungspunkt', '2026-07')], '2026-Q3')
    expect(h.knopf?.pfad.split('?')[0]).toBe('/steuerpaket')
    expect(klaerungMonatAusSuche(suche(h.knopf!.pfad))).toEqual({ year: 2026, month: 7 })
  })

  it('ohne Arbeitsseite gibt es keinen Knopf, aber eine ehrliche Anweisung', () => {
    const arten = ['ausgang_eu_ohne_ust', 'prüfvorbehalt', 'prüfvorbehalt_13b', 'auslands_ust',
      'land_unbekannt', 'fremdquelle', 'dublette', 'unbekannte_art']
    for (const h of sperrHandlungen(arten.map((art) => grund(art)), '2026-08')) {
      expect(h.knopf).toBeNull()
      expect(h.todo.length).toBeGreaterThan(20)
    }
    const [eu] = sperrHandlungen([grund('ausgang_eu_ohne_ust')], '2026-08')
    expect(eu.todo).toContain('nicht in der Einnahmen-Klärung')
    const [klärungOhneMonat] = sperrHandlungen([grund('klärungspunkt')], '2026-08')
    expect(klärungOhneMonat.knopf).toBeNull()
  })

  it('übernimmt Text und Reihenfolge des Backends unverändert', () => {
    const gruende = [grund('prüfvorbehalt'), grund('ausgang_mit_ust')]
    expect(sperrHandlungen(gruende, '2026-08').map((h) => h.text)).toEqual(gruende.map((g) => g.text))
  })
})

describe('Stand der Sperre aus der Abfrage', () => {
  const befund = { offen: 0, nicht_bestimmt: 0, gesperrt: false, zeilen: [], gruende: [] }
  const antwort = (period: { month?: number; quarter?: number }, sperrbefund: typeof befund | null = befund) =>
    ({
      period: { scoped: true, year: 2026, month: period.month ?? null, quarter: period.quarter ?? null, von: null, bis: null },
      sperrbefund,
    }) as unknown as TaxClassificationResponse

  it('geladen nur mit einer Antwort genau dieser Periode', () => {
    expect(sperrLageAus('2026-08', { isError: false, isFetching: false, data: antwort({ month: 8 }) })).toEqual({ zustand: 'geladen', befund })
    expect(sperrLageAus('2026-Q3', { isError: false, isFetching: false, data: antwort({ quarter: 3 }) })).toEqual({ zustand: 'geladen', befund })
  })

  it('eine Antwort für einen anderen Zeitraum gilt als nicht geladen', () => {
    expect(sperrLageAus('2026-08', { isError: false, isFetching: false, data: antwort({ month: 7 }) }).zustand).toBe('lädt')
    expect(sperrLageAus('2026-08', { isError: false, isFetching: false, data: antwort({ quarter: 3 }) }).zustand).toBe('lädt')
  })

  it('während einer Neuabfrage gilt eine gecachte Freigabe nicht, eine gecachte Sperre bleibt', () => {
    expect(sperrLageAus('2026-08', { isError: false, isFetching: true, data: antwort({ month: 8 }) }).zustand).toBe('lädt')
    const gesperrt = { ...befund, nicht_bestimmt: 1, gesperrt: true }
    const lage = sperrLageAus('2026-08', { isError: false, isFetching: true, data: antwort({ month: 8 }, gesperrt) })
    expect(lage).toEqual({ zustand: 'geladen', befund: gesperrt })
  })

  it('lädt ohne Daten, Fehler bei Abfragefehler oder fehlendem Befund', () => {
    expect(sperrLageAus('2026-08', { isError: false, isFetching: false, data: undefined }).zustand).toBe('lädt')
    expect(sperrLageAus('2026-08', { isError: true, isFetching: false, data: antwort({ month: 8 }) }).zustand).toBe('fehler')
    expect(sperrLageAus('2026-08', { isError: false, isFetching: false, data: antwort({ month: 8 }, null) }).zustand).toBe('fehler')
  })
})
