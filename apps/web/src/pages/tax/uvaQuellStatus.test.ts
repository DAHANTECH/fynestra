import { describe, it, expect } from 'vitest'
import { uvaQuellId, uvaQuellStatus, quellFristErledigt } from './uvaQuellStatus'

const FRISTEN = [
  { id: 'ustva-2026-10-zahlung', titel: 'Zahlung Oktober', faellig: '2026-12-10', status: 'erledigt' },
  { id: 'ustva-2026-10', titel: 'USt-Voranmeldung Oktober 2026', faellig: '2026-12-10', status: 'erledigt' },
  { id: 'ustva-2026-10-berichtigung', titel: 'Berichtigung Oktober', faellig: '2026-12-01', status: 'offen' },
  { id: 'ustva-2026-1', titel: 'Falsch formatiert', faellig: '2026-03-10', status: 'offen' },
  { id: 'ustva-2026-11', titel: 'USt-Voranmeldung November 2026', faellig: '2027-01-11', status: 'offen' },
  { id: 'ustva-2026-q2', titel: 'USt-Voranmeldung Q2 2026', faellig: '2026-08-10', status: 'erledigt' },
  { id: 'ustva-2026-kz21-berichtigungen', titel: 'Jahresweit', faellig: '2026-12-15', status: 'offen' },
]

describe('uvaQuellStatus - UVA-Status aus fristen.yaml', () => {
  it('bildet die Haupt-ID je Granularität', () => {
    expect(uvaQuellId('monat', 1, 2026)).toBe('ustva-2026-01')
    expect(uvaQuellId('monat', 10, 2026)).toBe('ustva-2026-10')
    expect(uvaQuellId('quartal', 2, 2026)).toBe('ustva-2026-q2')
  })

  it('findet Haupteintrag und Teilschritte, sortiert nach Fälligkeit', () => {
    const s = uvaQuellStatus(FRISTEN, 'monat', 10, 2026)
    expect(s.haupt?.titel).toBe('USt-Voranmeldung Oktober 2026')
    expect(s.teile.map((t) => t.id)).toEqual(['ustva-2026-10-berichtigung', 'ustva-2026-10-zahlung'])
    expect(quellFristErledigt(s.haupt)).toBe(true)
  })

  it('Januar trifft nicht die falsch formatierte oder eine Oktober-ID', () => {
    const s = uvaQuellStatus(FRISTEN, 'monat', 1, 2026)
    expect(s.haupt).toBeNull()
    expect(s.teile).toEqual([])
  })

  it('jahresweite Einträge hängen an keiner Periode', () => {
    const alle = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
      .flatMap((m) => {
        const s = uvaQuellStatus(FRISTEN, 'monat', m, 2026)
        return [s.haupt, ...s.teile].filter(Boolean).map((f) => f!.id)
      })
    expect(alle).not.toContain('ustva-2026-kz21-berichtigungen')
  })

  it('Quartal-Eintrag und offener Status', () => {
    expect(quellFristErledigt(uvaQuellStatus(FRISTEN, 'quartal', 2, 2026).haupt)).toBe(true)
    expect(quellFristErledigt(uvaQuellStatus(FRISTEN, 'monat', 11, 2026).haupt)).toBe(false)
    expect(quellFristErledigt(null)).toBe(false)
  })
})
